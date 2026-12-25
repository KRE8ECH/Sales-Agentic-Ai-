import io
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from sales_agent.agents.drafting_agent import DraftingAgent
from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.duckduckgo import DuckDuckGoSearchTool


class TestHackathonPolishRegressions(unittest.TestCase):
    def test_drafting_agent_enforces_product_name_and_tailors_touches(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(os.path.join(tmp, "draft_test.db"))
            db.save_product_settings({
                "product_name": "MetricGuard AI",
                "what_it_does": "monitors retail stockouts and automates replenishment alerts",
                "sender_name": "Neha Kapoor",
                "company_name": "Veriflow Labs",
                "calendly_link": "https://cal.com/neha/15min",
                "problems_solved": "frequent stockouts and excess inventory",
            })
            lead_id = db.create_lead(
                name="Rohan Verma",
                company="Kaveri Mart",
                role="Head of Supply Chain",
                email="rohan@kaverimart.in",
                industry="Retail",
            )
            mock_llm = MagicMock()
            # LLM deliberately omits configured product_name ("MetricGuard AI")
            mock_llm.generate_json.return_value = {
                "subject": "Quick intro",
                "content": "Hi Rohan Verma,\n\nI wanted to introduce our platform for Kaveri Mart.\n\nBest regards,\nNeha Kapoor\nVeriflow Labs",
                "researched_evidence_used": "Neutral introduction",
                "call_to_action": "Open to a chat?",
            }

            agent = DraftingAgent(ollama=mock_llm, db=db)
            t1 = agent.draft_touch(lead_id, 1)
            t2 = agent.draft_touch(lead_id, 2)
            t3 = agent.draft_touch(lead_id, 3)
            t4 = agent.draft_touch(lead_id, 4)

            for touch in (t1, t2, t3, t4):
                self.assertIn("MetricGuard AI", touch["content"])
                self.assertIn("Neha Kapoor", touch["content"])
                self.assertIn("Veriflow Labs", touch["content"])
            self.assertIn("https://cal.com/neha/15min", t1["content"])
            self.assertEqual(t2["subject"], "")  # LinkedIn touch
            self.assertNotEqual(t1["content"], t3["content"])
            self.assertNotEqual(t3["content"], t4["content"])

    def test_analytics_summary_counts_all_leads_without_fake_fit_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(os.path.join(tmp, "analytics_test.db"))
            # Insert 15 leads (>12 old stream_rows cap!)
            ids = []
            for i in range(15):
                lid = db.create_lead(
                    name=f"Person {i}",
                    company=f"Company {i}",
                    role="VP Ops",
                    industry="Retail",
                )
                db.save_touch(lid, 1, "email", f"Subj {i}", f"Body {i}", "Verified")
                db.update_lead_status(lid, status="AWAITING_APPROVAL")
                ids.append(lid)

            # Mark 1 lead sent with reply and escalated, leaving 14 awaiting approval
            db.update_lead_status(ids[0], status="ESCALATED", current_touch=1)
            with db.get_connection() as conn:
                conn.execute("UPDATE touches SET status='SENT' WHERE lead_id=?", (ids[0],))
                conn.commit()
            db.record_reply(ids[0], "Interested in a demo", 1, "INTERESTED", 0.95, "POSITIVE", "Wants demo")

            summary = db.get_analytics_summary()
            self.assertEqual(summary["total_leads"], 15)
            self.assertEqual(summary["drafted_lead_count"], 15)
            self.assertEqual(summary["sent_lead_count"], 1)
            self.assertEqual(summary["replied_lead_count"], 1)
            self.assertEqual(summary["escalated_count"], 1)
            self.assertEqual(summary["status_counts"]["AWAITING_APPROVAL"], 14)
            self.assertEqual(summary["status_counts"]["ESCALATED"], 1)
            # Ensure no fake hardcoded 90% fit score appears when lead has no fit_score
            for row in summary["stream_rows"]:
                self.assertEqual(row["fit"], "—")

    def test_clearbit_blocks_generic_industry_and_geo_queries(self):
        tool = DuckDuckGoSearchTool()
        with patch("sales_agent.search.duckduckgo.requests.get") as mock_get:
            res, err = tool._search_company_reference_lookup(
                "India Retail company official website products retail stores inventory stock", 5
            )
            self.assertEqual(res, [])
            self.assertIsNone(err)
            mock_get.assert_not_called()

    def test_web_ui_security_headers_health_and_input_validation(self):
        from sales_agent import web_ui

        def make_handler(method, path, body=None, headers=None):
            h = object.__new__(web_ui.AgentWebHandler)
            h.path = path
            h.command = method
            raw = body if isinstance(body, bytes) else (json.dumps(body).encode("utf-8") if body is not None else b"")
            h.rfile = io.BytesIO(raw)
            h.wfile = io.BytesIO()
            h.headers = {"Content-Length": str(len(raw)), "Content-Type": "application/json"}
            if headers:
                h.headers.update(headers)
            captured = {"status": None, "headers": {}}
            h.send_response = lambda code, message=None: captured.__setitem__("status", code)
            h.send_header = lambda k, v: captured["headers"].__setitem__(k, v)
            h.end_headers = lambda: None
            h.send_error = lambda code, message=None: captured.__setitem__("status", code)
            return h, captured

        with tempfile.TemporaryDirectory() as tmp:
            tmp_db = Database(os.path.join(tmp, "web_sec_test.db"))
            tmp_orch = OutreachOrchestrator(db=tmp_db)
            with patch.object(web_ui, "db", tmp_db), patch.object(web_ui, "orchestrator", tmp_orch):
                # Health check
                h, cap = make_handler("GET", "/health")
                h.do_GET()
                self.assertEqual(cap["status"], 200)
                self.assertEqual(cap["headers"].get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(cap["headers"].get("X-Frame-Options"), "DENY")
                self.assertEqual(cap["headers"].get("Referrer-Policy"), "no-referrer")

                # Missing lead returns 404
                h, cap = make_handler("GET", "/api/lead?id=999999")
                h.do_GET()
                self.assertEqual(cap["status"], 404)

                # Invalid settings rejected with 400
                for bad_payload in (
                    {"calendly_link": "javascript:alert(1)"},
                    {"min_fit_score": "150"},
                    {"min_fit_score": "abc"},
                    {"llm_provider": "bogus_provider"},
                    {"product_features": "not-a-list"},
                ):
                    h, cap = make_handler("POST", "/api/settings", bad_payload)
                    h.do_POST()
                    self.assertEqual(cap["status"], 400, f"Expected 400 for {bad_payload}")

                # Malformed JSON and non-int IDs return 400
                h, cap = make_handler("POST", "/api/approve-touch", b"{bad json")
                h.do_POST()
                self.assertEqual(cap["status"], 400)

                h, cap = make_handler("POST", "/api/approve-touch", {"touch_id": "abc"})
                h.do_POST()
                self.assertEqual(cap["status"], 400)

                # Oversized body returns 413
                h, cap = make_handler("POST", "/api/chat", b"", headers={"Content-Length": str(3 * 1024 * 1024)})
                h.do_POST()
                self.assertEqual(cap["status"], 413)

                # Empty chat returns command help cleanly
                h, cap = make_handler("POST", "/api/chat", {"message": "   "})
                h.do_POST()
                self.assertEqual(cap["status"], 200)
                data = json.loads(h.wfile.getvalue().decode("utf-8"))
                self.assertIn("discover", data.get("reply", ""))

                # HTML page contains no fabricated matrix numbers
                h, cap = make_handler("GET", "/")
                h.do_GET()
                self.assertEqual(cap["status"], 200)
                html_text = h.wfile.getvalue().decode("utf-8")
                self.assertNotIn("98% fit", html_text)
                self.assertNotIn("96% fit", html_text)
                self.assertNotIn("sundar@google.com", html_text)
                self.assertIn("saveLeadEmail", html_text)
                self.assertIn("setPipelineStatusFilter", html_text)


if __name__ == "__main__":
    unittest.main()
