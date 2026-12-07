import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, MagicMock

import requests

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.search.structured_company_discovery import (
    StructuredCompanyDiscoveryProvider,
    _MAX_RETRIES,
)


class _OfflineLLM(OllamaClient):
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


class _CloseTrackingResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.closed = False

    def json(self):
        return self._payload

    def close(self):
        self.closed = True


class TestBoundedProviderRequests(unittest.TestCase):
    def test_connect_timeout_returns_none_and_records_error(self):
        session = MagicMock()
        session.get.side_effect = requests.ConnectTimeout("connect timed out")
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        stats = {"errors": []}
        result = provider._get_json("http://example.test/", {}, stats=stats)
        self.assertIsNone(result)
        self.assertEqual(session.get.call_count, _MAX_RETRIES + 1)
        self.assertTrue(any("ConnectTimeout" in str(err) for err in stats["errors"]))

    def test_read_timeout_returns_none_and_records_error(self):
        session = MagicMock()
        session.get.side_effect = requests.ReadTimeout("read timed out")
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        stats = {"errors": []}
        result = provider._get_json("http://example.test/", {}, stats=stats)
        self.assertIsNone(result)
        self.assertEqual(session.get.call_count, _MAX_RETRIES + 1)
        self.assertTrue(any("ReadTimeout" in str(err) for err in stats["errors"]))

    def test_stalled_request_does_not_hang(self):
        def stalled(*args, **kwargs):
            time.sleep(5.0)
            return _CloseTrackingResponse({}, 200)

        session = MagicMock()
        session.get.side_effect = stalled
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        stats = {"errors": []}
        started = time.monotonic()
        result = provider._get_json("http://example.test/", {}, stats=stats)
        elapsed = time.monotonic() - started
        self.assertIsNone(result)
        self.assertLess(elapsed, 2.0)
        self.assertTrue(any("TimeoutError" in str(err) or "wall-clock" in str(err) for err in stats["errors"]))

    def test_retry_limit_is_bounded(self):
        session = MagicMock()
        session.get.side_effect = requests.ReadTimeout("read timed out")
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        provider._get_json("http://example.test/", {}, attempts=1)
        self.assertEqual(session.get.call_count, 2)

    def test_response_is_closed(self):
        response = _CloseTrackingResponse({"ok": True}, 200)
        session = MagicMock()
        session.get.return_value = response
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        result = provider._get_json("http://example.test/", {})
        self.assertEqual(result, {"ok": True})
        self.assertTrue(response.closed)

    def test_provider_timeout_does_not_hang_discovery_run(self):
        session = MagicMock()
        session.get.side_effect = requests.ReadTimeout("read timed out")
        provider = StructuredCompanyDiscoveryProvider(
            session=session,
            request_interval_seconds=0,
            connect_timeout=0.1,
            read_timeout=0.1,
        )
        profile = {
            "product_name": "Test Product",
            "target_industries": ["Retail"],
            "target_geography": ["India"],
            "excluded_entities": [],
        }
        started = time.monotonic()
        result = provider.discover(profile)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 15.0)
        self.assertIsInstance(result, dict)
        self.assertIn("diagnostics", result)


class TestRunLifecycleRepair(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.orch = OutreachOrchestrator(db=self.db, ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_keyboard_interrupt_reaches_terminal_interrupted_state(self):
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

    def test_subsequent_run_starts_after_interruption(self):
        calls = {"n": 0}

        def fake_discover(company, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt("stop")
            return _not_found_disc(company)

        with patch.object(self.orch.discovery_engine, "discover", side_effect=fake_discover):
            self.orch.run_autonomous_discovery(custom_companies=["Co1", "Co2"])
        with patch.object(self.orch.discovery_engine, "discover", side_effect=lambda c, *a, **k: _not_found_disc(c)):
            res = self.orch.run_autonomous_discovery(custom_companies=["Co3"])
        self.assertIn(res["status"], ("COMPLETED", "NO_RESULTS", "SEARCH_FAILED"))
        self.assertFalse(self.orch._discovery_run_lock.locked())

    def test_graceful_sigterm_marks_run_interrupted(self):
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script_path = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
                script_path = f.name
                f.write(
                    "import os, sys, time\n"
                    "sys.path.insert(0, {!r})\n".format(root)
                    + "from unittest.mock import patch\n"
                    + "from sales_agent.db import Database\n"
                    + "from sales_agent.llm.ollama_client import OllamaClient\n"
                    + "from sales_agent.agents.orchestrator import OutreachOrchestrator\n"
                    + "class OfflineLLM(OllamaClient):\n"
                    + "    def __init__(self):\n"
                    + "        super().__init__(base_url='http://127.0.0.1:59999', model='mock-llm')\n"
                    + "    def check_health(self): return False\n"
                    + "    def is_connected(self): return False\n"
                    + "    def generate(self, *a, **k): return ''\n"
                    + "    def generate_json(self, *a, **k): return {}\n"
                    + "db = Database({!r})\n".format(db_path)
                    + "orch = OutreachOrchestrator(db=db, ollama=OfflineLLM())\n"
                    + "def fake_discover(company, *a, **k):\n"
                    + "    time.sleep(100)\n"
                    + "    return {'status':'NOT_FOUND','company_name':company}\n"
                    + "with patch.object(orch.discovery_engine, 'discover', side_effect=fake_discover):\n"
                    + "    orch.run_autonomous_discovery(custom_companies=['Co1','Co2'])\n"
                )
            proc = subprocess.Popen(
                [sys.executable, script_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(2.0)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5.0)
                self.fail("subprocess did not terminate after SIGTERM")
            conn = sqlite3.connect(db_path)
            try:
                row = conn.execute(
                    "SELECT status FROM discovery_runs ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
            finally:
                conn.close()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "INTERRUPTED")
        finally:
            if script_path and os.path.exists(script_path):
                os.unlink(script_path)
            if os.path.exists(db_path):
                os.unlink(db_path)


if __name__ == "__main__":
    unittest.main()
