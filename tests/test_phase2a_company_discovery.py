"""Phase 2A regression tests: reliable, product-driven company discovery.

These tests are fully OFFLINE: every HTTP interaction of the structured provider is
served by an in-memory fake session, and every search provider is a local double.
They verify behaviour, not live network state.
"""

import inspect
import os
import tempfile
import time
import unittest
from typing import Any, Dict, List, Optional, Tuple

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.discovery import CompanyDiscoveryEngine
from sales_agent.search.product_intelligence import (
    classify_source_type,
    extract_companies_from_evidence,
    extract_product_profile,
    generate_company_research_queries,
    generate_product_discovery_queries,
    is_market_report_or_directory_page,
)
from sales_agent.search.structured_company_discovery import (
    StructuredCompanyDiscoveryProvider,
    resolve_country_qids,
)

STOCKPILOT_SETTINGS = {
    "product_name": "StockPilot AI",
    "what_it_does": "AI inventory forecasting and multi-warehouse replenishment for retail and FMCG",
    "problems_solved": "stockouts, excess inventory, manual replenishment planning",
    "target_industries": "Retail, E-commerce, Wholesale, Distribution, FMCG, Consumer Goods, Logistics",
    "target_geography": "India",
    "target_company_size": "SMB and mid-market (10-500 employees)",
    "target_buyer_roles": "Supply Chain Managers, Inventory Managers, Operations Managers, COO",
    "min_fit_score": "60",
}


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


class FakeSession:
    """Routes provider GET calls to canned JSON payloads; records every call."""

    def __init__(self, routes: List[Tuple[Any, Any]]) -> None:
        self.routes = routes
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def get(self, url: str, params: Optional[Dict[str, Any]] = None, headers=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        for matcher, response in self.routes:
            if matcher(url, params):
                return response(url, params) if callable(response) else response
        return _FakeResponse({}, 404)


def _sparql_rows(names: List[Dict[str, Any]]) -> _FakeResponse:
    bindings = []
    for idx, item in enumerate(names):
        row: Dict[str, Any] = {
            "company": {"value": f"http://www.wikidata.org/entity/Q{9000 + idx}"},
            "companyLabel": {"value": item["name"]},
            "industryLabel": {"value": item.get("industry", "retail")},
        }
        if item.get("website"):
            row["website"] = {"value": item["website"]}
        if item.get("employees"):
            row["employees"] = {"value": item["employees"]}
        bindings.append(row)
    return _FakeResponse({"results": {"bindings": bindings}})


def _wiki_search(titles: List[str]) -> _FakeResponse:
    return _FakeResponse({
        "query": {
            "search": [{"title": t} for t in titles],
            "searchinfo": {"totalhits": len(titles)},
        }
    })


def _wiki_pages(pages: List[Dict[str, Any]]) -> _FakeResponse:
    out = []
    for page in pages:
        item: Dict[str, Any] = {"title": page["title"], "pageprops": {}}
        if page.get("qid"):
            item["pageprops"]["wikibase_item"] = page["qid"]
        item["extract"] = page.get("extract", "")
        item["extlinks"] = [{"*": link} for link in page.get("extlinks", [])]
        out.append(item)
    return _FakeResponse({"query": {"pages": out}})


def _wikidata_entities(entities: Dict[str, Dict[str, Any]]) -> _FakeResponse:
    return _FakeResponse({"entities": entities})


def _claim(value: Any) -> Dict[str, Any]:
    return {"mainsnak": {"datavalue": {"value": value}}}


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


class _NoStructuredProvider:
    def discover(self, profile, limit=None, deadline=None) -> Dict[str, Any]:
        return {"candidates": [], "diagnostics": {"status": "TEST_EMPTY"}, "limitations": []}


class _StaticStructuredProvider:
    def __init__(self, candidates: List[Dict[str, Any]]) -> None:
        self.candidates = candidates
        self.received_limit: Any = "unset"

    def discover(self, profile, limit=None, deadline=None) -> Dict[str, Any]:
        self.received_limit = limit
        return {
            "candidates": [dict(c) for c in self.candidates],
            "diagnostics": {"status": "SUCCESS", "candidates_discovered": len(self.candidates)},
            "limitations": [],
        }


class _FailingStructuredProvider:
    def discover(self, profile, limit=None, deadline=None) -> Dict[str, Any]:
        raise RuntimeError("simulated provider outage")


class _ModeSearchTool:
    """Search double that separates discovery and research workflows."""

    def __init__(self, discovery: Optional[List[Dict[str, str]]] = None, research: Optional[List[Dict[str, str]]] = None):
        self.discovery = discovery or []
        self.research = research or []
        self.queries_seen: List[Tuple[str, str]] = []

    def search_with_status(self, query, max_results=None, mode="auto"):
        self.queries_seen.append((mode, query))
        if mode == "research":
            return {"status": "SUCCESS" if self.research else "NO_RESULTS", "results": list(self.research), "error": None}
        if mode == "discovery":
            return {"status": "SUCCESS" if self.discovery else "NO_RESULTS", "results": list(self.discovery), "error": None}
        return {"status": "NO_RESULTS", "results": [], "error": None}

    def search(self, query, max_results=None):
        return self.search_with_status(query, max_results)["results"]


def _profile(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return extract_product_profile(settings or STOCKPILOT_SETTINGS)


def _provider_with_wikidata(rows: List[Dict[str, Any]]) -> Tuple[StructuredCompanyDiscoveryProvider, FakeSession]:
    session = FakeSession([
        (lambda url, params: "query.wikidata.org" in url, _sparql_rows(rows)),
        (lambda url, params: "wikipedia.org" in url or "wikidata.org" in url, _FakeResponse({}, 200)),
    ])
    return StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0), session


class TestStructuredCompanyDiscovery(unittest.TestCase):
    """1, 2, 8, 9, 10 - structured provider behaviour."""

    def test_wikidata_corporate_discovery(self):
        rows = [
            {"name": "More Retail", "website": "https://www.moreretail.in", "employees": "+5000", "industry": "retail"},
            {"name": "Trent", "website": "https://www.trentlimited.com", "employees": "+12000", "industry": "retail"},
            {"name": "Avenue Supermarts", "website": "https://www.dmart.in", "industry": "retail"},
        ]
        provider, session = _provider_with_wikidata(rows)
        result = provider.discover(_profile(), limit=None)

        names = [c["name"] for c in result["candidates"]]
        self.assertIn("More Retail", names)
        self.assertIn("Trent", names)
        self.assertIn("Avenue Supermarts", names)

        more = next(c for c in result["candidates"] if c["name"] == "More Retail")
        self.assertEqual(more["domain"], "moreretail.in")
        self.assertEqual(more["source_provider"], "wikidata_sparql")
        self.assertEqual(more["source_type"], "structured_company")
        self.assertEqual(more["employee_count"], 5000)
        self.assertEqual(more["employee_count_source"], "wikidata:P1128")
        self.assertTrue(more["source_url"].startswith("https://www.wikidata.org/wiki/Q9000"))
        self.assertIn("P452", more["industry_evidence"])
        self.assertEqual(result["diagnostics"]["providers"]["wikidata_sparql"]["status"], "SUCCESS")
        self.assertTrue(any("query.wikidata.org" in url for url, _ in session.calls))

        avenue = next(c for c in result["candidates"] if c["name"] == "Avenue Supermarts")
        self.assertIsNone(avenue["employee_count"], "Employee count must never be invented")
        self.assertEqual(avenue["employee_count_source"], "")

    def test_wikipedia_list_and_category_rejection(self):
        session = FakeSession([
            (lambda url, params: params.get("list") == "search", _wiki_search([
                "List of retail companies in India",
                "Category:Retail companies of India",
                "Retail companies in India",
                "Trent",
            ])),
            (lambda url, params: params.get("list") == "categorymembers", _FakeResponse({"query": {"categorymembers": []}})),
            (lambda url, params: "pageprops" in str(params.get("prop") or ""), _wiki_pages([
                {"title": "Trent", "qid": "Q1", "extract": "Trent is an Indian retail company operating fashion stores.", "extlinks": ["https://www.trentlimited.com"]},
            ])),
            (lambda url, params: params.get("action") == "wbgetentities", _wikidata_entities({
                "Q1": {"claims": {"P452": [_claim({"id": "Q1207725"})]}, "labels": {}},
            })),
        ])
        provider = StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0)
        result = provider.discover(_profile(), limit=None)
        names = [c["name"] for c in result["candidates"]]

        self.assertIn("Trent", names)
        self.assertNotIn("List of retail companies in India", names)
        self.assertNotIn("Category:Retail companies of India", names)
        self.assertNotIn("Retail companies in India", names)
        for rejected in ("List of retail companies in India", "Category:Retail companies of India"):
            self.assertFalse(any(rejected.lower() in n.lower() for n in names))
        trent = next(c for c in result["candidates"] if c["name"] == "Trent")
        self.assertEqual(trent["domain"], "trentlimited.com", "Official domain must come from Wikipedia/Wikidata, not a media link")

    def test_provider_failure_recovery(self):
        """Wikidata 500s must not stop Wikipedia discovery, and must be reported honestly."""
        session = FakeSession([
            (lambda url, params: "query.wikidata.org" in url, _FakeResponse({}, 500)),
            (lambda url, params: params.get("list") == "search", _wiki_search(["Trent"])),
            (lambda url, params: params.get("list") == "categorymembers", _FakeResponse({"query": {"categorymembers": []}})),
            (lambda url, params: "pageprops" in str(params.get("prop") or ""), _wiki_pages([
                {"title": "Trent", "qid": "", "extract": "Trent is an Indian retail company.", "extlinks": []},
            ])),
        ])
        provider = StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0)
        result = provider.discover(_profile(), limit=None)

        self.assertEqual(result["diagnostics"]["providers"]["wikidata_sparql"]["status"], "FAILED")
        self.assertEqual(result["diagnostics"]["providers"]["wikipedia_api"]["status"], "SUCCESS")
        self.assertEqual([c["name"] for c in result["candidates"]], ["Trent"])
        self.assertTrue(any("request error" in note for note in result["limitations"]))

    def test_cross_provider_deduplication(self):
        session = FakeSession([
            (lambda url, params: "query.wikidata.org" in url, _sparql_rows([
                {"name": "Trent", "website": "https://www.trentlimited.com", "employees": "+12000"},
            ])),
            (lambda url, params: params.get("list") == "search", _wiki_search(["Trent"])),
            (lambda url, params: params.get("list") == "categorymembers", _FakeResponse({"query": {"categorymembers": []}})),
            (lambda url, params: "pageprops" in str(params.get("prop") or ""), _wiki_pages([
                {"title": "Trent", "qid": "Q1", "extract": "Trent is an Indian retail company.", "extlinks": []},
            ])),
            (lambda url, params: params.get("action") == "wbgetentities", _wikidata_entities({"Q1": {"claims": {}, "labels": {}}})),
        ])
        provider = StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0)
        result = provider.discover(_profile(), limit=None)

        trent_matches = [c for c in result["candidates"] if c["name"] == "Trent"]
        self.assertEqual(len(trent_matches), 1, "Cross-provider duplicates must collapse to one company")
        merged = trent_matches[0]
        self.assertEqual(merged["domain"], "trentlimited.com")
        self.assertIn("wikidata_sparql", merged["source_provider"])
        self.assertIn("wikipedia_api", merged["source_provider"])
        self.assertGreaterEqual(len(merged["source_urls"]), 2)

    def test_official_domain_prioritization(self):
        # Source classification: publisher vs company-owned page.
        self.assertEqual(classify_source_type("https://www.indiatimes.com/business/retail-growth", "Retail growth"), "news")
        self.assertEqual(classify_source_type("https://www.moreretail.in/news/store-launch", "Store launch"), "company_site")
        self.assertEqual(classify_source_type("https://www.forbes.com/sites/top-10-retail-companies"), "listicle")

        # A media external link must never be adopted as the company's official domain.
        session = FakeSession([
            (lambda url, params: "query.wikidata.org" in url, _sparql_rows([])),
            (lambda url, params: params.get("list") == "search", _wiki_search(["Metro Brands"])),
            (lambda url, params: params.get("list") == "categorymembers", _FakeResponse({"query": {"categorymembers": []}})),
            (lambda url, params: "pageprops" in str(params.get("prop") or ""), _wiki_pages([
                {
                    "title": "Metro Brands",
                    "qid": "",
                    "extract": "Metro Brands is an Indian footwear retail company.",
                    "extlinks": ["https://economictimes.indiatimes.com/metro-brands", "https://www.metrobrands.com"],
                },
            ])),
        ])
        provider = StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0)
        result = provider.discover(_profile(), limit=None)
        metro = next(c for c in result["candidates"] if c["name"] == "Metro Brands")
        self.assertEqual(metro["domain"], "metrobrands.com")

        # Publisher pages with Organization schema must not become prospects.
        evidence = [{
            "title": "Times Internet Media Group",
            "url": "https://www.indiatimes.com/business/retail",
            "snippet": "Times Internet Media Group operates business news portals.",
            "org_name": "Times Internet Media Group",
            "site_name": "Times Internet",
            "schema_types": ["Organization"],
        }]
        extracted = extract_companies_from_evidence(evidence, _profile())
        self.assertEqual(extracted, [])


class TestNewsIsolation(unittest.TestCase):
    """3, 4 - news never seeds primary company discovery; enrichment is separate."""

    def test_news_only_results_never_primary_company_discovery(self):
        news_only = [{
            "title": "More Retail plans 200 new stores",
            "url": "https://www.economictimes.indiatimes.com/news/retail",
            "snippet": "More Retail announced expansion across India.",
        }]
        tool = _ModeSearchTool(discovery=[], research=news_only)
        engine = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=tool,
            page_fetcher=lambda _u: None,
            structured_provider=_NoStructuredProvider(),
        )
        candidates = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS,
            max_pages=0,
        )
        self.assertEqual(candidates, [], "News results must not create primary company candidates")
        self.assertIn("news_enrichment", engine.last_match_diagnostics)

    def test_news_enrichment_is_separate_from_discovery(self):
        company_page = [{
            "title": "More Retail Expands Grocery Operations",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution in India.",
        }]
        news = [
            {"title": "More Retail opens 20 stores", "url": "https://www.thehindu.com/business/more-retail", "snippet": "Expansion."},
        ]
        tool = _ModeSearchTool(discovery=company_page, research=news)
        engine = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=tool,
            page_fetcher=lambda _u: None,
            structured_provider=_NoStructuredProvider(),
        )
        candidates = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS,
            max_pages=0,
        )
        names = [c["name"] for c in candidates]
        self.assertIn("More Retail", names)
        self.assertEqual(len(candidates), 1, "News must not add extra company identities")

        moreeretail = next(c for c in candidates if c["name"] == "More Retail")
        self.assertTrue(moreeretail.get("research_signals"))
        self.assertEqual(moreeretail["research_signals"][0]["source_type"], "news_enrichment")

        modes = {m for m, _q in tool.queries_seen}
        self.assertIn("discovery", modes)
        self.assertIn("research", modes)
        research_queries = [q for m, q in tool.queries_seen if m == "research"]
        self.assertTrue(all("more retail" in q.lower() for q in research_queries))


class TestQueryGeneration(unittest.TestCase):
    """5, 6, 7 - product-aware queries preserve every configured field."""

    def test_all_industry_query_coverage(self):
        profile = _profile()
        queries = generate_product_discovery_queries(profile, max_queries=None)
        joined = " ".join(queries).lower()
        for industry in ["retail", "e-commerce", "wholesale", "distribution", "fmcg", "consumer goods", "logistics"]:
            self.assertIn(industry, joined, f"Configured industry '{industry}' missing from queries")

    def test_long_company_size_preserved(self):
        long_size = "SMB and mid-market companies with 10-500 employees across tier 1, tier 2 and tier 3 Indian cities"
        settings = dict(STOCKPILOT_SETTINGS)
        settings["target_company_size"] = long_size
        profile = _profile(settings)
        self.assertEqual(profile["explicit_company_size"], long_size)
        queries = generate_product_discovery_queries(profile, max_queries=None)
        self.assertTrue(any(long_size in q for q in queries), "Full company-size description must be preserved in queries")

    def test_no_hardcoded_news_templates_and_role_coverage(self):
        queries = generate_product_discovery_queries(_profile(), max_queries=None)
        joined = " ".join(queries).lower()
        for banned in ("leadership news", "interview", "warehouse expansion"):
            self.assertNotIn(banned, joined)
        self.assertIn("supply chain managers", joined)
        self.assertIn("india", joined)

    def test_exclusion_handling(self):
        settings = dict(STOCKPILOT_SETTINGS)
        settings["excluded_industries"] = "Logistics"
        settings["excluded_entities"] = "Reliance Retail, DMart"
        profile = _profile(settings)
        queries = generate_product_discovery_queries(profile, max_queries=None)
        joined = " ".join(queries).lower()
        self.assertNotIn("logistics companies", joined)
        self.assertNotIn("reliance retail", joined)
        self.assertIn("retail", joined)

        provider, _session = _provider_with_wikidata([
            {"name": "Reliance Retail", "website": "https://www.relianceretail.com"},
            {"name": "Trent", "website": "https://www.trentlimited.com"},
        ])
        result = provider.discover(profile, limit=None)
        names = [c["name"] for c in result["candidates"]]
        self.assertNotIn("Reliance Retail", names)
        self.assertIn("Trent", names)

    def test_company_research_queries_are_separate(self):
        profile = _profile()
        research = generate_company_research_queries(profile, company_name="DMart", max_queries=None)
        self.assertTrue(research)
        self.assertTrue(all("dmart" in q.lower() for q in research))
        discovery = generate_product_discovery_queries(profile, max_queries=None)
        self.assertFalse(set(research) & set(discovery))


class TestEngineLimitsAndCaching(unittest.TestCase):
    """11, 12, 13 - cache invalidation, no default cap, approval workflow intact."""

    def test_cache_invalidation_on_product_settings_save(self):
        from sales_agent.search import duckduckgo as ddg_module
        from sales_agent.search import web_fetcher as wf_module

        ddg_module._QUERY_CACHE["retail india::5::auto"] = (
            time.monotonic(), "SUCCESS", [{"title": "x", "url": "https://x.example", "snippet": ""}], None, "urllib_html",
        )
        wf_module._PAGE_CACHE["https://moreretail.in"] = (time.time(), {"fetch_status": "SUCCESS", "text": "old product"})

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            db.save_product_settings(dict(STOCKPILOT_SETTINGS))
            self.assertEqual(ddg_module._QUERY_CACHE, {}, "Search cache must be invalidated on settings save")
            self.assertEqual(wf_module._PAGE_CACHE, {}, "Page cache must be invalidated on settings save")
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_no_arbitrary_default_candidate_cap(self):
        candidates = [
            {"name": f"Retail Chain {i}", "company_name": f"Retail Chain {i}", "domain": f"https://retailchain{i}.example",
             "website": f"https://retailchain{i}.example", "has_official_domain": True, "domain_verified": True,
             "industry": "Retail", "source_provider": "wikidata_sparql", "source_type": "structured_company",
             "source_urls": [f"https://www.wikidata.org/wiki/Q{i}"], "supporting_evidence": []}
            for i in range(12)
        ]
        provider = _StaticStructuredProvider(candidates)
        engine = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=_ModeSearchTool(),
            page_fetcher=lambda _u: None,
            structured_provider=provider,
        )
        discovered = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS,
            max_pages=0,
        )
        self.assertIsNone(provider.received_limit, "No limit must be passed when the caller did not request one")
        self.assertEqual(len(discovered), 12, "Discovery must not silently cap at 5/10 companies")
        self.assertFalse(engine.last_match_diagnostics.get("candidate_cap_applied"))

        # An explicit user-requested limit is still honoured.
        limited = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS,
            max_pages=0,
            max_candidates=3,
        )
        self.assertEqual(len(limited), 3)
        self.assertEqual(provider.received_limit, 3)

        # Provider failure must not abort discovery.
        failing = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=_ModeSearchTool(),
            page_fetcher=lambda _u: None,
            structured_provider=_FailingStructuredProvider(),
        )
        self.assertEqual(
            failing._generate_dynamic_candidates_for_product(my_product_settings=STOCKPILOT_SETTINGS, max_pages=0),
            [],
        )

    def test_approval_workflow_compatibility(self):
        signature = inspect.signature(OutreachOrchestrator.run_autonomous_discovery)
        self.assertIn("limit", signature.parameters)
        self.assertIsNone(signature.parameters["limit"].default, "No arbitrary default discovery limit")

        # Candidate generation never creates leads or drafts: human approval remains mandatory.
        engine = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=_ModeSearchTool(),
            page_fetcher=lambda _u: None,
            structured_provider=_NoStructuredProvider(),
        )
        engine._generate_dynamic_candidates_for_product(my_product_settings=STOCKPILOT_SETTINGS, max_pages=0)

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            self.assertEqual(db.list_leads(), [])
            self.assertIsNotNone(db.get_product_settings()["product_name"])
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
