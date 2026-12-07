import os
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.search import duckduckgo as ddg_module
from sales_agent.search import web_fetcher as wf_module
from sales_agent.search.duckduckgo import DuckDuckGoSearchTool
from sales_agent.search.web_fetcher import SafeWebFetcher


class _Response:
    def __init__(self, status_code=200, body="", headers=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.encoding = "utf-8"
        self.closed = False

    def json(self):
        return {}

    def iter_content(self, chunk_size=16384):
        if self._body:
            yield self._body.encode("utf-8")

    def close(self):
        self.closed = True


def _slow_get(*_args, **_kwargs):
    time.sleep(0.25)
    return _Response(200, "<html></html>")


class TestBoundedSearchProviders(unittest.TestCase):
    def _tool(self):
        return DuckDuckGoSearchTool(cache_ttl_seconds=0, connect_timeout=0.05, read_timeout=0.05)

    def test_bing_html_wall_clock_deadline(self):
        tool = self._tool()
        with patch("sales_agent.search.duckduckgo._http_hard_deadline", return_value=0.03):
            with patch("sales_agent.search.duckduckgo.requests.get", side_effect=_slow_get):
                results, error = tool._search_bing_html("acme", 1)
        self.assertEqual(results, [])
        self.assertIn("provider=bing_html", error)
        self.assertIn("category=timeout", error)

    def test_bing_news_rss_wall_clock_deadline(self):
        tool = self._tool()
        with patch("sales_agent.search.duckduckgo._http_hard_deadline", return_value=0.03):
            with patch("sales_agent.search.duckduckgo.requests.get", side_effect=_slow_get):
                results, error = tool._search_bing_news_rss("acme", 1)
        self.assertEqual(results, [])
        self.assertIn("provider=bing_news_rss", error)
        self.assertIn("category=timeout", error)

    def test_google_news_rss_wall_clock_deadline(self):
        tool = self._tool()
        with patch("sales_agent.search.duckduckgo._http_hard_deadline", return_value=0.03):
            with patch("sales_agent.search.duckduckgo.requests.get", side_effect=_slow_get):
                results, error = tool._search_google_news_rss("acme", 1)
        self.assertEqual(results, [])
        self.assertIn("provider=google_news_rss", error)
        self.assertIn("category=timeout", error)

    def test_duckduckgo_html_wall_clock_deadline(self):
        tool = self._tool()
        with patch("sales_agent.search.duckduckgo._http_hard_deadline", return_value=0.03):
            with patch("sales_agent.search.duckduckgo.requests.get", side_effect=_slow_get):
                results, error = tool._search_urllib("acme", 1)
        self.assertEqual(results, [])
        self.assertIn("provider=duckduckgo_html", error)
        self.assertIn("category=timeout", error)

    def test_clearbit_and_wikipedia_wall_clock_deadline(self):
        tool = self._tool()
        original = ddg_module._bounded_provider_get
        providers = []

        def record_provider(url, timeout, provider, **kwargs):
            providers.append(provider)
            return original(url, timeout, provider, **kwargs)

        with patch("sales_agent.search.duckduckgo._http_hard_deadline", return_value=0.03):
            with patch("sales_agent.search.duckduckgo._bounded_provider_get", side_effect=record_provider):
                with patch("sales_agent.search.duckduckgo.requests.get", side_effect=_slow_get):
                    results, error = tool._search_company_reference_lookup("Acme official website", 1)
        self.assertEqual(results, [])
        self.assertIn("clearbit_autocomplete", providers)
        self.assertIn("wikipedia_search", providers)
        self.assertIn("category=timeout", error)

    def test_timeout_falls_through_to_next_provider(self):
        tool = self._tool()
        with patch.object(
            tool,
            "_search_urllib",
            return_value=([], "provider=duckduckgo_html category=timeout elapsed=0.03s: stalled"),
        ):
            with patch.object(
                tool,
                "_search_rss_fallback",
                return_value=(
                    [{"title": "Acme", "url": "https://acme.example", "snippet": "Acme"}],
                    "bing_news_rss",
                    None,
                ),
            ):
                with patch.object(tool, "_search_bing_html", return_value=([], "timeout")):
                    with patch.object(tool, "_search_ddgs_isolated", return_value=([], "timeout")):
                        result = tool.search_with_status("acme")
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["backend"], "bing_news_rss")

    def test_bing_response_is_closed(self):
        tool = self._tool()
        response = _Response(200, "<html>no results</html>")
        with patch("sales_agent.search.duckduckgo.requests.get", return_value=response):
            tool._search_bing_html("acme", 1)
        self.assertTrue(response.closed)


class TestBoundedPageFetch(unittest.TestCase):
    def test_total_deadline_across_redirects(self):
        fetcher = SafeWebFetcher(
            total_timeout=0.08,
            max_redirects=10,
            cache_ttl_seconds=0,
            connect_timeout=0.05,
            read_timeout=0.05,
        )

        def redirect_get(*_args, **_kwargs):
            time.sleep(0.03)
            return _Response(302, headers={"Location": "/next"})

        with patch("sales_agent.search.web_fetcher.requests.get", side_effect=redirect_get):
            result = fetcher.fetch_page("https://example.org/start")
        self.assertEqual(result["fetch_status"], "FAILED")
        self.assertIn("timeout", result["error"])
        self.assertIn("timeout_reason", result)
        self.assertGreaterEqual(result["fetch_duration_seconds"], 0.0)


class _FakeDiscoveryEngine:
    last_match_diagnostics = {"evidence_items_count": 5}

    def __init__(self):
        self.calls = 0

    def _generate_dynamic_candidates_for_product(self, **_kwargs):
        return [
            {
                "name": f"Company {i}",
                "company_name": f"Company {i}",
                "domain": f"company{i}.example",
                "source_urls": [f"https://company{i}.example"],
                "source_provider": "test_provider",
                "source_type": "company_site",
            }
            for i in range(1, 6)
        ]

    def discover(self, *_args, **_kwargs):
        self.calls += 1
        raise KeyboardInterrupt("test interruption")


class TestDiscoveryWorkItems(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = Database(self.tmp.name)
        self.orch = OutreachOrchestrator(db=self.db, ollama=OllamaClient(base_url="http://127.0.0.1:59999"))
        self.orch.discovery_engine = _FakeDiscoveryEngine()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def test_five_work_items_persisted_before_research_and_interruption_state(self):
        result = self.orch._run_autonomous_discovery_impl(limit=5)
        self.assertEqual(result["status"], "INTERRUPTED")
        run_id = result["run_id"]

        work_items = self.db.get_discovery_work_items(run_id)
        self.assertEqual(len(work_items), 5)
        self.assertEqual(work_items[0]["stage_status"], "INTERRUPTED")
        self.assertTrue(work_items[0]["failure_reason"])
        self.assertEqual([w["stage_status"] for w in work_items[1:]], ["DISCOVERED"] * 4)

        # An interrupted/incomplete work item is not a qualification decision.
        self.assertEqual(self.db.get_discovery_candidates(run_id=run_id, limit=100), [])
        self.assertIsNone(self.db.get_discovery_candidate_by_identity("Company 1"))
        self.assertNotEqual(work_items[0].get("qualification_status"), "QUALIFIED")

    def test_work_item_lifecycle_and_idempotent_creation(self):
        run_id = "run_test_work"
        items = [
            {"name": f"Company {i}", "domain": f"company{i}.example", "source_urls": [f"https://company{i}.example"]}
            for i in range(1, 6)
        ]
        first = self.db.create_discovery_work_items(run_id, items)
        second = self.db.create_discovery_work_items(run_id, items)
        self.assertEqual(len(first), 5)
        self.assertEqual(len(second), 5)

        updated = self.db.update_discovery_work_item(
            first[0]["id"], "RESEARCHING"
        )
        self.assertEqual(updated["stage_status"], "RESEARCHING")
        self.assertTrue(updated["started_at"])

        self.db.mark_discovery_work_items_interrupted(run_id, reason="test")
        items = self.db.get_discovery_work_items(run_id)
        self.assertEqual(items[0]["stage_status"], "INTERRUPTED")
        self.assertEqual([w["stage_status"] for w in items[1:]], ["DISCOVERED"] * 4)

    def test_historical_candidates_remain_readable(self):
        run_id = "run_historical"
        self.db.create_discovery_run(run_id, "Product", {}, [])
        cand_id = self.db.add_discovery_candidate({
            "run_id": run_id,
            "company_name": "Historical Co",
            "qualification_status": "REJECTED",
            "decision_reason": "historical",
        })
        self.db.create_discovery_work_items(run_id, [{"name": "Historical Co"}])
        # Reopening the database runs the non-destructive schema initialization again.
        reopened = Database(self.tmp.name)
        cand = reopened.get_discovery_candidate(cand_id)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["company_name"], "Historical Co")
        self.assertEqual(cand["qualification_status"], "REJECTED")

    def test_review_exposes_work_item_stages(self):
        run_id = "run_review"
        self.db.create_discovery_run(run_id, "Product", {}, [])
        self.db.create_discovery_work_items(run_id, [{"name": "Alpha"}, {"name": "Beta"}])
        review = self.orch.get_discovery_review(run_id)
        self.assertEqual(len(review["work_items"]), 2)
        self.assertEqual(review["work_item_summary"]["DISCOVERED"], 2)


if __name__ == "__main__":
    unittest.main()
