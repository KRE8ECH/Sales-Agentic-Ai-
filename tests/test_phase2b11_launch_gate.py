import os
import tempfile
import unittest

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


class TestLaunchGate(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.orch = OutreachOrchestrator(db=self.db, ollama=_OfflineMockLLM())

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _insert_candidate(self, status, run_id="run_test", company="Acme Corp", prospect="Jane Doe", run_status="COMPLETED"):
        self.db.create_discovery_run(run_id, "StockPilot AI", {"product_name": "StockPilot AI"}, ["q"])
        if run_status != "COMPLETED":
            # leave run in requested status by updating
            with self.db.get_connection() as conn:
                conn.execute("UPDATE discovery_runs SET status = ? WHERE run_id = ?", (run_status, run_id))
                conn.commit()
        else:
            self.db.complete_discovery_run(run_id, "COMPLETED", {"unique_companies_discovered": 1})
        cid = self.db.add_discovery_candidate({
            "run_id": run_id,
            "company_name": company,
            "prospect_name": prospect,
            "qualification_status": status,
            "decision_reason": f"status={status}",
            "fit_score": 80,
        })
        return cid

    def test_rejected_candidate_cannot_launch(self):
        cid = self._insert_candidate("REJECTED")
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)

    def test_manual_review_candidate_cannot_launch(self):
        cid = self._insert_candidate("MANUAL_REVIEW")
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)

    def test_missing_status_candidate_cannot_launch(self):
        cid = self._insert_candidate("")
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)

    def test_unknown_status_candidate_cannot_launch(self):
        cid = self._insert_candidate("NOT_A_STATUS")
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)

    def test_stale_run_candidate_cannot_launch(self):
        cid = self._insert_candidate("QUALIFIED", run_status="RUNNING")
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)

    def test_qualified_candidate_retains_launch_behavior(self):
        cid = self._insert_candidate("QUALIFIED")
        context = {
            "company_name": "Acme Corp",
            "company_overview": "Acme Corp operates warehouses.",
            "domain": "acme.example",
            "website": "https://acme.example",
            "industry": "Retail",
            "verification_status": "VERIFIED",
            "buyer_verified": True,
            "company_verified": True,
            "source_urls": ["https://acme.example"],
            "prospects": [{"name": "Jane Doe", "designation": "VP Supply Chain", "verification_status": "VERIFIED"}],
            "person_verification": {"status": "VERIFIED", "decision_maker_verified": True},
        }
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            context_dossier=context,
            candidate_id=cid,
        )
        self.assertFalse(result.get("blocked", False))
        self.assertIsNotNone(result.get("lead_id"))
        self.assertGreater(len(self.db.list_leads()), before)

    def test_request_payload_status_is_ignored(self):
        cid = self._insert_candidate("REJECTED")
        context = {"qualification_status": "QUALIFIED", "buyer_verified": True}
        before = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            context_dossier=context,
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before)


if __name__ == "__main__":
    unittest.main()
