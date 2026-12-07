import os
import tempfile
import unittest
from unittest.mock import patch

from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.agents.orchestrator import OutreachOrchestrator


class _OfflineMockLLM(OllamaClient):
    def __init__(self):
        super().__init__(base_url="http://127.0.0.1:59999", model="mock-llm")

    def check_health(self):
        return False

    def is_connected(self):
        return False

    def generate(self, prompt, system_prompt="", temperature=0.4, max_tokens=1024):
        return ""

    def generate_json(self, prompt, system_prompt="", fallback_dict=None, max_tokens=1024):
        return fallback_dict or {}


def _not_found_disc(company):
    return {
        "status": "NOT_FOUND",
        "company_name": company,
        "domain": "",
        "website": "",
        "industry": "Unknown / Unverified",
        "source_urls": [],
        "source_provenance": {},
        "company_identity_verified": False,
        "feature_fit": {"excluded": False, "company_fit_score": 0},
    }


class TestLifecycleFailures(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.orch = OutreachOrchestrator(db=self.db, ollama=_OfflineMockLLM())

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _patch_discover(self, raise_on_call):
        calls = {"n": 0}

        def fake_discover(company, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == raise_on_call:
                raise RuntimeError("boom")
            return _not_found_disc(company)

        return patch.object(self.orch.discovery_engine, "discover", side_effect=fake_discover)

    def test_exception_after_partial_progress_is_failed_with_partial_data(self):
        with self._patch_discover(2):
            result = self.orch._run_autonomous_discovery_impl(custom_companies=["Co1", "Co2"])
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["error_code"], "DISCOVERY_RUN_FAILED")
        self.assertEqual(result["summary"].get("companies_researched"), 2)
        self.assertEqual(result["summary"].get("rejected_count"), 1)
        self.assertTrue(result["warnings"] is not None)
        run = self.db.get_discovery_run(result["run_id"])
        self.assertIsNotNone(run)
        self.assertEqual(run["status"], "FAILED")
        self.assertEqual(run["companies_researched"], 2)
        self.assertEqual(run["rejected_count"], 1)

    def test_keyboard_interrupt_after_partial_progress_is_interrupted(self):
        calls = {"n": 0}

        def fake_discover(company, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt("stop")
            return _not_found_disc(company)

        with patch.object(self.orch.discovery_engine, "discover", side_effect=fake_discover):
            result = self.orch._run_autonomous_discovery_impl(custom_companies=["Co1", "Co2"])
        self.assertEqual(result["status"], "INTERRUPTED")
        self.assertEqual(result["error_code"], "DISCOVERY_INTERRUPTED")
        self.assertEqual(result["summary"].get("companies_researched"), 2)
        run = self.db.get_discovery_run(result["run_id"])
        self.assertIsNotNone(run)
        self.assertEqual(run["status"], "INTERRUPTED")
        self.assertEqual(run["companies_researched"], 2)

    def test_lock_released_after_internal_failure_and_interruption(self):
        # failure path
        with self._patch_discover(2):
            res = self.orch.run_autonomous_discovery(custom_companies=["Co1", "Co2"])
        self.assertEqual(res["status"], "FAILED")
        self.assertFalse(self.orch._discovery_run_lock.locked())

        # interruption path
        calls = {"n": 0}

        def fake_discover(company, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt("stop")
            return _not_found_disc(company)

        with patch.object(self.orch.discovery_engine, "discover", side_effect=fake_discover):
            res2 = self.orch.run_autonomous_discovery(custom_companies=["Co1", "Co2"])
        self.assertEqual(res2["status"], "INTERRUPTED")
        self.assertFalse(self.orch._discovery_run_lock.locked())

    def test_subsequent_run_starts_after_failure_and_interruption(self):
        with self._patch_discover(2):
            self.orch.run_autonomous_discovery(custom_companies=["Co1", "Co2"])
        # subsequent run should be accepted
        with patch.object(self.orch.discovery_engine, "discover", side_effect=lambda c, *a, **k: _not_found_disc(c)):
            res = self.orch.run_autonomous_discovery(custom_companies=["Co3"])
        self.assertIn(res["status"], ("COMPLETED", "NO_RESULTS", "SEARCH_FAILED"))
        self.assertFalse(self.orch._discovery_run_lock.locked())


if __name__ == "__main__":
    unittest.main()
