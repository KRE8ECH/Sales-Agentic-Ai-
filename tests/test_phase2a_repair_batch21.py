"""Phase 2A targeted repair batch 2.1 regression tests.

Covers the four confirmed review findings only:
  H1. identity creation and evidence enrichment are independent,
  H2. verified brand/parent-domain aliases + explicit unverified-ownership diagnostics,
  M2. Wikipedia/provider partial failures reach the autonomous run response,
  M3. aggregate structured status distinguishes SUCCESS/PARTIAL_FAILURE/FAILED/NO_RESULTS.

All HTTP is served by in-memory fakes; these tests are fully offline.
"""

import os
import tempfile
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.discovery import CompanyDiscoveryEngine
from sales_agent.search.product_intelligence import (
    IDENTITY_OWNERSHIP_UNVERIFIED,
    extract_companies_from_evidence,
    extract_product_profile,
    register_company_domain_alias,
    _domain_matches_company,
)
from sales_agent.search.structured_company_discovery import (
    StructuredCompanyDiscoveryProvider,
    aggregate_structured_status,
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

IDENTITY_TYPES = {"company_site", "blog"}


def _profile(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return extract_product_profile(settings or STOCKPILOT_SETTINGS)


GROUNDED_PAGE = {
    "title": "More Retail — About Us",
    "url": "https://moreretail.in/about",
    "snippet": "More Retail operates grocery stores and distribution centres across India.",
}

PUBLISHER_MENTION = {
    "title": "More Retail expansion plans for 2026",
    "url": "https://www.grocerybytesdaily.com/more-retail-expansion-plans",
    "snippet": "More Retail announced 200 new stores and a new distribution centre in India.",
}

NEWS_MENTION = {
    "title": "More Retail plans 200 new stores across India",
    "url": "https://economictimes.indiatimes.com/news/retail/more-retail-expansion",
    "snippet": "More Retail announced 200 new stores and a new distribution centre in India.",
}


def _extract(items, identity=IDENTITY_TYPES, rejected=None):
    return extract_companies_from_evidence(
        items,
        _profile(),
        identity_source_types=identity,
        rejected_identities=rejected,
    )


# ================================================================== H1: enrichment


class TestIdentityCreationVersusEnrichment(unittest.TestCase):
    """An ownership failure must not lose evidence for already-grounded companies."""

    def test_unknown_publisher_enriches_already_grounded_company(self):
        # The publisher page comes FIRST on purpose: ordering must not lose the mention.
        rejected: List[Dict[str, Any]] = []
        extracted = _extract(
            [dict(PUBLISHER_MENTION), dict(GROUNDED_PAGE)], rejected=rejected
        )
        names = [c["company_name"] for c in extracted]
        self.assertEqual(names, ["More Retail"], "the publisher must not become a candidate")
        rec = extracted[0]
        self.assertIn(PUBLISHER_MENTION["url"], rec["source_urls"])
        self.assertIn(
            PUBLISHER_MENTION["url"],
            [e["url"] for e in rec["supporting_evidence"]],
            "a publisher mention of a grounded company is still research evidence",
        )

    def test_unknown_publisher_cannot_create_a_new_identity(self):
        publisher_about_new_company = {
            "title": "FreshCart Traders expansion",
            "url": "https://www.grocerybytesdaily.com/freshcart-traders-expansion",
            "snippet": "FreshCart Traders announced three new distribution centres.",
            "org_name": "Acme Grocers",
            "legal_name": "Acme Grocers Private Limited",
        }
        rejected: List[Dict[str, Any]] = []
        extracted = _extract([publisher_about_new_company], rejected=rejected)
        self.assertEqual(extracted, [], "a publisher mention alone may never ground a company")
        self.assertTrue(rejected, "rejected identity candidates must not be silent")
        self.assertTrue(any(r["code"] == IDENTITY_OWNERSHIP_UNVERIFIED for r in rejected))

    def test_publisher_brand_in_its_own_article_is_not_a_candidate(self):
        self_hosted_article = {
            "title": "More Retail expansion plans for 2026",
            "url": "https://www.grocerybytesdaily.com/more-retail-expansion-plans",
            "snippet": "More Retail announced 200 new stores. Grocery Bytes Daily reports from Mumbai.",
            "fetched_text": (
                "More Retail announced 200 new stores and a new distribution centre in India. "
                "Grocery Bytes Daily reports from Mumbai. Grocery Bytes Daily is a retail trade publication."
            ),
        }
        extracted = _extract([dict(GROUNDED_PAGE), self_hosted_article])
        names = [c["company_name"] for c in extracted]
        self.assertEqual(names, ["More Retail"])
        self.assertNotIn("Grocery Bytes Daily", names)

    def test_company_owned_blog_still_creates_identity(self):
        owned_blog = {
            "title": "More Retail — Blog",
            "url": "https://moreretail.in/blog/expansion-2026",
            "snippet": "More Retail announced 200 new stores and a new distribution centre in India.",
        }
        extracted = _extract([owned_blog])
        self.assertEqual([c["company_name"] for c in extracted], ["More Retail"])
        self.assertEqual(extracted[0]["domain"], "moreretail.in")
        self.assertTrue(extracted[0]["has_official_domain"])

    def test_news_enrichment_still_works(self):
        extracted = _extract([dict(GROUNDED_PAGE), dict(NEWS_MENTION)])
        self.assertEqual([c["company_name"] for c in extracted], ["More Retail"])
        self.assertIn(NEWS_MENTION["url"], extracted[0]["source_urls"])

    def test_blocked_source_types_still_do_not_nominate(self):
        extracted = _extract([dict(NEWS_MENTION)])
        self.assertEqual(extracted, [])


class TestEngineIdentityDiagnostics(unittest.TestCase):
    def test_rejected_identity_candidates_reach_engine_diagnostics(self):
        engine = CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=_ModeSearchTool(discovery=[dict(PUBLISHER_MENTION), dict(GROUNDED_PAGE)]),
            page_fetcher=lambda _u: None,
            structured_provider=_NoStructuredProvider(),
        )
        engine._generate_dynamic_candidates_for_product(
            my_product_settings=STOCKPILOT_SETTINGS, max_pages=0
        )
        rejected = engine.last_match_diagnostics.get("identity_ownership_unverified") or []
        self.assertTrue(rejected, "ownership failures must be exposed as diagnostics")
        entry = rejected[0]
        self.assertEqual(entry["code"], IDENTITY_OWNERSHIP_UNVERIFIED)
        self.assertTrue(entry["candidate"])
        self.assertEqual(entry["source_domain"], "grocerybytesdaily.com")


# ====================================================== H2: brand/domain mismatch


class TestVerifiedDomainAliases(unittest.TestCase):
    def test_verified_alias_domains_are_accepted(self):
        self.assertTrue(_domain_matches_company("DMart", "https://www.avenuesupermarts.com/about"))
        self.assertTrue(_domain_matches_company("Avenue Supermarts", "avenuesupermarts.com"))
        self.assertTrue(_domain_matches_company("Zomato", "https://www.eternal.com/investors"))
        self.assertTrue(_domain_matches_company("P&G", "https://www.pg.com/en-in/"))
        self.assertTrue(_domain_matches_company("Procter & Gamble", "pg.co.in"))

    def test_alias_requires_the_exact_verified_host(self):
        # No substring/suffix widening: only the configured host grants ownership.
        self.assertFalse(_domain_matches_company("Zomato", "https://eternal.example.com/about"))
        self.assertFalse(_domain_matches_company("Swiggy", "https://www.eternal.com/investors"))
        # Generic spelling alone is not ownership; the configured alias is what grounds it.
        self.assertFalse(_domain_matches_company("P&G", "https://pandg.example/about"))
        self.assertFalse(_domain_matches_company("Zomato", "https://yourstory.com/zomato-story"))

    def test_existing_company_owned_domains_are_unchanged(self):
        self.assertTrue(_domain_matches_company("More Retail", "moreretail.in"))
        self.assertTrue(_domain_matches_company("More Retail", "https://www.moreretail.in/about"))
        self.assertFalse(_domain_matches_company("More Retail", "grocerybytesdaily.com"))

    def test_registered_alias_is_exact_match_only(self):
        register_company_domain_alias("Testing Retail Co", ["testretailgroup.com"])
        try:
            self.assertTrue(_domain_matches_company("Testing Retail", "https://testretailgroup.com/x"))
            self.assertFalse(_domain_matches_company("Testing Retail", "https://testretailgroup.net/x"))
        finally:
            from sales_agent.search.product_intelligence import VERIFIED_COMPANY_DOMAIN_ALIASES
            VERIFIED_COMPANY_DOMAIN_ALIASES.pop("testing retail", None)

    def test_unverified_alias_produces_explicit_diagnostic(self):
        unverified = {
            "title": "DMart store expansion",
            "url": "https://www.shoppinginsightsdaily.com/dmart-store-expansion",
            "snippet": "DMart announced ten new stores across western India.",
            "org_name": "DMart",
            "legal_name": "Avenue Supermarts Limited",
        }
        rejected: List[Dict[str, Any]] = []
        extracted = _extract([unverified], rejected=rejected)
        self.assertEqual(extracted, [], "an unrelated host may not ground DMart's identity")
        self.assertTrue(rejected)
        self.assertEqual(rejected[0]["code"], IDENTITY_OWNERSHIP_UNVERIFIED)
        self.assertEqual(rejected[0]["source_domain"], "shoppinginsightsdaily.com")
        self.assertTrue(rejected[0]["candidate"])

    def test_alias_grounds_identity_from_the_real_company_site(self):
        page = {
            "title": "DMart — About Us",
            "url": "https://www.avenuesupermarts.com/about",
            "snippet": "DMart announced ten new stores across western India.",
        }
        names = [c["company_name"] for c in _extract([page])]
        self.assertIn("DMart", names)


# ================================================ M3: aggregate structured status


class TestAggregateStructuredStatus(unittest.TestCase):
    def test_partial_and_success_providers_report_partial_failure(self):
        status = aggregate_structured_status(
            [{"company_name": "X"}],
            {"wikidata_sparql": {"status": "SUCCESS"}, "wikipedia_api": {"status": "PARTIAL_FAILURE"}},
        )
        self.assertEqual(status, "PARTIAL_FAILURE")

    def test_all_successful_providers_report_success(self):
        self.assertEqual(
            aggregate_structured_status(
                [{"company_name": "X"}],
                {"wikidata_sparql": {"status": "SUCCESS"}, "wikipedia_api": {"status": "SUCCESS"}},
            ),
            "SUCCESS",
        )

    def test_all_failed_providers_report_failed(self):
        self.assertEqual(
            aggregate_structured_status(
                [],
                {"wikidata_sparql": {"status": "FAILED"}, "wikipedia_api": {"status": "FAILED"}},
            ),
            "FAILED",
        )

    def test_no_results_without_failure_reports_no_results(self):
        self.assertEqual(
            aggregate_structured_status(
                [],
                {"wikidata_sparql": {"status": "SUCCESS"}, "wikipedia_api": {"status": "NOT_RUN"}},
            ),
            "NO_RESULTS",
        )

    def test_partial_provider_without_candidates_is_not_success(self):
        self.assertEqual(
            aggregate_structured_status([], {"wikipedia_api": {"status": "PARTIAL_FAILURE"}}),
            "PARTIAL_FAILURE",
        )


# ----------------------------------------------- M2: provider partial failure


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


class _FakeSession:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: List[Any] = []

    def get(self, url, params=None, headers=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        return self.handler(url, params)


def _wiki_handler(titles: List[str], fail_on_detail_request: Optional[int] = None):
    state = {"detail_calls": 0}

    def handler(url: str, params: Dict[str, Any]) -> _FakeResponse:
        if "query.wikidata.org" in url:
            return _FakeResponse({"results": {"bindings": []}})
        if params.get("list") == "search":
            return _FakeResponse({
                "query": {
                    "search": [{"title": t} for t in titles],
                    "searchinfo": {"totalhits": len(titles)},
                }
            })
        if params.get("list") == "categorymembers":
            return _FakeResponse({"query": {"categorymembers": []}})
        if "extracts" in str(params.get("prop") or ""):
            state["detail_calls"] += 1
            if fail_on_detail_request and state["detail_calls"] == fail_on_detail_request:
                return _FakeResponse({"error": "boom"}, 400)
            requested = str(params.get("titles") or "").split("|")
            return _FakeResponse({"query": {"pages": [
                {"title": t, "pageprops": {}, "extract": f"{t} is an Indian retail company operating stores."}
                for t in requested
            ]}})
        return _FakeResponse({}, 404)

    return handler


def _failing_handler(url: str, params: Dict[str, Any]) -> _FakeResponse:
    return _FakeResponse({"error": "upstream unavailable"}, 503)


def _provider(handler) -> StructuredCompanyDiscoveryProvider:
    return StructuredCompanyDiscoveryProvider(
        session=_FakeSession(handler), request_interval_seconds=0
    )


class TestPartialFailurePropagation(unittest.TestCase):
    def _run(self, fail_on: Optional[int], titles: Optional[List[str]] = None):
        titles = titles or [f"Retail Fixture {i}" for i in range(45)]
        return _provider(_wiki_handler(titles, fail_on_detail_request=fail_on)).discover(
            _profile(), limit=None
        )

    def test_one_successful_and_one_failed_batch_is_partial_failure(self):
        result = self._run(fail_on=2)
        diag = result["diagnostics"]
        self.assertEqual(diag["status"], "PARTIAL_FAILURE")
        self.assertEqual(diag["providers"]["wikipedia_api"]["status"], "PARTIAL_FAILURE")
        self.assertEqual(diag["failed_detail_titles_count"], 20)
        self.assertEqual(len(result["candidates"]), 25, "successful batches are preserved")
        self.assertTrue(diag["provider_warnings"])
        self.assertTrue(any("partial data" in w for w in result["limitations"]))

    def test_all_successful_batches_are_success(self):
        result = self._run(fail_on=None)
        self.assertEqual(result["diagnostics"]["status"], "SUCCESS")
        self.assertEqual(result["diagnostics"]["failed_detail_titles_count"], 0)
        self.assertEqual(result["diagnostics"]["provider_warnings"], [])

    def test_all_provider_requests_failing_is_failed(self):
        result = _provider(_failing_handler).discover(_profile(), limit=None)
        self.assertEqual(result["diagnostics"]["status"], "FAILED")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(result["diagnostics"]["provider_warnings"])


class TestAutonomousRunSurfacesPartialFailure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())
        self.orch.db.save_product_settings(dict(STOCKPILOT_SETTINGS))

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _stub_engine(self, status: str = "PARTIAL_FAILURE"):
        candidate = {
            "name": "More Retail",
            "company_name": "More Retail",
            "domain": "moreretail.in",
            "website": "https://moreretail.in",
            "category": "Retail",
            "industry": "Retail",
            "source_urls": ["https://moreretail.in/about"],
            "supporting_evidence": [],
        }

        partial_warnings = [] if status == "SUCCESS" else [
            "Structured provider 'wikipedia_api' returned partial data "
            "(20 title(s) failed); results may be incomplete."
        ]
        failed_details = 0 if status == "SUCCESS" else 20

        def fake_generate(**kwargs):
            self.orch.discovery_engine.last_match_diagnostics = {
                "status": "OK",
                "search_status": "SUCCESS",
                "errors": [],
                "structured_status": status,
                "structured_provider_warnings": list(partial_warnings),
                "structured_failed_detail_titles_count": failed_details,
                "structured_discovery": {
                    "status": status,
                    "providers": {"wikipedia_api": {"status": status, "failed_detail_titles_count": failed_details}},
                    "provider_statuses": {"wikipedia_api": status},
                    "provider_warnings": list(partial_warnings),
                    "failed_detail_titles_count": failed_details,
                },
                "identity_ownership_unverified": [
                    {
                        "code": IDENTITY_OWNERSHIP_UNVERIFIED,
                        "candidate": "FreshCart Traders",
                        "source_domain": "grocerybytesdaily.com",
                        "source_url": "https://www.grocerybytesdaily.com/freshcart",
                    }
                ],
            }
            return [candidate]

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = lambda *a, **k: {"status": "NOT_FOUND"}

    def test_partial_failure_reaches_run_response_and_persisted_run(self):
        self._stub_engine()
        result = self.orch._run_autonomous_discovery_impl()

        self.assertEqual(result["status"], "COMPLETED", "a partial run is not a total failure")
        diagnostics = result["diagnostics"]
        self.assertEqual(diagnostics["structured_status"], "PARTIAL_FAILURE")
        self.assertTrue(diagnostics["partial_failure"])
        self.assertEqual(diagnostics["failed_detail_titles_count"], 20)
        self.assertTrue(diagnostics["structured_provider_warnings"])
        self.assertEqual(diagnostics["identity_ownership_unverified"][0]["source_domain"], "grocerybytesdaily.com")
        self.assertTrue(any("partial data" in w for w in result["warnings"]))
        self.assertTrue(any("20 Wikipedia detail title(s) failed" in w for w in result["warnings"]))

        persisted = self.orch.db.get_discovery_run(result["run_id"])
        self.assertTrue(
            any("partial data" in w for w in persisted["warnings"]),
            "provider warnings must be persisted with the run",
        )

    def test_all_successful_run_has_no_partial_warnings(self):
        self._stub_engine(status="SUCCESS")
        result = self.orch._run_autonomous_discovery_impl()
        self.assertFalse(result["diagnostics"]["partial_failure"])
        self.assertFalse(any("partial" in w.lower() for w in result["warnings"]))


# ---------------------------------------------------------------- test doubles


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

    def search_with_status(self, query, max_results=None, mode="auto"):
        results = list(self.research) if mode == "research" else list(self.discovery)
        return {"status": "SUCCESS" if results else "NO_RESULTS", "results": results, "error": None}

    def search(self, query, max_results=None):
        return self.search_with_status(query, max_results)["results"]


if __name__ == "__main__":
    unittest.main()
