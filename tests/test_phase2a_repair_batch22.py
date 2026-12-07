"""Phase 2A targeted repair batch 2.2 regression tests.

Covers only the three confirmed review findings:
  D1. A Wikipedia search-pagination failure after successful pages is PARTIAL_FAILURE,
      never a truncated list reported as SUCCESS (and never FAILED when data was returned).
  D3. Domain normalisation strips a trailing root dot without breaking schemes, ports,
      www, subdomains or aggregator detection.
  D4. Structured discovery diagnostics are retrievable through get_discovery_review().

All HTTP is served by in-memory fakes; these tests are fully offline and product-neutral.
"""

import os
import tempfile
import unittest
from typing import Any, Dict, List, Optional

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.product_intelligence import (
    _domain_matches_company,
    extract_product_profile,
    is_aggregator_domain,
    normalize_domain,
)
from sales_agent.search.structured_company_discovery import StructuredCompanyDiscoveryProvider

GENERIC_SETTINGS = {
    "product_name": "LedgerLoop",
    "what_it_does": "automated inventory reconciliation for multi-site retailers and distributors",
    "problems_solved": "manual reconciliation, stock discrepancies, slow month-end close",
    "target_industries": "Retail, Wholesale, Distribution, FMCG",
    "target_geography": "India",
    "target_company_size": "SMB and mid-market (10-500 employees)",
    "target_buyer_roles": "Operations Managers, Supply Chain Managers, Finance Managers",
    "min_fit_score": "60",
}


def _profile(single_industry: bool = True) -> Dict[str, Any]:
    settings = dict(GENERIC_SETTINGS)
    if single_industry:
        # Pagination behaviour is per query; one industry isolates it from query fan-out.
        settings["target_industries"] = "Retail"
    return extract_product_profile(settings)


# ------------------------------------------------------------------ fakes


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


def _wiki_handler(titles: List[str], fail_search_page: Optional[Any] = None):
    """Serve paginated Wikipedia search + detail responses; optionally fail one search page."""
    page_size = 50
    state = {"search_calls": 0}

    def handler(url: str, params: Dict[str, Any]) -> _FakeResponse:
        if "query.wikidata.org" in url:
            return _FakeResponse({"results": {"bindings": []}})
        if "wikidata.org" in url:
            return _FakeResponse({"entities": {}})
        if params.get("list") == "search":
            state["search_calls"] += 1
            if fail_search_page == "all" or (
                isinstance(fail_search_page, int) and state["search_calls"] == fail_search_page
            ):
                # 400 is not retried by the transport, so the failure is immediate.
                return _FakeResponse({"error": "search pagination unavailable"}, 400)
            offset = int(params.get("sroffset") or 0)
            batch = titles[offset:offset + page_size]
            return _FakeResponse({
                "query": {
                    "search": [{"title": t} for t in batch],
                    "searchinfo": {"totalhits": len(titles)},
                }
            })
        if params.get("list") == "categorymembers":
            return _FakeResponse({"query": {"categorymembers": []}})
        if "extracts" in str(params.get("prop") or ""):
            requested = str(params.get("titles") or "").split("|")
            return _FakeResponse({"query": {"pages": [
                {
                    "title": t,
                    "pageprops": {},
                    "extract": f"{t} is an Indian retail company operating stores.",
                }
                for t in requested
            ]}})
        return _FakeResponse({}, 404)

    return handler


def _provider(handler) -> StructuredCompanyDiscoveryProvider:
    return StructuredCompanyDiscoveryProvider(
        session=_FakeSession(handler), request_interval_seconds=0
    )


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


# ------------------------------------------------- D1: search pagination failure


class TestSearchPaginationPartialFailure(unittest.TestCase):
    def _titles(self, count: int = 120) -> List[str]:
        return [f"Retail Fixture {i}" for i in range(count)]

    def test_later_search_page_failure_is_partial_failure(self):
        # Page 1 succeeds (50 titles); page 2 fails. Reporting SUCCESS would hide a
        # truncated title set, and FAILED would discard the data that was returned.
        result = _provider(_wiki_handler(self._titles(120), fail_search_page=2)).discover(
            _profile(), limit=None
        )
        diag = result["diagnostics"]
        self.assertEqual(diag["providers"]["wikipedia_api"]["status"], "PARTIAL_FAILURE")
        self.assertEqual(diag["status"], "PARTIAL_FAILURE")
        self.assertTrue(diag["provider_warnings"])
        self.assertTrue(any("partial data" in w for w in result["limitations"]))
        self.assertEqual(
            len(result["candidates"]), 50, "titles from the successful page must be preserved"
        )

    def test_first_search_page_failure_is_failed(self):
        result = _provider(_wiki_handler(self._titles(120), fail_search_page="all")).discover(
            _profile(), limit=None
        )
        self.assertEqual(result["diagnostics"]["providers"]["wikipedia_api"]["status"], "FAILED")
        self.assertEqual(result["diagnostics"]["status"], "FAILED")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(result["diagnostics"]["provider_warnings"])

    def test_complete_pagination_is_success(self):
        result = _provider(_wiki_handler(self._titles(120))).discover(_profile(), limit=None)
        self.assertEqual(result["diagnostics"]["providers"]["wikipedia_api"]["status"], "SUCCESS")
        self.assertEqual(result["diagnostics"]["status"], "SUCCESS")
        self.assertEqual(result["diagnostics"]["provider_warnings"], [])
        self.assertEqual(len(result["candidates"]), 120, "all pages are paginated through")


# --------------------------------------------------------- D3: trailing dot hosts


class TestTrailingDotDomainNormalization(unittest.TestCase):
    def test_scheme_port_www_and_trailing_dot(self):
        self.assertEqual(normalize_domain("HTTPS://WWW.Example.COM.:8443/path?q=1"), "example.com")

    def test_bare_host_with_trailing_dot(self):
        self.assertEqual(normalize_domain("example.com."), "example.com")
        self.assertEqual(normalize_domain("example.com..."), "example.com")
        self.assertEqual(normalize_domain("www.example.com."), "example.com")

    def test_subdomains_are_preserved(self):
        self.assertEqual(normalize_domain("in.pg.com."), "in.pg.com")
        self.assertEqual(normalize_domain("shop.moreretail.in"), "shop.moreretail.in")

    def test_alias_ownership_survives_trailing_dot(self):
        self.assertTrue(
            _domain_matches_company("DMart", "https://www.avenuesupermarts.com./about")
        )
        self.assertTrue(_domain_matches_company("Zomato", "https://eternal.com./investors"))
        self.assertFalse(
            _domain_matches_company("Zomato", "https://eternal.example.com./about")
        )

    def test_aggregator_detection_survives_trailing_dot(self):
        self.assertTrue(is_aggregator_domain("www.economictimes.indiatimes.com."))
        self.assertTrue(is_aggregator_domain("https://www.linkedin.com./in/some-person"))
        self.assertTrue(is_aggregator_domain("indiamart.com."))
        self.assertFalse(is_aggregator_domain("moreretail.in."))


# ------------------------------- D4: diagnostics through the review/retrieval path


class TestReviewExposesStructuredDiagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())
        self.orch.db.save_product_settings(dict(GENERIC_SETTINGS))

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _stub_engine(self, status: str):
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
                    "providers": {
                        "wikipedia_api": {
                            "status": status,
                            "failed_detail_titles_count": failed_details,
                        }
                    },
                    "provider_statuses": {"wikipedia_api": status},
                    "provider_warnings": list(partial_warnings),
                    "failed_detail_titles_count": failed_details,
                },
                "identity_ownership_unverified": [],
            }
            return [candidate]

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = lambda *a, **k: {"status": "NOT_FOUND"}

    def test_partial_run_diagnostics_are_retrievable_by_run_id(self):
        self._stub_engine("PARTIAL_FAILURE")
        result = self.orch._run_autonomous_discovery_impl()

        review = self.orch.get_discovery_review(run_id=result["run_id"])
        self.assertEqual(review["run"]["run_id"], result["run_id"])
        self.assertEqual(review["diagnostics"], result["diagnostics"])
        self.assertEqual(review["diagnostics"]["structured_status"], "PARTIAL_FAILURE")
        self.assertEqual(review["diagnostics"]["failed_detail_titles_count"], 20)
        self.assertTrue(review["diagnostics"]["structured_provider_statuses"]["wikipedia_api"])
        self.assertTrue(review["diagnostics"]["structured_provider_warnings"])
        self.assertTrue(review["diagnostics"]["partial_failure"])
        self.assertTrue(any("partial data" in w for w in review["run"]["warnings"]))

    def test_diagnostics_are_also_returned_for_the_latest_run(self):
        self._stub_engine("PARTIAL_FAILURE")
        self.orch._run_autonomous_discovery_impl()
        self._stub_engine("SUCCESS")
        latest_result = self.orch._run_autonomous_discovery_impl()

        review = self.orch.get_discovery_review()
        self.assertEqual(review["run"]["run_id"], latest_result["run_id"])
        self.assertEqual(review["diagnostics"]["structured_status"], "SUCCESS")
        self.assertFalse(review["diagnostics"]["partial_failure"])

    def test_run_without_persisted_diagnostics_returns_empty_dict(self):
        self.orch.db.create_discovery_run("run_legacy_seed", "LedgerLoop", {}, ["q"])
        self.orch.db.complete_discovery_run(
            "run_legacy_seed", "COMPLETED", {"unique_companies_discovered": 1}
        )
        review = self.orch.get_discovery_review(run_id="run_legacy_seed")
        self.assertEqual(review["diagnostics"], {}, "no diagnostics are ever invented")

    def test_unknown_run_id_still_returns_empty_diagnostics(self):
        missing = self.orch.get_discovery_review(run_id="run_does_not_exist")
        self.assertIsNone(missing["run"])
        self.assertEqual(missing["diagnostics"], {})


if __name__ == "__main__":
    unittest.main()
