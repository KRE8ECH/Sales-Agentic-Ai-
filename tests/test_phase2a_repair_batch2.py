"""Phase 2A repair (batch 2) regression tests.

Covers:
  1. single-flight autonomous discovery (lock, 409 conflict, UI messaging),
  2. identity ownership (a source may only nominate a company it plausibly owns),
  3. failed Wikipedia detail batches (per-title accounting + partial status),
  4. explicit limit validation (no silent "unlimited" on malformed input).

All HTTP is served by in-memory fakes: these tests are fully offline.
"""

import io
import json
import os
import re
import tempfile
import threading
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.cli import handle_autonomous_discovery
from sales_agent.commands import parse_user_command, validate_discovery_limit
from sales_agent.db import Database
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

NEWS_ONLY = {
    "title": "More Retail plans 200 new stores across India",
    "url": "https://economictimes.indiatimes.com/news/retail/more-retail-expansion",
    "snippet": "More Retail announced 200 new stores and a new distribution centre in India.",
}


def _profile(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return extract_product_profile(settings or STOCKPILOT_SETTINGS)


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
        results = list(self.research) if mode == "research" else list(self.discovery)
        return {"status": "SUCCESS" if results else "NO_RESULTS", "results": results, "error": None}

    def search(self, query, max_results=None):
        return self.search_with_status(query, max_results)["results"]


def _discover_with(items, research_items=None) -> List[Dict[str, Any]]:
    engine = CompanyDiscoveryEngine(
        ollama=_OfflineLLM(),
        search_tool=_ModeSearchTool(discovery=items, research=research_items or []),
        page_fetcher=lambda _u: None,
        structured_provider=_NoStructuredProvider(),
    )
    return engine._generate_dynamic_candidates_for_product(
        my_product_settings=STOCKPILOT_SETTINGS, max_pages=0
    )


# ----------------------------------------------------------------- provided helpers


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


class FakeSession:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: List[Any] = []

    def get(self, url, params=None, headers=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        return self.handler(url, params)


def _wiki_handler(titles: List[str], fail_on_detail_request: Optional[int] = None):
    """Wikipedia handler with N titles; optionally fails one detail request (1-based)."""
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
                # A hard 4xx fails immediately (no retries), like an upstream rejection.
                return _FakeResponse({"error": "boom"}, 400)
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
        session=FakeSession(handler), request_interval_seconds=0
    )


# =============================================================== 1. single-flight


class TestSingleFlightDiscovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def test_second_request_does_not_start_a_run(self):
        with patch.object(self.orch, "_run_autonomous_discovery_impl") as impl:
            self.orch._discovery_run_lock.acquire()
            try:
                res = self.orch.run_autonomous_discovery()
            finally:
                self.orch._discovery_run_lock.release()
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["error_code"], "DISCOVERY_ALREADY_RUNNING")
        self.assertIsNone(res["run_id"])
        self.assertEqual(res["summary"], {})
        impl.assert_not_called()

    def test_lock_is_released_after_success_and_after_failure(self):
        with patch.object(self.orch, "_run_autonomous_discovery_impl", return_value={"status": "success"}):
            self.assertEqual(self.orch.run_autonomous_discovery()["status"], "success")
        self.assertFalse(self.orch._discovery_run_lock.locked())

        with patch.object(
            self.orch, "_run_autonomous_discovery_impl", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                self.orch.run_autonomous_discovery()
        self.assertFalse(
            self.orch._discovery_run_lock.locked(),
            "The lock must be released when a run raises",
        )

        # After a failure a new run must be accepted again.
        with patch.object(self.orch, "_run_autonomous_discovery_impl", return_value={"status": "success"}):
            self.assertEqual(self.orch.run_autonomous_discovery()["status"], "success")

    def test_concurrent_callers_only_execute_one_run(self):
        started = threading.Event()
        release = threading.Event()
        calls: List[Dict[str, Any]] = []

        def slow_impl(**kwargs):
            calls.append(kwargs)
            started.set()
            release.wait(5)
            return {"status": "success"}

        results: Dict[str, Any] = {}
        with patch.object(self.orch, "_run_autonomous_discovery_impl", side_effect=slow_impl):
            worker = threading.Thread(
                target=lambda: results.setdefault("first", self.orch.run_autonomous_discovery()),
                daemon=True,
            )
            worker.start()
            self.assertTrue(started.wait(5), "first run did not start")
            results["second"] = self.orch.run_autonomous_discovery()
            release.set()
            worker.join(5)

        self.assertEqual(len(calls), 1, "only one discovery run may execute at a time")
        self.assertEqual(results["second"]["error_code"], "DISCOVERY_ALREADY_RUNNING")
        self.assertEqual(results["first"]["status"], "success")
        self.assertFalse(self.orch._discovery_run_lock.locked())


class _OrchestratorStub:
    """Minimal orchestrator double for HTTP-level tests."""

    def __init__(self, result: Optional[Dict[str, Any]] = None):
        self.result = result or {"status": "success", "summary": {}}
        self.calls: List[Dict[str, Any]] = []

    def run_autonomous_discovery(self, limit=None, category=None, custom_companies=None):
        self.calls.append({"limit": limit, "category": category})
        return self.result


def _post(path: str, body: Dict[str, Any], orchestrator) -> Dict[str, Any]:
    captured: Dict[str, Any] = {}
    handler = AgentWebHandler.__new__(AgentWebHandler)
    raw = json.dumps(body).encode("utf-8")
    with patch("sales_agent.web_ui.orchestrator", orchestrator):
        handler.send_json = lambda data, status=200: captured.update({"status": status, "data": data})
        handler.headers = {"Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler.path = path
        handler.do_POST()
    return captured


class TestHttpSingleFlight(unittest.TestCase):
    def test_second_api_request_returns_409(self):
        stub = _OrchestratorStub({
            "status": "error",
            "error_code": "DISCOVERY_ALREADY_RUNNING",
            "error": "An autonomous discovery run is already in progress in this process.",
            "summary": {},
        })
        out = _post("/api/autonomous-discover", {}, stub)
        self.assertEqual(out["status"], 409)
        self.assertEqual(out["data"]["error_code"], "DISCOVERY_ALREADY_RUNNING")
        self.assertIn("already in progress", out["data"]["error"])

    def test_chat_command_reports_in_progress_run(self):
        stub = _OrchestratorStub({
            "status": "error",
            "error_code": "DISCOVERY_ALREADY_RUNNING",
            "error": "already running",
            "summary": {},
        })
        out = _post("/api/chat", {"message": "discover"}, stub)
        self.assertEqual(out["status"], 200)
        self.assertIn("already in progress", out["data"]["reply"])
        self.assertEqual(len(stub.calls), 1)

    def test_ui_tells_the_user_a_run_is_active(self):
        self.assertIn("already in progress", HTML_PAGE)
        self.assertIn("browser abort does not cancel it", HTML_PAGE)
        # The 120s browser timeout must still be documented as non-cancelling.
        self.assertIn("}, 120000);", HTML_PAGE)


# ========================================================= 2. identity ownership


class TestIdentityOwnership(unittest.TestCase):
    def test_unknown_publisher_host_cannot_nominate_a_company(self):
        publisher = {
            "title": "DMart plans 200 new stores across India",
            "url": "https://retailwire.in/news/dmart-expansion",
            "snippet": "DMart announced 200 new stores and a new distribution centre in India.",
        }
        self.assertEqual(_discover_with([publisher]), [])

    def test_third_party_blog_or_guest_post_cannot_create_identity(self):
        guest_post = {
            "title": "How DMart forecasts inventory across 300 stores",
            "url": "https://growthagency.example/blog/dmart-inventory-forecasting",
            "snippet": "DMart uses demand planning software to forecast inventory in India.",
        }
        self.assertEqual(_discover_with([guest_post]), [])

    def test_company_owned_blog_page_can_create_identity(self):
        owned_blog = {
            "title": "More Retail — Supply Chain Blog",
            "url": "https://moreretail.in/blog/supply-chain",
            "snippet": "More Retail expands supply chain operations across India.",
        }
        names = [c["name"] for c in _discover_with([owned_blog])]
        self.assertEqual(names, ["More Retail"])

    def test_company_website_can_create_identity_with_its_own_domain(self):
        about = {
            "title": "More Retail — About Us",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution across India.",
        }
        candidates = _discover_with([about])
        self.assertEqual([c["name"] for c in candidates], ["More Retail"])
        self.assertEqual(candidates[0]["domain"], "moreretail.in")

    def test_news_can_only_enrich_an_already_grounded_company(self):
        about = {
            "title": "More Retail — About Us",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution across India.",
        }
        names = [c["name"] for c in _discover_with([about, dict(NEWS_ONLY)])]
        self.assertEqual(names, ["More Retail"], "news must not add a second company")

        candidates = _discover_with([about, dict(NEWS_ONLY)])
        more = candidates[0]
        self.assertIn(NEWS_ONLY["url"], more.get("source_urls") or [])

    def test_ownership_rule_also_applies_to_direct_extraction(self):
        profile = _profile()
        publisher_mention = {
            "title": "DMart plans 200 new stores",
            "url": "https://retailwire.in/news/dmart-expansion",
            "snippet": "DMart announced expansion across India.",
        }
        self.assertEqual(extract_companies_from_evidence([publisher_mention], profile), [])
        self.assertEqual(
            extract_companies_from_evidence([publisher_mention], profile, identity_source_types={"company_site"}),
            [],
        )
        owned = {
            "title": "More Retail — About Us",
            "url": "https://moreretail.in/about",
            "snippet": "More Retail operates grocery stores and distribution across India.",
        }
        self.assertEqual(
            [c["company_name"] for c in extract_companies_from_evidence([owned], profile)],
            ["More Retail"],
        )


# ================================================== 3. failed detail batch accounting


class TestFailedDetailBatches(unittest.TestCase):
    def _run(self, fail_on: Optional[int]):
        titles = [f"Retail Fixture {i}" for i in range(45)]  # 20 + 20 + 5 batches
        result = _provider(_wiki_handler(titles, fail_on_detail_request=fail_on)).discover(
            _profile(), limit=None
        )
        return titles, result

    def test_first_batch_failure(self):
        self._assert_partial(fail_on=1, failed_count=20, expected_candidates=25)

    def test_middle_batch_failure(self):
        self._assert_partial(fail_on=2, failed_count=20, expected_candidates=25)

    def test_final_batch_failure(self):
        self._assert_partial(fail_on=3, failed_count=5, expected_candidates=40)

    def test_no_failure_reports_success(self):
        _titles, result = self._run(None)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]
        self.assertEqual(stats["status"], "SUCCESS")
        self.assertEqual(stats["detail_request_failures"], 0)
        self.assertEqual(stats["failed_detail_titles_count"], 0)
        self.assertEqual(stats["failed_detail_titles"], [])
        self.assertEqual(len(result["candidates"]), 45)

    def _assert_partial(self, fail_on: int, failed_count: int, expected_candidates: int):
        titles, result = self._run(fail_on)
        stats = result["diagnostics"]["providers"]["wikipedia_api"]

        self.assertEqual(stats["detail_request_failures"], 1)
        self.assertEqual(stats["failed_detail_titles_count"], failed_count)
        self.assertEqual(len(stats["failed_detail_titles"]), min(failed_count, 25))
        self.assertTrue(stats["detail_partial_failure"])
        self.assertEqual(stats["status"], "PARTIAL_FAILURE")
        # Failed requests must never be reported as missing articles.
        self.assertEqual(stats["missing_article_titles"], [])
        # Successfully retrieved batches are preserved.
        self.assertEqual(len(result["candidates"]), expected_candidates)
        surviving = {c["name"] for c in result["candidates"]}
        failed_set = set(stats["failed_detail_titles"])
        self.assertFalse(
            surviving & failed_set,
            "a title from a failed batch must not appear as a candidate",
        )
        self.assertTrue(set(titles) - failed_set <= surviving | set(stats["failed_detail_titles"]))


# ========================================================= 4. explicit limit validation


class TestLimitValidation(unittest.TestCase):
    def test_validator_accepts_blank_and_positive_integers_only(self):
        self.assertEqual(validate_discovery_limit(None), (None, None))
        self.assertEqual(validate_discovery_limit(""), (None, None))
        self.assertEqual(validate_discovery_limit("   "), (None, None))
        self.assertEqual(validate_discovery_limit(7), (7, None))
        self.assertEqual(validate_discovery_limit("7"), (7, None))
        self.assertEqual(validate_discovery_limit(3.0), (3, None))
        for bad in ("2.5", "abc", "-3", 0, -5, 2.5, True):
            limit, error = validate_discovery_limit(bad)
            self.assertIsNone(limit, f"{bad!r} must not be accepted")
            self.assertTrue(error, f"{bad!r} must return an error")

    def test_chat_command_rejects_malformed_limits(self):
        for bad in ("discover --limit 2.5", "discover --limit abc", "discover --limit -3", "discover --limit"):
            parsed = parse_user_command(bad)
            self.assertEqual(parsed["type"], "autonomous_discovery")
            self.assertTrue(parsed.get("error"), f"{bad!r} must be a validation error")
            self.assertIsNone(parsed["limit"])
        ok = parse_user_command("discover --limit 42")
        self.assertEqual(ok["limit"], 42)
        self.assertIsNone(ok.get("error"))
        unlimited = parse_user_command("discover")
        self.assertIsNone(unlimited["limit"])
        self.assertIsNone(unlimited.get("error"))

    def test_cli_argument_parser_rejects_malformed_limits(self):
        from main import build_parser

        parser = build_parser()
        self.assertIsNone(parser.parse_args(["--discover"]).limit)
        self.assertEqual(parser.parse_args(["--discover", "--limit", "5"]).limit, 5)
        for bad in ("2.5", "abc", "-3", "0"):
            with self.assertRaises(SystemExit):
                parser.parse_args(["--discover", "--limit", bad])

    def test_cli_handler_refuses_invalid_limit_without_running(self):
        called: List[Any] = []

        class _FakeOrchestrator:
            def run_autonomous_discovery(self, limit):
                called.append(limit)
                return {}

        with patch("sales_agent.cli._display_discovery_summary_and_review"):
            handle_autonomous_discovery(_FakeOrchestrator(), limit=-2)
            handle_autonomous_discovery(_FakeOrchestrator(), limit=0)
        self.assertEqual(called, [], "an invalid limit must never start a run")

    def test_web_api_rejects_malformed_limits_and_keeps_blank_as_unlimited(self):
        for bad in ("2.5", "abc", -3, 0):
            stub = _OrchestratorStub()
            out = _post("/api/autonomous-discover", {"limit": bad}, stub)
            self.assertEqual(out["status"], 400, f"{bad!r} must be rejected")
            self.assertIn("Invalid discovery limit", out["data"]["error"])
            self.assertEqual(stub.calls, [], "no run may start for invalid input")

        for blank in ({}, {"limit": None}, {"limit": ""}):
            stub = _OrchestratorStub()
            out = _post("/api/autonomous-discover", blank, stub)
            self.assertEqual(out["status"], 200)
            self.assertIsNone(stub.calls[0]["limit"])

        stub = _OrchestratorStub()
        _post("/api/autonomous-discover", {"limit": 4}, stub)
        self.assertEqual(stub.calls[0]["limit"], 4)

    def test_chat_endpoint_returns_validation_error_without_running(self):
        stub = _OrchestratorStub()
        out = _post("/api/chat", {"message": "discover --limit abc"}, stub)
        self.assertIn("Invalid discovery limit", out["data"]["reply"])
        self.assertEqual(stub.calls, [])


if __name__ == "__main__":
    unittest.main()
