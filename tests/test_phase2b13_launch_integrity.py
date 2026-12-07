import os
import sqlite3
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


class TestPhase2B13LaunchIntegrity(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.orch = OutreachOrchestrator(db=self.db, ollama=_OfflineMockLLM())

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _count_touches(self):
        with self.db.get_connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM touches").fetchone()[0]

    def _insert_candidate(self, status, run_status="COMPLETED", company="Acme Corp", prospect="Jane Doe"):
        run_id = f"run_{status}_{run_status}_{id(self)}"
        self.db.create_discovery_run(run_id, "StockPilot AI", {"product_name": "StockPilot AI"}, ["q"])
        if run_status == "COMPLETED":
            self.db.complete_discovery_run(run_id, "COMPLETED", {"unique_companies_discovered": 1})
        else:
            with self.db.get_connection() as conn:
                conn.execute("UPDATE discovery_runs SET status = ? WHERE run_id = ?", (run_status, run_id))
                conn.commit()
        cid = self.db.add_discovery_candidate({
            "run_id": run_id,
            "company_name": company,
            "prospect_name": prospect,
            "qualification_status": status,
            "decision_reason": f"status={status}",
            "fit_score": 80,
        })
        return cid, run_id

    def _verified_context(self):
        return {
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

    def test_old_qualified_id_then_newer_rejected_blocks(self):
        old_cid, _ = self._insert_candidate("QUALIFIED")
        new_cid, _ = self._insert_candidate("REJECTED")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=old_cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_old_qualified_id_then_newer_manual_review_blocks(self):
        old_cid, _ = self._insert_candidate("QUALIFIED")
        new_cid, _ = self._insert_candidate("MANUAL_REVIEW")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=old_cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_latest_qualified_candidate_can_launch(self):
        cid, _ = self._insert_candidate("QUALIFIED")
        before_leads = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            context_dossier=self._verified_context(),
            candidate_id=cid,
        )
        self.assertFalse(result.get("blocked", False))
        self.assertIsNotNone(result.get("lead_id"))
        self.assertGreater(len(self.db.list_leads()), before_leads)

    def test_promotion_manual_review_succeeds(self):
        cid, _ = self._insert_candidate("MANUAL_REVIEW")
        before_leads = len(self.db.list_leads())
        prom = self.orch.promote_manual_review_candidate(cid)
        self.assertIsNotNone(prom.get("lead_id"))
        self.assertGreater(len(self.db.list_leads()), before_leads)
        cand = self.db.get_discovery_candidate(cid)
        self.assertEqual(str(cand.get("qualification_status")).upper(), "QUALIFIED")

    def test_promotion_rejected_fails(self):
        cid, _ = self._insert_candidate("REJECTED")
        with self.assertRaises(ValueError):
            self.orch.promote_manual_review_candidate(cid)

    def test_promotion_qualified_fails(self):
        cid, _ = self._insert_candidate("QUALIFIED")
        with self.assertRaises(ValueError):
            self.orch.promote_manual_review_candidate(cid)

    def test_promotion_missing_status_fails(self):
        cid, _ = self._insert_candidate("")
        with self.assertRaises(ValueError):
            self.orch.promote_manual_review_candidate(cid)

    def test_promotion_unknown_status_fails(self):
        cid, _ = self._insert_candidate("NOT_A_STATUS")
        with self.assertRaises(ValueError):
            self.orch.promote_manual_review_candidate(cid)

    def test_invalid_candidate_id_known_identity_cannot_bypass(self):
        cid, _ = self._insert_candidate("REJECTED")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=999999,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_zero_candidate_id_known_identity_cannot_bypass(self):
        cid, _ = self._insert_candidate("REJECTED")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=0,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_genuinely_new_manual_prospect_follows_manual_path(self):
        before_leads = len(self.db.list_leads())
        result = self.orch.select_and_launch_prospect(
            company="New Prospect Co",
            prospect_name="New Person",
            designation="CEO",
        )
        self.assertFalse(result.get("blocked", False))
        self.assertIsNotNone(result.get("lead_id"))
        self.assertGreater(len(self.db.list_leads()), before_leads)

    def test_failed_run_candidate_cannot_launch(self):
        cid, _ = self._insert_candidate("QUALIFIED", run_status="FAILED")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_interrupted_run_candidate_cannot_launch(self):
        cid, _ = self._insert_candidate("QUALIFIED", run_status="INTERRUPTED")
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="Acme Corp",
            prospect_name="Jane Doe",
            designation="VP Supply Chain",
            candidate_id=cid,
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)

    def test_no_results_and_search_failed_runs_cannot_launch(self):
        for run_status in ("NO_RESULTS", "SEARCH_FAILED"):
            cid, _ = self._insert_candidate("QUALIFIED", run_status=run_status)
            before_leads = len(self.db.list_leads())
            before_touches = self._count_touches()
            result = self.orch.select_and_launch_prospect(
                company="Acme Corp",
                prospect_name="Jane Doe",
                designation="VP Supply Chain",
                candidate_id=cid,
            )
            self.assertTrue(result.get("blocked"), run_status)
            self.assertIsNone(result.get("lead_id"))
            self.assertEqual(len(self.db.list_leads()), before_leads)
            self.assertEqual(self._count_touches(), before_touches)

    def test_identity_normalization_casing_whitespace(self):
        cid, _ = self._insert_candidate("REJECTED", company="  ACME corp  ", prospect="  JANE   DOE ")
        # request with different casing/whitespace should resolve same candidate
        before_leads = len(self.db.list_leads())
        before_touches = self._count_touches()
        result = self.orch.select_and_launch_prospect(
            company="acme CORP",
            prospect_name="jane doe",
            designation="VP Supply Chain",
        )
        self.assertTrue(result.get("blocked"))
        self.assertIsNone(result.get("lead_id"))
        self.assertEqual(len(self.db.list_leads()), before_leads)
        self.assertEqual(self._count_touches(), before_touches)


if __name__ == "__main__":
    unittest.main()
