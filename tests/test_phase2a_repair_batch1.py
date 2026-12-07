"""Phase 2A repair (batch 1) regression tests.

Covers the four critical fixes:
  * C1  no default candidate limit at any real entry point (CLI arg, CLI handler, chat
        parser, web UI form/JS, web API endpoint).
  * C2  MediaWiki extract batches never exceed the API maximum, with diagnostics.
  * C3  normalized/redirected Wikipedia titles resolve to their article (no silent drops).
  * H3  news / market report / listicle / directory pages cannot create company identities,
        but still attach as research evidence to an already discovered company.

All HTTP is served by an in-memory fake session: these tests are fully offline.
"""

import inspect
import json
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.cli import handle_autonomous_discovery
from sales_agent.commands import parse_user_command
from sales_agent.search.discovery import CompanyDiscoveryEngine
from sales_agent.search.product_intelligence import (
    extract_companies_from_evidence,
    extract_product_profile,
)
from sales_agent.search.structured_company_discovery import (
    StructuredCompanyDiscoveryProvider,
)
from sales_agent.web_ui import HTML_PAGE, AgentWebHandler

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

_ECONOMIC_TIMES_NEWS = {
    "title": "More Retail plans 200 new stores across India",
    "url": "https://economictimes.indiatimes.com/news/retail/more-retail-expansion",
    "snippet": "More Retail announced 200 new stores and a new distribution centre in India.",
}


def _profile(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return extract_product_profile(settings or STOCKPILOT_SETTINGS)


# --------------------------------------------------------------------------- fakes


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


class FakeSession:
    """Routes every provider GET to a single handler; records each call."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: List[Any] = []

    def get(self, url, params=None, headers=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        return self.handler(url, params)


def _claim(value: Any) -> Dict[str, Any]:
    return {"mainsnak": {"datavalue": {"value": value}}}


def _wiki_handler(
    search_titles: List[str],
    pages: Dict[str, Any],
    normalized: Optional[List[Dict[str, str]]] = None,
    redirects: Optional[List[Dict[str, str]]] = None,
    entities: Optional[Dict[str, Dict[str, Any]]] = None,
    api_extract_max: int = 20,
):
    """
    Wikipedia/Wikidata handler that behaves like the real API for the cases under test:

    * ``pages`` maps a RESOLVED article title to a page dict, ``None`` (omit the title from
      the response entirely) or ``"MISSING"`` (return the page with ``missing`` set).
    * extracts are capped at the request's ``exlimit`` (or the API maximum), exactly like
      MediaWiki, so an over-sized batch silently loses extracts.
    """

    def build_detail_payload(params: Dict[str, Any]) -> Dict[str, Any]:
        raw_limit = params.get("exlimit") or api_extract_max
        limit = api_extract_max if str(raw_limit) == "max" else int(raw_limit)
        requested = str(params.get("titles") or "").split("|")
        out_pages: List[Dict[str, Any]] = []
        emitted = 0
        for req in requested:
            resolved = req
            for entry in normalized or []:
                if entry["from"] == req:
                    resolved = entry["to"]
            for entry in redirects or []:
                if entry["from"] == resolved:
                    resolved = entry["to"]
            if resolved not in pages:
                out_pages.append({"title": resolved, "missing": True})
                continue
            page = pages[resolved]
            if page is None:
                continue
            if page == "MISSING":
                out_pages.append({"title": resolved, "missing": True})
                continue
            item: Dict[str, Any] = {
                "title": resolved,
                "pageprops": dict(page.get("pageprops") or {}),
                "extlinks": [{"*": link} for link in (page.get("extlinks") or [])],
            }
            if page.get("extract") and emitted < limit:
                item["extract"] = page["extract"]
                emitted += 1
            out_pages.append(item)
        query: Dict[str, Any] = {"pages": out_pages}
        if normalized:
            query["normalized"] = normalized
        if redirects:
            query["redirects"] = redirects
        return {"query": query}

    def handler(url: str, params: Dict[str, Any]) -> _FakeResponse:
        if "www.wikidata.org/w/api.php" in url:
            ids = str(params.get("ids") or "").split("|")
            return _FakeResponse({
                "entities": {i: (entities or {}).get(i, {"claims": {}, "labels": {}}) for i in ids}
            })
        if params.get("list") == "search":
            return _FakeResponse({
                "query": {
                    "search": [{"title": t} for t in search_titles],
                    "searchinfo": {"totalhits": len(search_titles)},
                }
            })
        if params.get("list") == "categorymembers":
            return _FakeResponse({"query": {"categorymembers": []}})
        if "extracts" in str(params.get("prop") or ""):
            return _FakeResponse(build_detail_payload(params))
        return _FakeResponse({}, 404)

    return handler


def _provider(handler, **kwargs) -> StructuredCompanyDiscoveryProvider:
    return StructuredCompanyDiscoveryProvider(
        session=FakeSession(handler), request_interval_seconds=0, **kwargs
    )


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


class _ModeSearchTool:
    def __init__(self, discovery=None, research=None):
        self.discovery = discovery or []
        self.research = research or []
        self.queries_seen = []

    def search_with_status(self, query, max_results=None, mode="auto"):
        self.queries_seen.append((mode, query))
        if mode == "research":
            results = list(self.research)
        elif mode == "discovery":
            results = list(self.discovery)
        else:
            results = []
        return {"status": "SUCCESS" if results else "NO_RESULTS", "results": results, "error": None}

    def search(self, query, max_results=None):
        return self.search_with_status(query, max_results)["results"]


# ------------------------------------------------------------------ C1: entry points


class TestNoDefaultCandidateLimit(unittest.TestCase):
    def test_cli_argument_parser_defaults_to_none(self):
        from main import build_parser

        self.assertIsNone(build_parser().parse_args(["--discover"]).limit)
        self.assertEqual(build_parser().parse_args(["--discover", "--limit", "7"]).limit, 7)

    def test_cli_handler_defaults_to_none_and_honours_explicit_limit(self):
        self.assertIsNone(
            inspect.signature(handle_autonomous_discovery).parameters["limit"].default
        )
        captured: Dict[str, Any] = {}

        class _FakeOrchestrator:
            def run_autonomous_discovery(self, limit):
                captured["limit"] = limit
                return {}

        with patch("sales_agent.cli._display_discovery_summary_and_review"):
            handle_autonomous_discovery(_FakeOrchestrator())
            self.assertIsNone(captured["limit"], "CLI discover must not default to 5")

            handle_autonomous_discovery(_FakeOrchestrator(), limit=4)
            self.assertEqual(captured["limit"], 4)

    def test_chat_parser_discover_has_no_default_or_hidden_cap(self):
        self.assertIsNone(parse_user_command("discover")["limit"])
        self.assertIsNone(parse_user_command("auto discover")["limit"])
        self.assertEqual(parse_user_command("discover --limit 3")["limit"], 3)
        # A large explicit request must not be silently clamped.
        self.assertEqual(parse_user_command("discover --limit 200")["limit"], 200)

    def test_orchestrator_does_not_clamp_explicit_limit(self):
        source = inspect.getsource(OutreachOrchestrator.run_autonomous_discovery)
        self.assertNotIn("min(500", source)
        self.assertIsNone(
            inspect.signature(OutreachOrchestrator.run_autonomous_discovery)
            .parameters["limit"].default
        )

    def test_web_ui_form_is_blank_with_all_placeholder(self):
        marker = 'id="autonomous-discover-limit"'
        self.assertIn(marker, HTML_PAGE)
        tag_start = HTML_PAGE.index(marker)
        tag = HTML_PAGE[tag_start - 120:tag_start + 320]
        self.assertIn('placeholder="All"', tag)
        self.assertNotIn('value="5"', tag)
        self.assertNotIn('max="25"', tag)

    def test_web_ui_js_sends_null_for_blank_and_honours_numbers(self):
        marker = "const rawLimit = limitInput"
        self.assertIn(marker, HTML_PAGE)
        block = HTML_PAGE[HTML_PAGE.index(marker):HTML_PAGE.index(marker) + 420]
        self.assertIn("Number.isFinite(parsedLimit)", block)
        self.assertIn(": null;", block)
        self.assertNotIn("|| 5", block)
        self.assertNotIn("Math.min(25", block)
        self.assertIn("JSON.stringify({ limit })", HTML_PAGE)

    def _post_discover(self, body: Dict[str, Any]) -> Dict[str, Any]:
        captured: Dict[str, Any] = {}

        class _FakeOrchestrator:
            def run_autonomous_discovery(self, limit=None, category=None, custom_companies=None):
                captured["limit"] = limit
                return {"status": "success"}

        handler = AgentWebHandler.__new__(AgentWebHandler)
        raw = json.dumps(body).encode("utf-8")
        with patch("sales_agent.web_ui.orchestrator", _FakeOrchestrator()):
            handler.send_json = lambda data, status=200: captured.update({"data": data})
            handler.headers = {"Content-Length": str(len(raw))}
            handler.rfile = __import__("io").BytesIO(raw)
            handler.path = "/api/autonomous-discover"
            handler.do_POST()
        return captured

    def test_web_api_blank_limit_is_none_and_explicit_limit_is_kept(self):
        self.assertIsNone(self._post_discover({})["limit"])
        self.assertIsNone(self._post_discover({"limit": None})["limit"])
        self.assertIsNone(self._post_discover({"limit": ""})["limit"])
        self.assertEqual(self._post_discover({"limit": 3})["limit"], 3)


# ------------------------------------------------- C2/C3: Wikipedia batch + redirects


class TestWikipediaDetails(unittest.TestCase):
    def test_extract_batches_never_exceed_api_maximum(self):
        titles = [f"Acme Retail {i}" for i in range(25)]
        pages = {
            t: {"extract": f"{t} is an Indian retail company operating stores."} for t in titles
        }
        session = FakeSession(_wiki_handler(titles, pages))
        provider = StructuredCompanyDiscoveryProvider(session=session, request_interval_seconds=0)
        result = provider.discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]

        extract_calls = [
            params for _url, params in session.calls if "extracts" in str(params.get("prop") or "")
        ]
        self.assertTrue(extract_calls)
        for params in extract_calls:
            self.assertLessEqual(
                len(params["titles"].split("|")), 20,
                "A Wikipedia request must never ask for more extracts than the API returns",
            )
            self.assertLessEqual(int(params["exlimit"]), 20)
        self.assertEqual(stats["titles_requested"], 25)
        self.assertEqual(stats["titles_resolved"], 25)
        self.assertEqual(stats["missing_extracts"], 0, "No requested title may lose its extract")
        self.assertEqual(len(result["candidates"]), 25)

    def test_requested_title_redirected_to_other_title(self):
        handler = _wiki_handler(
            ["DMart"],
            {"Avenue Supermarts": {
                "pageprops": {"wikibase_item": "Q1"},
                "extract": "Avenue Supermarts is an Indian retail company that runs DMart stores.",
            }},
            redirects=[{"from": "DMart", "to": "Avenue Supermarts"}],
            entities={
                "Q1": {
                    "claims": {"P452": [_claim({"id": "Q1207725"})]},
                    "labels": {"en": {"value": "Avenue Supermarts"}},
                }
            },
        )
        result = _provider(handler).discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        names = [c["name"] for c in result["candidates"]]

        self.assertEqual(names, ["Avenue Supermarts"], "Redirected article must not be dropped")
        cand = result["candidates"][0]
        self.assertEqual(cand["wikipedia_title"], "Avenue Supermarts")
        self.assertEqual(cand["wikipedia_requested_title"], "DMart")
        self.assertEqual(stats["redirected_titles"], 1)

    def test_normalized_title_is_resolved(self):
        handler = _wiki_handler(
            ["aVenue supermarts"],
            {"Avenue Supermarts": {
                "pageprops": {},
                "extract": "Avenue Supermarts is an Indian retail company.",
            }},
            normalized=[{"from": "aVenue supermarts", "to": "Avenue Supermarts"}],
        )
        result = _provider(handler).discover(_profile(), limit=None)
        names = [c["name"] for c in result["candidates"]]
        self.assertEqual(names, ["Avenue Supermarts"])
        self.assertEqual(result["candidates"][0]["wikipedia_requested_title"], "aVenue supermarts")

    def test_multiple_requested_titles_resolving_to_same_article_yield_one_candidate(self):
        handler = _wiki_handler(
            ["DMart", "D-Mart"],
            {"Avenue Supermarts": {
                "pageprops": {},
                "extract": "Avenue Supermarts is an Indian retail company.",
            }},
            redirects=[
                {"from": "DMart", "to": "Avenue Supermarts"},
                {"from": "D-Mart", "to": "Avenue Supermarts"},
            ],
        )
        result = _provider(handler).discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["wikipedia_title"], "Avenue Supermarts")
        self.assertGreaterEqual(stats["redirect_duplicates"], 1)

    def test_missing_article_is_counted_not_silently_dropped(self):
        handler = _wiki_handler(["Vanished Retail Ltd"], {"Vanished Retail Ltd": "MISSING"})
        result = _provider(handler).discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        self.assertEqual(result["candidates"], [])
        self.assertEqual(stats["missing_article_titles"], ["Vanished Retail Ltd"])

    def test_unmatched_title_is_counted(self):
        handler = _wiki_handler(["Ghost Retail Ltd"], {"Ghost Retail Ltd": None})
        result = _provider(handler).discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        self.assertEqual(result["candidates"], [])
        self.assertEqual(stats["unmatched_titles"], 1)
        self.assertEqual(stats["unmatched_article_titles"], ["Ghost Retail Ltd"])

    def test_missing_extract_does_not_reject_company_with_authoritative_country(self):
        handler = _wiki_handler(
            ["Silent Extract Retail"],
            {"Silent Extract Retail": {
                "pageprops": {"wikibase_item": "Q2"},
                "extract": "",
            }},
            entities={
                "Q2": {
                    "claims": {"P17": [_claim({"id": "Q668"})]},
                    "labels": {"en": {"value": "Silent Extract Retail"}},
                }
            },
        )
        result = _provider(handler).discover(_profile(), limit=None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        self.assertEqual([c["name"] for c in result["candidates"]], ["Silent Extract Retail"])
        self.assertIn("P17", result["candidates"][0]["location_evidence"])
        self.assertEqual(stats["missing_extracts"], 1)
        self.assertEqual(stats.get("geography_rejected_no_extract", 0), 0)


# --------------------------------------------------------------- H3: news isolation


class _EngineFixture(unittest.TestCase):
    def _engine(self, discovery_items, research_items=None) -> CompanyDiscoveryEngine:
        return CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=_ModeSearchTool(discovery=discovery_items, research=research_items or []),
            page_fetcher=lambda _u: None,
            structured_provider=_NoStructuredProvider(),
        )


class TestNewsCannotCreateIdentities(_EngineFixture):
    def test_news_article_alone_creates_no_candidate(self):
        engine = self._engine([dict(_ECONOMIC_TIMES_NEWS)], research_items=[dict(_ECONOMIC_TIMES_NEWS)])
        candidates = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS, max_pages=0
        )
        self.assertEqual(candidates, [], "A news article must never create a company identity")
        self.assertGreaterEqual(engine.last_match_diagnostics["identity_blocked_items"], 1)
        self.assertNotIn("news", engine.last_match_diagnostics["identity_source_types"])

    def test_news_article_still_enriches_an_identified_company(self):
        company_page = {
            "title": "More Retail — About Us",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution across India.",
        }
        engine = self._engine([company_page, dict(_ECONOMIC_TIMES_NEWS)], research_items=[dict(_ECONOMIC_TIMES_NEWS)])
        candidates = engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS, max_pages=0
        )
        names = [c["name"] for c in candidates]
        self.assertEqual(names, ["More Retail"], "News must not add extra company identities")
        more = candidates[0]
        evidence_urls = set(more.get("source_urls") or []) | {
            s.get("url") for s in (more.get("research_signals") or [])
        }
        self.assertIn(_ECONOMIC_TIMES_NEWS["url"], evidence_urls)

    def test_extraction_flag_blocks_identity_but_keeps_research_evidence(self):
        profile = _profile()
        news_only = extract_companies_from_evidence(
            [dict(_ECONOMIC_TIMES_NEWS)], profile, identity_source_types={"company_site", "blog"}
        )
        self.assertEqual(news_only, [])

        company_page = {
            "title": "More Retail — About Us",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution across India.",
        }
        extracted = extract_companies_from_evidence(
            [company_page, dict(_ECONOMIC_TIMES_NEWS)],
            profile,
            identity_source_types={"company_site", "blog"},
        )
        self.assertEqual([c["company_name"] for c in extracted], ["More Retail"])
        self.assertIn(_ECONOMIC_TIMES_NEWS["url"], extracted[0]["source_urls"])
        self.assertIn(_ECONOMIC_TIMES_NEWS["url"], extracted[0]["research_evidence_sources"])

    def test_market_report_and_directory_pages_cannot_create_identities(self):
        profile = _profile()
        report = {
            "title": "Top 10 retail companies in India 2026",
            "url": "https://www.mordorintelligence.com/industry-report/india-retail-market",
            "snippet": "Reliance Retail and DMart lead the Indian retail market, report says.",
        }
        directory = {
            "title": "Retail suppliers directory",
            "url": "https://www.indiamart.com/retail-suppliers/",
            "snippet": "Find wholesale distributors such as Metro Brands and Trent.",
        }
        self.assertEqual(
            extract_companies_from_evidence(
                [report, directory], profile, identity_source_types={"company_site", "blog"}
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
