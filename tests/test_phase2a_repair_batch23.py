"""Phase 2A targeted repair batch 2.3 regression tests.

Covers only Wikidata SPARQL pagination failure reporting:
  * all requested pages successful -> SUCCESS,
  * an earlier page/query succeeded and a later page/query failed -> PARTIAL_FAILURE,
  * nothing succeeded -> FAILED,
  * candidates from successful pages are preserved,
  * a later success never restores SUCCESS over an earlier failure.

All HTTP is served by in-memory fakes; these tests are fully offline and product-neutral.
"""

import re
import unittest
from typing import Any, Dict, List, Optional, Tuple

from sales_agent.search.product_intelligence import extract_product_profile
from sales_agent.search.structured_company_discovery import (
    StructuredCompanyDiscoveryProvider,
    _industry_terms,
)

GENERIC_SETTINGS = {
    "product_name": "LedgerLoop",
    "what_it_does": "automated inventory reconciliation for multi-site retailers and distributors",
    "problems_solved": "manual reconciliation, stock discrepancies, slow month-end close",
    # One industry keeps SPARQL query fan-out out of the pagination assertions.
    "target_industries": "Retail",
    "target_geography": "India",
    "target_company_size": "SMB and mid-market (10-500 employees)",
    "target_buyer_roles": "Operations Managers, Supply Chain Managers",
    "min_fit_score": "60",
}

PAGE_SIZE = 200  # mirrors structured_company_discovery._SPARQL_PAGE_SIZE


def _profile() -> Dict[str, Any]:
    return extract_product_profile(dict(GENERIC_SETTINGS))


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


def _sparql_rows(count: int, start: int = 0) -> Dict[str, Any]:
    return {
        "results": {
            "bindings": [
                {
                    "companyLabel": {"value": f"Retail Fixture {start + i}"},
                    "industryLabel": {"value": "Retail"},
                    "company": {"value": f"http://www.wikidata.org/entity/Q{100000 + start + i}"},
                }
                for i in range(count)
            ]
        }
    }


def _sparql_handler(
    fail_offsets: Tuple[int, ...] = (),
    page_rows: Optional[Dict[int, int]] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """Serve SPARQL pages keyed by OFFSET; `fail_offsets` returns a non-retried 400."""
    rows_by_offset = page_rows if page_rows is not None else {0: PAGE_SIZE, PAGE_SIZE: 40}
    state: Dict[str, Any] = {"offsets": []}

    def handler(url: str, params: Dict[str, Any]) -> _FakeResponse:
        if "query.wikidata.org" in url:
            query = str(params.get("query") or "")
            match = re.search(r"OFFSET\s+(\d+)\s*$", query)
            offset = int(match.group(1)) if match else 0
            state["offsets"].append(offset)
            if offset in fail_offsets:
                # 400 is not retried by the transport, keeping the failure immediate.
                return _FakeResponse({"error": "sparql endpoint unavailable"}, 400)
            return _FakeResponse(_sparql_rows(rows_by_offset.get(offset, 0), start=offset))
        # Wikipedia returns no titles, so every candidate must come from Wikidata.
        if params.get("list") == "search":
            return _FakeResponse({"query": {"search": [], "searchinfo": {"totalhits": 0}}})
        if params.get("list") == "categorymembers":
            return _FakeResponse({"query": {"categorymembers": []}})
        return _FakeResponse({}, 404)

    return handler, state


def _provider(handler) -> StructuredCompanyDiscoveryProvider:
    return StructuredCompanyDiscoveryProvider(
        session=_FakeSession(handler), request_interval_seconds=0
    )


class TestWikidataPaginationStatus(unittest.TestCase):
    def test_all_pages_successful_is_success(self):
        handler, state = _sparql_handler()
        result = _provider(handler).discover(_profile(), limit=None)

        diag = result["diagnostics"]
        self.assertEqual(diag["providers"]["wikidata_sparql"]["status"], "SUCCESS")
        self.assertEqual(diag["status"], "SUCCESS")
        self.assertEqual(diag["provider_warnings"], [])
        self.assertEqual(state["offsets"], [0, PAGE_SIZE], "pagination is followed to the end")
        self.assertEqual(len(result["candidates"]), PAGE_SIZE + 40)

    def test_second_page_failing_is_partial_failure(self):
        handler, state = _sparql_handler(fail_offsets=(PAGE_SIZE,))
        result = _provider(handler).discover(_profile(), limit=None)

        diag = result["diagnostics"]
        provider = diag["providers"]["wikidata_sparql"]
        self.assertEqual(provider["status"], "PARTIAL_FAILURE")
        self.assertEqual(diag["status"], "PARTIAL_FAILURE")
        self.assertTrue(provider["errors"], "the failed request must be recorded")
        self.assertTrue(any("partial data" in w for w in diag["provider_warnings"]))
        self.assertTrue(any("request error" in w for w in result["limitations"]))
        self.assertEqual(len(result["candidates"]), PAGE_SIZE, "page 1 candidates are preserved")
        self.assertEqual(state["offsets"], [0, PAGE_SIZE], "pagination stops at the failed page")

    def test_first_page_failing_is_failed_with_no_candidates(self):
        handler, state = _sparql_handler(fail_offsets=(0,))
        result = _provider(handler).discover(_profile(), limit=None)

        diag = result["diagnostics"]
        self.assertEqual(diag["providers"]["wikidata_sparql"]["status"], "FAILED")
        self.assertEqual(diag["status"], "FAILED")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(diag["providers"]["wikidata_sparql"]["errors"])
        self.assertEqual(
            state["offsets"], [0], "pagination never skips a failed page to fetch the next one"
        )

    def test_all_pages_failing_is_failed(self):
        handler, _state = _sparql_handler(fail_offsets=(0, PAGE_SIZE))
        result = _provider(handler).discover(_profile(), limit=None)

        diag = result["diagnostics"]
        self.assertEqual(diag["providers"]["wikidata_sparql"]["status"], "FAILED")
        self.assertEqual(diag["status"], "FAILED")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(diag["provider_warnings"])


class TestWikidataRepeatedQueries(unittest.TestCase):
    """`_discover_from_wikidata` may run once per iteration with shared provider stats."""

    def _call(self, stats: Dict[str, Any], fail_offsets: Tuple[int, ...] = ()) -> List[Dict[str, Any]]:
        handler, _state = _sparql_handler(fail_offsets=fail_offsets)
        provider = _provider(handler)
        # Mirror discover(): industry terms are normalised before matching Wikidata labels.
        return provider._discover_from_wikidata(
            ["Q668"], _industry_terms(["Retail"]), [], stats
        )

    def test_failed_query_then_successful_query_is_partial_failure(self):
        stats: Dict[str, Any] = {"status": "NOT_RUN", "pages": 0, "requests": 0, "errors": []}

        first = self._call(stats, fail_offsets=(0,))
        self.assertEqual(first, [])
        self.assertEqual(stats["status"], "FAILED")

        # "First page failed, second page successful": a later query succeeds after a total
        # failure, which can only be a partial provider run.
        second = self._call(stats)
        self.assertEqual(stats["status"], "PARTIAL_FAILURE")
        self.assertEqual(len(second), PAGE_SIZE + 40)
        self.assertTrue(stats["errors"], "the earlier failure stays recorded")

        # A further fully successful query must not restore SUCCESS.
        third = self._call(stats)
        self.assertEqual(stats["status"], "PARTIAL_FAILURE")
        self.assertEqual(len(third), PAGE_SIZE + 40)

    def test_partial_query_then_successful_query_stays_partial(self):
        stats: Dict[str, Any] = {"status": "NOT_RUN", "pages": 0, "requests": 0, "errors": []}

        first = self._call(stats, fail_offsets=(PAGE_SIZE,))
        self.assertEqual(stats["status"], "PARTIAL_FAILURE")
        self.assertEqual(len(first), PAGE_SIZE, "successful page candidates survive")

        second = self._call(stats)
        self.assertEqual(stats["status"], "PARTIAL_FAILURE")
        self.assertEqual(len(second), PAGE_SIZE + 40)
        self.assertTrue(stats["errors"])

    def test_repeated_total_failures_stay_failed(self):
        stats: Dict[str, Any] = {"status": "NOT_RUN", "pages": 0, "requests": 0, "errors": []}
        self.assertEqual(self._call(stats, fail_offsets=(0,)), [])
        self.assertEqual(stats["status"], "FAILED")
        self.assertEqual(self._call(stats, fail_offsets=(0,)), [])
        self.assertEqual(stats["status"], "FAILED")
        self.assertEqual(stats["pages"], 0)

    def test_successful_queries_accumulate_as_success(self):
        stats: Dict[str, Any] = {"status": "NOT_RUN", "pages": 0, "requests": 0, "errors": []}
        self.assertEqual(len(self._call(stats)), PAGE_SIZE + 40)
        self.assertEqual(stats["status"], "SUCCESS")
        self.assertEqual(len(self._call(stats)), PAGE_SIZE + 40)
        self.assertEqual(stats["status"], "SUCCESS", "healthy iterations keep reporting success")


if __name__ == "__main__":
    unittest.main()
