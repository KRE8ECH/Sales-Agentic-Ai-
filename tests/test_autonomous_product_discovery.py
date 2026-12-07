"""
Comprehensive mocked regression tests for Autonomous Product-Driven Lead Discovery.

All external web searches, webpage fetches, and LLM calls are mocked deterministically.
Does NOT send emails or depend on live internet availability.
"""

import ast
import io
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.commands import parse_user_command
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.search.product_intelligence import (
    extract_product_profile,
    generate_product_discovery_queries,
    score_company_fit,
)
from sales_agent.web_ui import AgentWebHandler


class _OfflineMockLLM(OllamaClient):
    """Offline mock LLM that never requires Ollama or external API keys."""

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


class _RoutingSearchMock:
    """Mock search engine routing results dynamically based on query text."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.queries_seen = []

    def search(self, query, max_results=5):
        return self.search_with_status(query, max_results=max_results).get("results", [])

    def search_with_status(self, query, max_results=5):
        self.queries_seen.append(query)
        results = self.handler_fn(query) or []
        return {
            "status": "SUCCESS" if results else "NO_RESULTS",
            "results": list(results[:max_results]),
            "error": None if results else "No results",
        }

    def search_lead_context(self, name, company, role=""):
        qs = [
            f"{company} official website overview products services",
            f'"{name}" "{company}" {role}'.strip(),
            f"{company} news expansion hiring",
        ]
        out = []
        seen = set()
        for q in qs:
            for item in self.search(q, max_results=4):
                u = item.get("url", "")
                if u and u not in seen:
                    seen.add(u)
                    out.append(item)
        return out


class _PageFetcherMock:
    """Mock SafeWebFetcher returning controlled webpage content."""

    def __init__(self, pages):
        self.pages = pages

    def __call__(self, url):
        res = self.fetch_page(url)
        return res.get("raw_html") or res.get("text") or ""

    def fetch_page(self, url):
        if url in self.pages:
            entry = self.pages[url]
            if isinstance(entry, dict):
                return {
                    "fetch_status": entry.get("fetch_status", "SUCCESS"),
                    "url": url,
                    "final_url": url,
                    "title": entry.get("title", ""),
                    "meta_description": entry.get("meta_description", ""),
                    "text": entry.get("text", ""),
                    "raw_html": entry.get("raw_html", ""),
                    "content_type": "text/html",
                    "retrieval_timestamp": "2026-12-03 18:00:00 UTC",
                    "error": None,
                }
            return {
                "fetch_status": "SUCCESS",
                "url": url,
                "final_url": url,
                "title": url,
                "meta_description": "",
                "text": str(entry),
                "raw_html": f"<html><body><p>{entry}</p></body></html>",
                "content_type": "text/html",
                "retrieval_timestamp": "2026-12-03 18:00:00 UTC",
                "error": None,
            }
        return {
            "fetch_status": "FAILED",
            "url": url,
            "final_url": url,
            "title": "",
            "meta_description": "",
            "text": "",
            "raw_html": "",
            "content_type": "",
            "retrieval_timestamp": "2026-12-03 18:00:00 UTC",
            "error": "Mock page not found",
        }


class TestProductSettingsDrivenQueriesAndBuyerTargeting(unittest.TestCase):
    """Verify product settings drive queries, industry selection, geography, and role searches."""

    def test_settings_changes_alter_queries_roles_and_geography(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Product A: Security Compliance SaaS targeting Germany & CISO
        settings_sec = {
            "product_name": "VaultCheck AI",
            "what_it_does": "Automates continuous SOC2 compliance auditing and vulnerability remediation",
            "problems_solved": "Manual compliance audits and cloud misconfiguration blind spots",
            "ideal_customer_profile": "Mid-market B2B cloud software companies",
            "target_industries": "Cybersecurity, Cloud SaaS",
            "target_geography": "Germany",
            "target_company_size": "Mid-Market (100-1000)",
            "target_buyer_roles": "CISO, Head of Security",
            "excluded_entities": "Defense Systems Corp",
            "relevant_keywords": "SOC2, compliance auditing, vulnerability management",
            "min_fit_score": "65",
        }
        # Product B: Fleet Logistics SaaS targeting Healthcare Cold-Chain in Texas & VP Supply Chain
        settings_fleet = {
            "product_name": "ThermoRoute",
            "what_it_does": "Real-time cold-chain temperature telemetry for medical fleet deliveries",
            "problems_solved": "Vaccine spoilage and regulatory delivery temperature excursions",
            "ideal_customer_profile": "Regional pharmaceutical and clinic distribution fleets",
            "target_industries": "Cold-Chain Logistics, Healthcare Distribution",
            "target_geography": "Texas",
            "target_company_size": "Regional Multi-Depot",
            "target_buyer_roles": "VP Supply Chain, Fleet Operations Director",
            "relevant_keywords": "cold chain, fleet telemetry, vaccine distribution",
            "min_fit_score": "65",
        }

        prof_sec = extract_product_profile(settings_sec)
        prof_fleet = extract_product_profile(settings_fleet)
        q_sec = generate_product_discovery_queries(prof_sec, max_queries=5)
        q_fleet = generate_product_discovery_queries(prof_fleet, max_queries=5)

        self.assertNotEqual(q_sec, q_fleet)
        self.assertIn("germany", " ".join(q_sec).lower())
        self.assertIn("ciso", " ".join(q_sec).lower())
        self.assertIn("texas", " ".join(q_fleet).lower())
        self.assertIn("vp supply chain", " ".join(q_fleet).lower())

        # End-to-end discovery comparison between Product A vs Product B
        pages = {
            "https://nordcloudsec.example/news": {
                "title": "NordCloud SaaS Group Expands Compliance Operations in Berlin, Germany",
                "text": (
                    f"Published: {today}. NordCloud SaaS Group in Berlin, Germany is scaling mid-market cloud operations "
                    "and automating SOC2 compliance auditing and vulnerability management across 300 employees."
                ),
            },
            "https://nordcloudsec.example/team": {
                "title": "NordCloud SaaS Group Security Leadership",
                "text": (
                    f"Published: {today}. "
                    "Lukas Weber serves as Founder & CEO of NordCloud SaaS Group. "
                    "Hannah Becker serves as Chief Information Security Officer (CISO) at NordCloud SaaS Group."
                ),
            },
            "https://lonestarcold.example/news": {
                "title": "LoneStar BioFleet Group Expands Texas Medical Cold-Chain Operations",
                "text": (
                    f"Published: {today}. LoneStar BioFleet Group headquartered in Dallas, Texas operates regional "
                    "healthcare distribution depots investing in cold chain fleet telemetry to prevent vaccine spoilage."
                ),
            },
            "https://lonestarcold.example/leadership": {
                "title": "LoneStar BioFleet Group Leadership",
                "text": (
                    f"Published: {today}. "
                    "LoneStar BioFleet Group operates medical cold-chain healthcare distribution depots "
                    "across Texas. "
                    "Carlos Mendez is VP Supply Chain at LoneStar BioFleet Group (carlos.mendez@lonestarcold.example). "
                    "Diane Brooks is Founder & CEO of LoneStar BioFleet Group."
                ),
            },
        }

        def search_router(q):
            ql = q.lower()
            if "nordcloud" in ql and ("ciso" in ql or "security" in ql or "leadership" in ql or "team" in ql):
                return [{
                    "title": "NordCloud SaaS Group Security Leadership | CISO Hannah Becker",
                    "url": "https://nordcloudsec.example/team",
                    "snippet": "Hannah Becker is Chief Information Security Officer (CISO) at NordCloud SaaS Group in Berlin, Germany.",
                }]
            if "nordcloud" in ql:
                return [{
                    "title": "NordCloud SaaS Group Expands SOC2 Compliance in Germany",
                    "url": "https://nordcloudsec.example/news",
                    "snippet": "NordCloud SaaS Group in Germany adopts vulnerability management and SOC2 compliance auditing.",
                }]
            if "lonestar" in ql and ("supply chain" in ql or "fleet" in ql or "leadership" in ql or "team" in ql):
                return [{
                    "title": "LoneStar BioFleet Group Leadership | VP Supply Chain Carlos Mendez",
                    "url": "https://lonestarcold.example/leadership",
                    "snippet": "Carlos Mendez serves as VP Supply Chain at LoneStar BioFleet Group in Texas.",
                }]
            if "lonestar" in ql:
                return [{
                    "title": "LoneStar BioFleet Group Expands Texas Medical Fleet",
                    "url": "https://lonestarcold.example/news",
                    "snippet": "LoneStar BioFleet Group in Texas scales cold chain healthcare distribution.",
                }]
            if "germany" in ql or "soc2" in ql or "ciso" in ql:
                return [
                    {
                        "title": "NordCloud SaaS Group Expands SOC2 Compliance in Germany",
                        "url": "https://nordcloudsec.example/news",
                        "snippet": "NordCloud SaaS Group and Defense Systems Corp expand cloud compliance auditing in Germany.",
                    },
                    {
                        "title": "Defense Systems Corp Annual Report",
                        "url": "https://defensesys.example/about",
                        "snippet": "Defense Systems Corp operates defense cybersecurity infrastructure in Germany.",
                    },
                ]
            if "texas" in ql or "cold" in ql or "supply chain" in ql:
                return [{
                    "title": "LoneStar BioFleet Group Expands Texas Cold-Chain Fleet",
                    "url": "https://lonestarcold.example/news",
                    "snippet": "LoneStar BioFleet Group in Texas invests in medical fleet telemetry and cold chain compliance.",
                }]
            return []

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())
            search_mock = _RoutingSearchMock(search_router)
            fetcher_mock = _PageFetcherMock(pages)
            orch.discovery_engine.search_tool = search_mock
            orch.discovery_engine.web_fetcher = fetcher_mock
            orch.discovery_engine._custom_page_fetcher = None

            # Run 1: Product A (Security / Germany / CISO, excluding Defense Systems Corp)
            db.save_product_settings(settings_sec)
            res_a = orch.run_autonomous_discovery(limit=4)

            self.assertEqual(res_a["status"], "COMPLETED")
            # Role search triggered specifically for CISO
            self.assertTrue(any("ciso" in q.lower() for q in search_mock.queries_seen))
            # Excluded company Defense Systems Corp rejected
            self.assertTrue(any("Defense Systems Corp" in r.get("company_name", "") for r in res_a["rejected"]))
            # Qualified prospect must be CISO Hannah Becker, NOT Founder Lukas Weber!
            q_names_a = [c["prospect_name"] for c in res_a["qualified"]]
            self.assertIn("Hannah Becker", q_names_a)
            hannah = next(c for c in res_a["qualified"] if c["prospect_name"] == "Hannah Becker")
            self.assertEqual(hannah["company_name"], "NordCloud SaaS Group")
            self.assertIn("Security Officer", hannah["prospect_role"])
            # Blank/unavailable email MUST remain NOT_PROVIDED
            self.assertEqual(hannah["email"], "NOT_PROVIDED")
            self.assertEqual(hannah["email_status"], "NOT_PROVIDED")
            lead_hannah = db.get_lead(hannah["lead_id"])
            self.assertEqual(lead_hannah["email_status"], "NOT_PROVIDED")
            self.assertEqual(lead_hannah["discovery_run_id"], res_a["run_id"])
            # Outreach touch held in AWAITING_APPROVAL and never auto-sent
            touch_hannah = db.get_touch(hannah["touch_id"])
            self.assertEqual(touch_hannah["status"], "AWAITING_APPROVAL")
            self.assertIsNone(touch_hannah["sent_at"])

            # Run 2: Change Product Settings -> Product B (Fleet / Texas / VP Supply Chain)
            search_mock.queries_seen.clear()
            db.save_product_settings(settings_fleet)
            res_b = orch.run_autonomous_discovery(limit=4)

            self.assertTrue(any("texas" in q.lower() for q in search_mock.queries_seen))
            q_names_b = [c["prospect_name"] for c in res_b["qualified"]]
            self.assertIn("Carlos Mendez", q_names_b)
            self.assertNotIn("Hannah Becker", q_names_b)
            carlos = next(c for c in res_b["qualified"] if c["prospect_name"] == "Carlos Mendez")
            # Published business email from official page captured cleanly
            self.assertEqual(carlos["email"], "carlos.mendez@lonestarcold.example")
            self.assertEqual(carlos["email_status"], "VALID")
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


class TestVerificationQualificationDuplicatesAndLegacyCompat(unittest.TestCase):
    """Test strict rejection/manual-review gating, duplicate safety, DB migration, and existing commands."""

    def test_unverified_mismatched_and_unsupported_not_qualified_and_duplicates_skipped(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Pre-seed an existing DB with old schema (no new columns) + sent email history to verify safe migration & preservation
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            conn = sqlite3.connect(tmp.name)
            conn.executescript("""
                CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL, email TEXT, company TEXT NOT NULL,
                    role TEXT, linkedin_url TEXT, industry TEXT,
                    status TEXT DEFAULT 'NEW', current_touch INTEGER DEFAULT 0,
                    next_touch_date TEXT, research_dossier TEXT,
                    created_at TEXT, updated_at TEXT
                );
                CREATE TABLE touches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER NOT NULL, touch_number INTEGER NOT NULL,
                    channel TEXT NOT NULL, subject TEXT, content TEXT NOT NULL,
                    researched_evidence_used TEXT, status TEXT DEFAULT 'AWAITING_APPROVAL',
                    sent_at TEXT, created_at TEXT
                );
                CREATE TABLE replies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER NOT NULL, in_response_to_touch INTEGER,
                    reply_text TEXT NOT NULL, classification TEXT, confidence REAL,
                    sentiment TEXT, extracted_intent TEXT, received_at TEXT
                );
                CREATE TABLE decision_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lead_id INTEGER NOT NULL, stage TEXT NOT NULL,
                    decision TEXT NOT NULL, reasoning TEXT NOT NULL,
                    metadata_json TEXT, timestamp TEXT
                );
                INSERT INTO leads (name, email, company, role, status, current_touch, created_at, updated_at)
                VALUES ('Priya Patel', '', 'MedGrid Health', 'VP Clinical Operations', 'IN_SEQUENCE', 1, '2026-01-01', '2026-01-02');
                INSERT INTO touches (lead_id, touch_number, channel, subject, content, researched_evidence_used, status, sent_at, created_at)
                VALUES (1, 1, 'email', 'Saved Sent Touch', 'Original sent body', 'Verified', 'SENT', '2026-01-02', '2026-01-01');
            """)
            conn.commit()
            conn.close()

            db = Database(tmp.name)
            db.save_product_settings({
                "product_name": "ClinicFlow AI",
                "what_it_does": "Automates clinic patient intake and prior authorization workflows",
                "problems_solved": "Manual patient intake backlog",
                "target_industries": "Healthcare",
                "target_buyer_roles": "VP Clinical Operations, Director of Clinical Systems",
                "min_fit_score": "65",
            })

            pages = {
                "https://medgrid.example/about": {
                    "title": "MedGrid Health Expands Clinical Workflows",
                    "text": f"Published: {today}. MedGrid Health modernizes clinic patient intake and prior authorization across 40 healthcare clinics.",
                },
                "https://medgrid.example/team": {
                    "title": "MedGrid Health Leadership",
                    "text": f"Published: {today}. Priya Patel is VP Clinical Operations at MedGrid Health.",
                },
                "https://unverifiedorg.example/note": {
                    "title": "Apex Clinic Network News",
                    "text": f"Published: {today}. Apex Clinic Network operates healthcare clinics with patient intake systems. Contact: John Unknown.",
                },
                "https://wrongfit.example/bakery": {
                    "title": "Artisan Bread Co.",
                    "text": f"Published: {today}. Artisan Bread Co. bakes sourdough loaves in a local retail bakery shop.",
                },
            }

            def router(q):
                ql = q.lower()
                if "medgrid" in ql and ("clinical" in ql or "leadership" in ql):
                    return [{"title": "MedGrid Health Leadership", "url": "https://medgrid.example/team", "snippet": "Priya Patel serves as VP Clinical Operations at MedGrid Health."}]
                if "medgrid" in ql:
                    return [{"title": "MedGrid Health Expands Clinical Workflows", "url": "https://medgrid.example/about", "snippet": "MedGrid Health modernizes clinic patient intake and healthcare workflows."}]
                if "apex clinic" in ql and ("clinical" in ql or "leadership" in ql):
                    # John Unknown has unverified title
                    return [{"title": "Apex Clinic Network Update", "url": "https://apexclinicnetwork.example/note", "snippet": "John Unknown mentioned alongside Apex Clinic Network."}]
                if "apex clinic" in ql:
                    return [{"title": "Apex Clinic Network Healthcare", "url": "https://apexclinicnetwork.example/note", "snippet": "Apex Clinic Network automates patient intake workflows."}]
                if "artisan bread" in ql:
                    return [{"title": "Artisan Bread Co.", "url": "https://artisanbread.example/bakery", "snippet": "Artisan Bread Co. retail bakery."}]
                return [
                    {"title": "MedGrid Health Healthcare Expansion", "url": "https://medgrid.example/about", "snippet": "MedGrid Health expands clinic patient intake."},
                    {"title": "Apex Clinic Network Patient Intake", "url": "https://apexclinicnetwork.example/note", "snippet": "Apex Clinic Network healthcare clinics."},
                    {"title": "Artisan Bread Co.", "url": "https://artisanbread.example/bakery", "snippet": "Artisan Bread Co. local bakery."},
                ]

            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())
            orch.discovery_engine.search_tool = _RoutingSearchMock(router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            res1 = orch.run_autonomous_discovery(limit=5)

            # 1. Priya Patel @ MedGrid Health already existed with blank email -> detected as duplicate WITHOUT overwriting SENT history!
            self.assertEqual(len(res1["duplicates"]), 1)
            self.assertEqual(res1["duplicates"][0]["prospect_name"], "Priya Patel")
            existing_lead = db.get_lead(1)
            self.assertEqual(existing_lead["status"], "IN_SEQUENCE")
            sent_touches = db.get_touches_for_lead(1)
            self.assertEqual(len(sent_touches), 1)
            self.assertEqual(sent_touches[0]["status"], "SENT")
            self.assertEqual(sent_touches[0]["subject"], "Saved Sent Touch")

            # 2. Unverified identity/role MUST NOT be automatically qualified
            for q in res1["qualified"]:
                self.assertNotEqual(q["company_name"], "Apex Clinic Network")
            # 3. Wrong-industry low-fit / unverified companies rejected or held in review
            self.assertGreater(len(res1["rejected"]) + len(res1["manual_review"]), 0)

            # 4. Run again -> repeated discovery must still create 0 duplicate leads
            leads_before = len(db.list_leads())
            orch.run_autonomous_discovery(limit=5)
            leads_after = len(db.list_leads())
            self.assertEqual(leads_before, leads_after)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_unsupported_buyer_fit_score_rejected(self):
        profile = extract_product_profile({
            "product_name": "CyberWatch",
            "what_it_does": "Enterprise endpoint security monitoring",
            "target_industries": "Technology, Financial Services",
            "target_buyer_roles": "CISO",
            "min_fit_score": "65",
        })
        unsupported = {
            "status": "NOT_FOUND",
            "company_name": "Phantom Co",
            "company_overview": "NOT FOUND",
            "recent_announcements": [],
            "sources_retrieved": [],
            "source_provenance": {"fetched_webpages": 0, "live_search_snippets": 0},
        }
        fit = score_company_fit(unsupported, profile["main_features"], product_profile=profile)
        self.assertLessEqual(fit["fit_score"], 15)
        self.assertEqual(fit["confidence_label"], "INSUFFICIENT_EVIDENCE")

    def test_command_parser_discover_flags_and_web_api_flow(self):
        c1 = parse_user_command("discover")
        self.assertEqual(c1["type"], "autonomous_discovery")
        self.assertFalse(c1["review"])
        # No default candidate cap: an omitted --limit means "every discovered company".
        self.assertIsNone(c1["limit"])

        c2 = parse_user_command("discover --limit 3")
        self.assertEqual(c2["type"], "autonomous_discovery")
        self.assertEqual(c2["limit"], 3)

        c3 = parse_user_command("discover --review")
        self.assertEqual(c3["type"], "autonomous_discovery")
        self.assertTrue(c3["review"])

        # Existing command syntax must continue working identically
        self.assertEqual(parse_user_command("Research NVIDIA")["type"], "company_discovery")
        self.assertEqual(parse_user_command("Discover Google")["type"], "company_discovery")

        # Web API /api/autonomous-discover + /api/discovery-runs + /api/promote-candidate
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())
            pages = {
                "https://veridianops.example/about": f"Published: {today}. Veridian Ops Corp provides fintech compliance workflows and KYC automation.",
                "https://veridianops.example/team": f"Published: {today}. Mira Kapoor is Chief Compliance Officer at Veridian Ops Corp.",
            }

            def router(q):
                if "veridian" in q.lower() and ("compliance" in q.lower() or "leadership" in q.lower()):
                    return [{"title": "Veridian Leadership", "url": "https://veridianops.example/team", "snippet": "Mira Kapoor serves as Chief Compliance Officer at Veridian Ops Corp."}]
                return [{"title": "Veridian Ops Corp KYC Automation", "url": "https://veridianops.example/about", "snippet": "Veridian Ops Corp automates fintech compliance workflows."}]

            orch.discovery_engine.search_tool = _RoutingSearchMock(router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            db.save_product_settings({
                "product_name": "KYCGuard",
                "what_it_does": "Automates fintech compliance and KYC automation workflows",
                "target_industries": "Fintech",
                "target_buyer_roles": "Chief Compliance Officer",
                "min_fit_score": "60",
            })

            handler = AgentWebHandler.__new__(AgentWebHandler)
            with patch("sales_agent.web_ui.orchestrator", orch), patch("sales_agent.web_ui.db", db):
                captured = {}

                def cap_json(data, status=200):
                    captured["status"] = status
                    captured["data"] = data

                handler.send_json = cap_json
                body = json.dumps({"limit": 2}).encode("utf-8")
                handler.headers = {"Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                handler.path = "/api/autonomous-discover"
                handler.do_POST()

                self.assertEqual(captured["status"], 200)
                run_id = captured["data"]["run_id"]
                self.assertTrue(run_id.startswith("run_"))
                self.assertEqual(captured["data"]["summary"]["qualified_added"], 1)

                handler.path = f"/api/discovery-runs?run_id={run_id}"
                handler.do_GET()
                self.assertEqual(captured["status"], 200)
                self.assertEqual(captured["data"]["run"]["run_id"], run_id)
                self.assertEqual(len(captured["data"]["qualified"]), 1)
                self.assertEqual(captured["data"]["qualified"][0]["email"], "NOT_PROVIDED")
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_cli_settings_discover_review_promote_and_manual_commands(self):
        from sales_agent import cli as cli_mod

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())

            # 1. Test interactive CLI 'settings' update persists ICP fields
            prompt_answers = iter([
                "y",
                "PulseOps",
                "Automates production line alerts",
                "Downtime triage delays",
                "Mid-market manufacturers",
                "Manufacturing",
                "Ohio",
                "Mid-Market",
                "Plant Director",
                "Competitor Corp",
                "manufacturing, alerts",
                "75",  # High threshold so borderline goes to MANUAL_REVIEW
                "Jordan",
                "PulseOps Co",
                "https://cal.com/jordan/15m",
            ])
            with patch.object(cli_mod.Prompt, "ask", side_effect=lambda *a, **kw: next(prompt_answers)):
                cli_mod.handle_settings(db)

            saved = db.get_product_settings()
            self.assertEqual(saved["product_name"], "PulseOps")
            self.assertEqual(saved["target_industries"], "Manufacturing")
            self.assertEqual(saved["target_geography"], "Ohio")
            self.assertEqual(saved["target_buyer_roles"], "Plant Director")
            self.assertEqual(saved["min_fit_score"], "75")

            # 2. Test CLI 'discover' -> Buckeye Forge Corp qualified; Oakridge placed in MANUAL_REVIEW (geography unconfirmed), then manually promoted
            pages = {
                "https://buckeyeforge.example/news": f"Published: {today}. Buckeye Forge Corp manufactures precision parts in Ohio.",
                "https://buckeyeforge.example/team": (
                    f"Published: {today}. Buckeye Forge Corp manufactures precision parts in Ohio. "
                    "Elena Novak is Plant Director at Buckeye Forge Corp."
                ),
                "https://oakridge.example/about": f"Published: {today}. Oakridge Tooling Corp manufactures industrial tooling and production line parts.",
                "https://oakridge.example/team": f"Published: {today}. Owen Clark is Plant Director at Oakridge Tooling Corp.",
            }

            def router(q):
                if "buckeye" in q.lower() and ("director" in q.lower() or "leadership" in q.lower()):
                    return [{"title": "Team | Buckeye Forge Corp", "url": "https://buckeyeforge.example/team", "snippet": "Elena Novak is Plant Director at Buckeye Forge Corp."}]
                if "buckeye" in q.lower():
                    return [{"title": "Buckeye Forge Corp Manufacturing", "url": "https://buckeyeforge.example/news", "snippet": "Buckeye Forge Corp operates Ohio precision parts production lines."}]
                if "oakridge" in q.lower() and ("director" in q.lower() or "leadership" in q.lower()):
                    return [{"title": "Team | Oakridge Tooling Corp", "url": "https://oakridge.example/team", "snippet": "Owen Clark is Plant Director at Oakridge Tooling Corp."}]
                if "oakridge" in q.lower():
                    return [{"title": "Oakridge Tooling Corp Manufacturing", "url": "https://oakridge.example/about", "snippet": "Oakridge Tooling Corp manufactures industrial tooling and production parts."}]
                return [
                    {"title": "Buckeye Forge Corp Manufacturing", "url": "https://buckeyeforge.example/news", "snippet": "Buckeye Forge Corp operates Ohio precision parts production lines."},
                    {"title": "Oakridge Tooling Corp Manufacturing", "url": "https://oakridge.example/about", "snippet": "Oakridge Tooling Corp manufactures industrial tooling and production parts."},
                ]

            orch.discovery_engine.search_tool = _RoutingSearchMock(router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            cli_mod.handle_autonomous_discovery(orch, limit=4)
            rev = orch.get_discovery_review()
            self.assertIsNotNone(rev["run"])
            cli_mod.handle_discovery_review(orch, run_id=rev["run"]["run_id"])

            self.assertGreaterEqual(len(rev["qualified"]), 1)
            touch_id = rev["qualified"][0]["touch_id"]

            # 3. Verify manual_review promotion with real candidate Owen Clark
            named_mr = [m for m in rev["manual_review"] if m.get("prospect_name")]
            self.assertGreaterEqual(len(named_mr), 1)
            prom = orch.promote_manual_review_candidate(named_mr[0]["id"])
            self.assertTrue(prom["lead_id"] > 0)
            self.assertEqual(db.get_touch(prom["touch"]["touch_id"])["status"], "AWAITING_APPROVAL")

            # 4. Existing manual 'add'/'research'/'leads'/'show'/'approve' flow continues working
            orch.researcher.search_tool = _RoutingSearchMock(router)
            orch.researcher.web_fetcher = _PageFetcherMock(pages)
            manual_res = orch.onboard_and_launch_lead(
                name="Marcus Hall",
                company="Summit Fabrication Inc",
                role="Plant Director",
                email="marcus@summitfab.example",
                industry="Manufacturing",
            )
            cli_mod.display_leads(db)
            cli_mod.show_lead_details(db, manual_res["lead_id"])
            approved = orch.approve_and_send(manual_res["first_touch"]["touch_id"])
            self.assertEqual(approved["status"], "SENT")
            # Discovery touch remains held in AWAITING_APPROVAL
            self.assertEqual(db.get_touch(touch_id)["status"], "AWAITING_APPROVAL")
            self.assertGreaterEqual(len(db.list_leads()), 2)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


class TestNoHardcodedAutonomousDiscoveryAssumptions(unittest.TestCase):
    """Ensure new autonomous discovery logic has zero hardcoded specific companies/people."""

    def test_no_hardcoded_companies_or_people_in_autonomous_modules(self):
        forbidden = [
            "oyo", "ritesh agarwal", "nvidia", "jensen huang", "sundar pichai",
            "satya nadella", "stockpilot", "neterwala", "zonal secondary",
        ]
        target_files = [
            "sales_agent/search/product_intelligence.py",
            "sales_agent/agents/orchestrator.py",
            "sales_agent/agents/drafting_agent.py",
            "sales_agent/verification.py",
        ]
        root = Path(__file__).resolve().parents[1]
        for rel in target_files:
            source = (root / rel).read_text(encoding="utf-8")
            tree = ast.parse(source)
            doc_ids = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                        doc_ids.add(id(node.body[0].value))
            lits = [
                str(n.value).lower()
                for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids
            ]
            joined = "\n".join(lits)
            for tok in forbidden:
                self.assertNotIn(tok, joined, msg=f"Forbidden hardcoded literal '{tok}' found in {rel}")


class TestLiveDiscoveryQualityFixesRegression(unittest.TestCase):
    """Deterministic mocked regression tests covering every live quality bug found in StockPilot-like discovery runs."""

    def test_limit_semantics_zero_dropped_noise_rejection_and_separated_scores(self):
        from sales_agent.search.product_intelligence import (
            is_individual_linkedin_profile_url,
            is_irrelevant_service_provider,
            is_job_board_or_directory_url,
            is_valid_company_candidate,
        )

        # URL & candidate extraction filters work dynamically
        self.assertTrue(is_job_board_or_directory_url("https://in.linkedin.com/jobs/head-supply-chain-jobs"))
        self.assertTrue(is_job_board_or_directory_url("https://www.naukri.com/inventory-manager-jobs"))
        self.assertFalse(is_job_board_or_directory_url("https://in.linkedin.com/in/rohan-mehta-supply-chain"))
        self.assertTrue(is_individual_linkedin_profile_url("https://in.linkedin.com/in/rohan-mehta-supply-chain"))
        self.assertFalse(is_valid_company_candidate("Zonal Secondary Logistics"))
        self.assertFalse(is_valid_company_candidate("Regional Warehouse Manager"))
        self.assertIsNotNone(is_irrelevant_service_provider("Apex Recruitment & Staffing Group"))

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            # Save a custom multi-industry product WITH stale OutreachIQ default UI feature IDs (feat_pipeline_governance)
            db.save_product_settings({
                "product_name": "TrackFlow Inventory",
                "what_it_does": "Multi-warehouse inventory optimization and demand replenishment for retail & FMCG distributors",
                "problems_solved": "Frequent stockouts, excess dead stock, and poor warehouse visibility across locations",
                "target_industries": "Retail, E-commerce, Wholesale, Distribution, FMCG, Consumer Goods, Logistics",
                "target_geography": "India",
                "target_company_size": "Mid-market to Enterprise",
                "target_buyer_roles": (
                    "Head of Supply Chain, Supply Chain Manager, Inventory Manager, "
                    "Head of Operations, Operations Manager, Warehouse Manager, Procurement Manager, COO, CTO"
                ),
                "relevant_keywords": "inventory replenishment, multi-warehouse, stockouts, retail supply chain",
                "min_fit_score": "60",
                "product_features": json.dumps([
                    {"id": "feat_rag_recon", "name": "AI Company Reconnaissance", "headline": "High-touch personalization", "description": "Multi-channel personalization for products"},
                    {"id": "feat_pipeline_governance", "name": "Pipeline Governance", "headline": "High control", "description": "Touch approval queue"},
                ]),
            })

            pages = {
                "https://bharatretail.example/news": {
                    "title": "BharatRetail Group Expands Multi-Warehouse Distribution in India",
                    "text": (
                        f"Published: {today}. BharatRetail Group operates 120 retail stores and regional distribution warehouses "
                        "across India managing FMCG and consumer goods inventory replenishment to eliminate stockouts."
                    ),
                },
                "https://bharatretail.example/leadership": {
                    "title": "BharatRetail Group Operations Leadership",
                    "text": (
                        f"Published: {today}. Ananya Kulkarni serves as Warehouse Manager at BharatRetail Group."
                    ),
                },
                "https://deccanmart.example/about": {
                    "title": "DeccanMart Wholesale Expands E-commerce Distribution in India",
                    "text": (
                        f"Published: {today}. DeccanMart Wholesale runs wholesale distribution and retail e-commerce warehouses "
                        "across India, modernizing multi-warehouse inventory replenishment and preventing stockouts."
                    ),
                },
                "https://metalalloy.example/about": {
                    "title": "Metal Alloy Group Overview",
                    "text": (
                        f"Published: {today}. Metal Alloy Group manufactures industrial ferro-alloys and heavy steel castings in Pune, India. "
                        "Known for high quality products with a personal touch across multi plant foundries."
                    ),
                },
                "https://kaveridist.example/about": {
                    "title": "Kaveri Distributors Corp Logistics Growth",
                    "text": (
                        f"Published: {today}. Kaveri Distributors Corp expands FMCG distribution hubs in India."
                    ),
                },
                "https://metrofresh.example/about": {
                    "title": "MetroFresh Retail Group Stores",
                    "text": f"Published: {today}. MetroFresh Retail Group operates grocery retail warehouses in India.",
                },
            }

            def router(q):
                ql = q.lower()
                if "bharatretail" in ql and ("warehouse manager" in ql or "procurement" in ql or "supply chain" in ql or "leadership" in ql):
                    return [
                        {"title": "Supply Chain Jobs in India", "url": "https://in.linkedin.com/jobs/head-supply-chain-jobs", "snippet": "Apply for Head of Supply Chain jobs via TalentBridge Personnel Search Services Group."},
                        {"title": "BharatRetail Group Operations Leadership", "url": "https://bharatretail.example/leadership", "snippet": "Ananya Kulkarni serves as Warehouse Manager at BharatRetail Group."},
                    ]
                if "bharatretail" in ql:
                    return [{"title": "BharatRetail Group News", "url": "https://bharatretail.example/news", "snippet": "BharatRetail Group expands retail warehouses in India."}]
                if "deccanmart" in ql and ("supply chain" in ql or "leadership" in ql or "linkedin" in ql):
                    # Generic LinkedIn job link ONLY — must NOT verify any person
                    return [{"title": "200+ Supply Chain Manager jobs at DeccanMart Wholesale", "url": "https://in.linkedin.com/jobs/supply-chain-manager-jobs", "snippet": "Zonal Secondary Logistics opening via Naukri."}]
                if "deccanmart" in ql:
                    return [{"title": "DeccanMart Wholesale Expansion", "url": "https://deccanmart.example/about", "snippet": "DeccanMart Wholesale runs India retail & wholesale warehouses."}]
                if "metal alloy" in ql:
                    return [
                        {"title": "Metal Alloy Group Overview", "url": "https://metalalloy.example/about", "snippet": "Metal Alloy Group produces heavy ferro-alloys in India."},
                        {"title": "Alloy Jobs", "url": "https://in.linkedin.com/jobs/metal-jobs", "snippet": "Careers listing."},
                    ]
                # Initial discovery returns > 3 candidates + job board noise + staffing agency + role fragment
                return [
                    {"title": "100+ Head of Supply Chain jobs in India", "url": "https://in.linkedin.com/jobs/head-supply-chain-jobs", "snippet": "Personnel Search Services Group hiring Zonal Secondary Logistics."},
                    {"title": "BharatRetail Group Expands Warehouses", "url": "https://bharatretail.example/news", "snippet": "BharatRetail Group operates retail & FMCG warehouses in India."},
                    {"title": "DeccanMart Wholesale India", "url": "https://deccanmart.example/about", "snippet": "DeccanMart Wholesale operates e-commerce distribution in India."},
                    {"title": "Metal Alloy Group High Touch Multi Products", "url": "https://metalalloy.example/about", "snippet": "Metal Alloy Group sells high quality products across multi sites."},
                    {"title": "Kaveri Distributors Corp", "url": "https://kaveridist.example/about", "snippet": "Kaveri Distributors Corp operates FMCG warehouses."},
                    {"title": "MetroFresh Retail Group", "url": "https://metrofresh.example/about", "snippet": "MetroFresh Retail Group operates grocery stores."},
                ]

            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())
            orch.discovery_engine.search_tool = _RoutingSearchMock(router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            res = orch.run_autonomous_discovery(limit=3)
            sm = res["summary"]

            # 1. Limit semantics: at most 3 unique companies discovered & researched
            self.assertLessEqual(sm["unique_companies_discovered"], 3)
            self.assertLessEqual(sm["companies_researched"], 3)
            self.assertEqual(sm["unique_companies_discovered"], 3)
            self.assertGreater(sm["search_results_retrieved"], 3)

            # 2. 100% disposition reconciliation (0 unaccounted candidates)
            total_disp = (
                sm["qualified_added"]
                + sm["manual_review_count"]
                + sm["rejected_count"]
                + sm["duplicates_skipped"]
            )
            self.assertEqual(total_disp, sm["unique_companies_discovered"])
            persisted_cands = db.get_discovery_candidates(run_id=res["run_id"])
            self.assertEqual(len(persisted_cands), sm["unique_companies_discovered"])

            # 3. Noise & irrelevant entities never entered evaluated companies
            all_names = [c["company_name"] for c in persisted_cands]
            self.assertFalse(any("Personnel Search" in n for n in all_names))
            self.assertFalse(any("Zonal Secondary" in n for n in all_names))

            # 4. Decision-maker discovery covered cluster queries including Warehouse Manager -> qualified Ananya Kulkarni
            self.assertEqual(sm["qualified_added"], 1)
            q_item = res["qualified"][0]
            self.assertEqual(q_item["company_name"], "BharatRetail Group")
            self.assertEqual(q_item["prospect_name"], "Ananya Kulkarni")
            self.assertIn("Warehouse Manager", q_item["prospect_role"])
            self.assertGreater(q_item["decision_maker_fit_score"], 0)
            self.assertGreaterEqual(q_item["overall_qualification_score"], 60)

            # 5. High company fit WITHOUT verified decision-maker (DeccanMart) MUST NOT auto-qualify (score capped, MANUAL_REVIEW)
            mr_companies = {c["company_name"]: c for c in res["manual_review"]}
            self.assertIn("DeccanMart Wholesale", mr_companies)
            deccan = mr_companies["DeccanMart Wholesale"]
            self.assertGreaterEqual(deccan["company_fit_score"], 60)
            self.assertEqual(deccan["decision_maker_fit_score"], 0)
            self.assertLessEqual(deccan["overall_qualification_score"], 55)
            # LinkedIn /jobs URL was NOT saved as evidence on DeccanMart
            self.assertFalse(any("/jobs/" in u for u in deccan.get("source_urls", [])))

            # 6. Off-industry company (Metal Alloy Group) with filler words ("high, multi, products, touch") is REJECTED cleanly
            rej_companies = {c["company_name"]: c for c in res["rejected"]}
            self.assertIn("Metal Alloy Group", rej_companies)
            alloy = rej_companies["Metal Alloy Group"]
            self.assertLess(alloy["company_fit_score"], 50)
            self.assertEqual(alloy["decision_maker_fit_score"], 0)
            self.assertLess(alloy["overall_qualification_score"], 45)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_individual_linkedin_in_profile_verified_but_jobs_rejected(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            db.save_product_settings({
                "product_name": "StockFlow",
                "what_it_does": "Supply chain and inventory forecasting SaaS for wholesale distributors",
                "problems_solved": "Inventory stockouts across warehouses",
                "target_industries": "Wholesale, Distribution, Logistics",
                "target_geography": "India",
                "target_buyer_roles": "Procurement Manager, Head of Supply Chain, COO",
                "min_fit_score": "60",
            })

            pages = {
                "https://veritasdist.example/about": {
                    "title": "Veritas Distributors Group Overview",
                    "text": f"Published: {today}. Veritas Distributors Group operates wholesale FMCG distribution warehouses in India.",
                },
            }

            def router(q):
                ql = q.lower()
                if "site:linkedin.com/in" in ql or "procurement manager" in ql or "head of supply chain" in ql:
                    return [
                        {
                            "title": "Rohan Deshmukh - Head of Supply Chain - Veritas Distributors Group | LinkedIn",
                            "url": "https://in.linkedin.com/in/rohan-deshmukh-supply-chain",
                            "snippet": "Rohan Deshmukh is Head of Supply Chain at Veritas Distributors Group overseeing inventory and procurement.",
                        }
                    ]
                return [
                    {
                        "title": "Veritas Distributors Group Wholesale Logistics",
                        "url": "https://veritasdist.example/about",
                        "snippet": "Veritas Distributors Group distributes FMCG goods across India.",
                    }
                ]

            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())
            orch.discovery_engine.search_tool = _RoutingSearchMock(router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            res = orch.run_autonomous_discovery(limit=1, custom_companies=["Veritas Distributors Group"])
            self.assertEqual(res["summary"]["decision_makers_identified"], 1)
            self.assertEqual(res["summary"]["qualified_added"], 1)
            q = res["qualified"][0]
            self.assertEqual(q["prospect_name"], "Rohan Deshmukh")
            self.assertEqual(q["prospect_role"], "Head of Supply Chain")
            self.assertEqual(q["linkedin_url"], "https://in.linkedin.com/in/rohan-deshmukh-supply-chain")
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_ollama_timeout_enters_cooldown_and_flags_fallback_honestly(self):
        import requests
        from sales_agent.search.discovery import CompanyDiscoveryEngine

        OllamaClient.reset_cooldown()
        client = OllamaClient(base_url="http://127.0.0.1:11434", model="llama3.2", request_timeout=5.0, cooldown_seconds=60.0)
        client.api_provider = "ollama"

        with patch("sales_agent.llm.ollama_client.requests.get") as mock_get, patch(
            "sales_agent.llm.ollama_client.requests.post", side_effect=requests.ReadTimeout("timed out after 5s")
        ) as mock_post:
            mock_get.return_value.status_code = 200
            mock_get.return_value.json.return_value = {"models": [{"name": "llama3.2"}]}

            # First call times out -> records fallback state & enters transient cooldown
            with self.assertRaises(TimeoutError):
                client.generate_json('{"company": "Acme"}', system_prompt="Extract JSON")
            self.assertTrue(client.used_fallback)
            self.assertIn("timed out", client.last_fallback_reason.lower())
            self.assertFalse(client.is_connected())
            self.assertEqual(mock_post.call_count, 1)

            # Second call immediately respects cooldown and does NOT repeat the blocking HTTP timeout
            with self.assertRaises(TimeoutError):
                client.generate_json('{"company": "Beta"}', system_prompt="Extract JSON")
            self.assertTrue(client.used_fallback)
            self.assertEqual(mock_post.call_count, 1)

            # Discovery engine continues deterministically with llm_analysis_used=False and zero extra timeouts
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            engine = CompanyDiscoveryEngine(ollama=client)
            engine.search_tool = _RoutingSearchMock(lambda q: [{
                "title": "Veritas Distributors Group Overview",
                "url": "https://veritasdist.example/about",
                "snippet": "Veritas Distributors Group distributes FMCG goods across India.",
            }])
            engine.web_fetcher = _PageFetcherMock({
                "https://veritasdist.example/about": {
                    "title": "Veritas Distributors Group Overview",
                    "text": f"Published: {today}. Veritas Distributors Group operates wholesale distribution warehouses.",
                }
            })
            engine._custom_page_fetcher = None
            disc = engine.discover("Veritas Distributors Group", allow_reference_fallback=False)
            self.assertIn(disc["status"], ("OK", "PARTIAL"))
            self.assertFalse(disc["source_provenance"]["llm_analysis_used"])
            self.assertEqual(mock_post.call_count, 1)

        # Clean up cooldown state for subsequent tests
        OllamaClient.reset_cooldown()

    def test_discovery_review_selects_latest_completed_run_and_isolates_runs(self):
        from sales_agent import cli as cli_mod

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())

            # Seed older completed run (run_old)
            db.create_discovery_run("run_8eacc4becf", "StockPilot AI", {"product_name": "StockPilot AI"}, ["q_old"])
            db.add_discovery_candidate({
                "run_id": "run_8eacc4becf",
                "company_name": "Old Metals Co",
                "qualification_status": "REJECTED",
                "decision_reason": "Off-industry old run candidate",
                "fit_score": 25,
                "company_fit_score": 25,
                "decision_maker_fit_score": 0,
                "overall_qualification_score": 19,
            })
            db.complete_discovery_run(
                "run_8eacc4becf",
                "COMPLETED",
                {
                    "search_results_retrieved": 4,
                    "unique_companies_discovered": 1,
                    "companies_researched": 1,
                    "decision_makers_identified": 0,
                    "qualified_added": 0,
                    "manual_review_count": 0,
                    "rejected_count": 1,
                    "duplicates_skipped": 0,
                    "drafts_created": 0,
                },
            )

            # Seed newer completed run (run_51f9d1e61e) AFTER run_8eacc4becf
            db.create_discovery_run("run_51f9d1e61e", "StockPilot AI", {"product_name": "StockPilot AI"}, ["q_new"])
            db.add_discovery_candidate({
                "run_id": "run_51f9d1e61e",
                "company_name": "FreshRetail India Pvt",
                "prospect_name": "Kavita Rao",
                "prospect_role": "Head of Supply Chain",
                "qualification_status": "QUALIFIED",
                "decision_reason": "Qualified newest run prospect",
                "fit_score": 88,
                "company_fit_score": 84,
                "decision_maker_fit_score": 100,
                "overall_qualification_score": 88,
            })
            db.complete_discovery_run(
                "run_51f9d1e61e",
                "COMPLETED",
                {
                    "search_results_retrieved": 9,
                    "unique_companies_discovered": 1,
                    "companies_researched": 1,
                    "decision_makers_identified": 1,
                    "qualified_added": 1,
                    "manual_review_count": 0,
                    "rejected_count": 0,
                    "duplicates_skipped": 0,
                    "drafts_created": 1,
                },
            )

            # Seed an unfinished RUNNING run created later — must NOT shadow latest completed run
            db.create_discovery_run("run_wip_incomplete", "StockPilot AI", {"product_name": "StockPilot AI"}, ["q_wip"])

            # 1. No run_id supplied -> selects most recently COMPLETED run (run_51f9d1e61e)
            latest = orch.get_discovery_review()
            self.assertIsNotNone(latest["run"])
            self.assertEqual(latest["run"]["run_id"], "run_51f9d1e61e")
            self.assertEqual(latest["summary"]["qualified_added"], 1)
            self.assertEqual(latest["summary"]["rejected_count"], 0)
            self.assertEqual(len(latest["qualified"]), 1)
            self.assertEqual(latest["qualified"][0]["company_name"], "FreshRetail India Pvt")
            self.assertEqual(latest["rejected"], [])
            self.assertTrue(all(c["run_id"] == "run_51f9d1e61e" for c in latest["qualified"]))

            # 2. Explicit run_id selects exact requested older run without mixing newer run data
            older = orch.get_discovery_review(run_id="run_8eacc4becf")
            self.assertIsNotNone(older["run"])
            self.assertEqual(older["run"]["run_id"], "run_8eacc4becf")
            self.assertEqual(older["summary"]["qualified_added"], 0)
            self.assertEqual(older["summary"]["rejected_count"], 1)
            self.assertEqual(older["qualified"], [])
            self.assertEqual(len(older["rejected"]), 1)
            self.assertEqual(older["rejected"][0]["company_name"], "Old Metals Co")

            # 3. Nonexistent explicit run_id returns None cleanly (never falls back silently)
            missing = orch.get_discovery_review(run_id="run_does_not_exist")
            self.assertIsNone(missing["run"])
            self.assertEqual(missing["qualified"], [])

            # 4. Empty string run_id to get_discovery_candidates never returns mixed runs
            self.assertEqual(db.get_discovery_candidates(run_id=""), [])

            # 5. Same-timestamp tie-breaker deterministically prefers newer rowid DESC.
            # The shared timestamp is derived from the clock (5 minutes ahead) instead of a
            # hardcoded literal, so the real runs completed above with datetime.utcnow() can
            # never be newer than the tie rows and hide the rowid tie-break.
            tie_ts = (datetime.utcnow() + timedelta(minutes=5)).isoformat(timespec="seconds")
            with db.get_connection() as conn:
                for tie_run_id, tie_qualified in (("run_tie_older", 0), ("run_tie_newer", 2)):
                    conn.execute(
                        """
                        INSERT INTO discovery_runs (run_id, status, product_name, created_at, completed_at, qualified_added)
                        VALUES (?, 'COMPLETED', 'TieProd', ?, ?, ?)
                        """,
                        (tie_run_id, tie_ts, tie_ts, tie_qualified),
                    )
                conn.commit()
            tie_latest = orch.get_discovery_review()
            self.assertEqual(tie_latest["run"]["run_id"], "run_tie_newer")

            # 6. CLI command parsing & handle_discovery_review preserve explicit vs default run selection
            p_default = parse_user_command("discover --review")
            self.assertTrue(p_default["review"])
            self.assertIsNone(p_default["run_id"])
            p_explicit = parse_user_command("discover --review run_8eacc4becf")
            self.assertTrue(p_explicit["review"])
            self.assertEqual(p_explicit["run_id"], "run_8eacc4becf")
            self.assertEqual(parse_user_command("Discover Google")["type"], "company_discovery")
            cli_mod.handle_discovery_review(orch, run_id=None)

            # 7. All historical discovery runs remain preserved in DB
            all_runs = db.list_discovery_runs(limit=20)
            all_ids = {r["run_id"] for r in all_runs}
            self.assertTrue({"run_8eacc4becf", "run_51f9d1e61e", "run_wip_incomplete", "run_tie_older", "run_tie_newer"}.issubset(all_ids))
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_market_match_ddg_shortcircuit_cpu_ollama_guard_and_web_api(self):
        from sales_agent.search.duckduckgo import DuckDuckGoSearchTool

        # 1. Hard transport failure helper & short-circuit prevent multi-backend 3x spin
        self.assertTrue(DuckDuckGoSearchTool._is_hard_transport_failure("curl: (60) SSL certificate problem: CERTIFICATE_VERIFY_FAILED"))
        self.assertTrue(DuckDuckGoSearchTool._is_hard_transport_failure("NameResolutionError: Failed to resolve host"))
        self.assertFalse(DuckDuckGoSearchTool._is_hard_transport_failure("No results matched query"))

        ddg = DuckDuckGoSearchTool(cache_ttl_seconds=0)
        isolated_calls = []

        def fake_ddgs(query, limit, backend_opt="lite"):
            isolated_calls.append(backend_opt)
            return [], "RequestError: CERTIFICATE_VERIFY_FAILED"

        with patch.object(ddg, "_search_urllib", return_value=([], "SSL CERTIFICATE_VERIFY_FAILED")), \
             patch.object(ddg, "_search_ddgs_isolated", side_effect=fake_ddgs):
            status_res = ddg.search_with_status("retail inventory optimization")
        self.assertEqual(status_res["status"], "FAILED")
        self.assertEqual(status_res["results"], [])
        self.assertEqual(len(isolated_calls), 1)

        class _CountingLocalLLM(OllamaClient):
            def __init__(self):
                super().__init__(base_url="http://127.0.0.1:11434", model="llama3.2:3b", nvidia_api_key="", gemini_api_key="")
                self.json_calls = 0

            def check_health(self):
                return True

            def is_connected(self):
                return True

            def generate(self, prompt, system_prompt="", temperature=0.4, max_tokens=1024):
                return ""

            def generate_json(self, prompt, system_prompt="", fallback_dict=None, max_tokens=1024):
                self.json_calls += 1
                return {
                    "candidates": [
                        {
                            "company_name": "FreshMart Retail India",
                            "domain": "freshmartretail.example.in",
                            "website": "https://freshmartretail.example.in/about",
                            "industry": "Retail",
                            "why_potential_buyer": "Multi-store retail chain scaling regional warehouse inventory.",
                        },
                        {
                            "company_name": "MetroBazaar Wholesale",
                            "domain": "metrobazaar.example.in",
                            "website": "https://metrobazaar.example.in/about",
                            "industry": "Wholesale",
                            "why_potential_buyer": "Regional FMCG distributor managing replenishment across depots.",
                        },
                    ]
                }

        class _FailingSearchMock:
            def __init__(self):
                self.queries_seen = []

            def search(self, query, max_results=5):
                return []

            def search_with_status(self, query, max_results=5):
                self.queries_seen.append(query)
                return {
                    "status": "FAILED",
                    "results": [],
                    "error": "SSL CERTIFICATE_VERIFY_FAILED",
                    "backend": None,
                }

            def search_lead_context(self, name, company, role=""):
                return []

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            db.save_product_settings({
                "product_name": "StockPilot AI",
                "what_it_does": "AI inventory forecasting and multi-warehouse replenishment for retail and FMCG",
                "target_industries": "Retail, FMCG, Wholesale",
                "target_geography": "India",
                "target_buyer_roles": "Head of Supply Chain, COO",
                "min_fit_score": "60",
            })

            local_llm = _CountingLocalLLM()
            orch = OutreachOrchestrator(db=db, ollama=local_llm)

            # 2. Failed live search must surface FAILED diagnostics with zero fake results
            failing_search = _FailingSearchMock()
            orch.discovery_engine.search_tool = failing_search
            orch.discovery_engine.web_fetcher = _PageFetcherMock({})
            orch.discovery_engine._custom_page_fetcher = None

            handler = AgentWebHandler.__new__(AgentWebHandler)
            with patch("sales_agent.web_ui.orchestrator", orch), patch("sales_agent.web_ui.db", db):
                captured = {}

                def cap_json(data, status=200):
                    captured["status"] = status
                    captured["data"] = data

                handler.send_json = cap_json
                body = json.dumps({"category": "all"}).encode("utf-8")
                handler.headers = {"Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                handler.path = "/api/match-product"
                handler.do_POST()

                self.assertEqual(captured["status"], 200)
                self.assertEqual(captured["data"]["matches"], [])
                diag = captured["data"].get("diagnostics") or {}
                self.assertEqual(diag.get("search_status"), "FAILED")
                self.assertTrue(len(diag.get("errors") or []) >= 1)
                self.assertLessEqual(len(failing_search.queries_seen), 3)
                self.assertEqual(local_llm.json_calls, 0)

                # Non-dict JSON body must not crash /api/match-product
                non_dict_body = b"[]"
                handler.headers = {"Content-Length": str(len(non_dict_body))}
                handler.rfile = io.BytesIO(non_dict_body)
                handler.path = "/api/match-product"
                handler.do_POST()
                self.assertEqual(captured["status"], 200)
                self.assertEqual(captured["data"]["matches"], [])

                # 3. Live retail search matches StockPilot AI within budget & skips redundant CPU LLM calls
                pages = {
                    "https://freshmartretail.example.in/about": f"Published: {today}. FreshMart Retail India operates 120 retail stores and regional warehouses across India. Rohan Mehta serves as Head of Supply Chain.",
                    "https://metrobazaar.example.in/about": f"Published: {today}. MetroBazaar Wholesale supplies FMCG distribution depots across West India. Anita Nair is COO.",
                }

                def live_router(q):
                    ql = q.lower()
                    if "freshmart" in ql:
                        return [{
                            "title": "FreshMart Retail India - Supply Chain & Operations",
                            "url": "https://freshmartretail.example.in/about",
                            "snippet": "FreshMart Retail India expands retail warehouses. Rohan Mehta is Head of Supply Chain.",
                        }]
                    if "metrobazaar" in ql:
                        return [{
                            "title": "MetroBazaar Wholesale - FMCG Distribution",
                            "url": "https://metrobazaar.example.in/about",
                            "snippet": "MetroBazaar Wholesale scales FMCG depots. Anita Nair is COO.",
                        }]
                    return [
                        {
                            "title": "FreshMart Retail India opens new regional warehouse",
                            "url": "https://freshmartretail.example.in/about",
                            "snippet": "FreshMart Retail India scales inventory across 120 retail stores in India.",
                        },
                        {
                            "title": "MetroBazaar Wholesale automates replenishment",
                            "url": "https://metrobazaar.example.in/about",
                            "snippet": "MetroBazaar Wholesale manages FMCG distribution across depots.",
                        },
                    ]

                orch.discovery_engine.search_tool = _RoutingSearchMock(live_router)
                orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
                orch.discovery_engine._custom_page_fetcher = None
                local_llm.json_calls = 0

                body_ok = json.dumps({"category": "all"}).encode("utf-8")
                handler.headers = {"Content-Length": str(len(body_ok))}
                handler.rfile = io.BytesIO(body_ok)
                handler.path = "/api/match-product"
                handler.do_POST()

                self.assertEqual(captured["status"], 200)
                matches = captured["data"]["matches"]
                self.assertGreaterEqual(len(matches), 1)
                self.assertTrue(all(m.get("company") not in {"Figma", "Databricks", "Stripe", "Snowflake"} for m in matches))
                self.assertLessEqual(local_llm.json_calls, 1)
                ok_diag = captured["data"].get("diagnostics") or {}
                self.assertEqual(ok_diag.get("search_status"), "SUCCESS")
                self.assertIsInstance(ok_diag.get("elapsed_seconds"), float)

            # 4. Web UI served HTML includes non-infinite loading controls, timeouts, and error UI
            buf = io.BytesIO()
            html_handler = AgentWebHandler.__new__(AgentWebHandler)
            html_handler.path = "/"
            html_handler.headers = {}
            html_handler.wfile = buf
            html_handler.send_response = lambda *a, **kw: None
            html_handler.send_header = lambda *a, **kw: None
            html_handler.end_headers = lambda *a, **kw: None
            with patch("sales_agent.web_ui.orchestrator", orch), patch("sales_agent.web_ui.db", db):
                html_handler.do_GET()
            rendered_html = buf.getvalue().decode("utf-8")
            for marker in (
                'id="market-matcher-title"',
                'id="market-matcher-subtitle"',
                "LIVE WEB SEARCH",
                "_marketMatchAbort",
                "AbortController",
                "60000",
                "120000",
                "65000",
                "market-match-elapsed",
                "Retry Search",
            ):
                self.assertIn(marker, rendered_html)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_entity_verification_confidence_caps_no_generic_hooks_and_manual_review_gate(self):
        from sales_agent.search.product_intelligence import (
            extract_companies_from_evidence,
            is_software_vendor_for_non_software_buyer,
            is_valid_company_candidate,
        )
        from sales_agent.search.web_fetcher import extract_readable_text

        # 1. UI headings, retail category labels, and generic descriptors must be rejected as companies
        for bad_entity in (
            "Store Health",
            "Patient Care",
            "Stock Inventory",
            "Retail Solutions",
            "Inventory Software",
            "Digital Logistics",
        ):
            self.assertFalse(is_valid_company_candidate(bad_entity), f"Must reject non-company '{bad_entity}'")
        self.assertTrue(is_valid_company_candidate("Heartland Dental"))
        self.assertTrue(is_valid_company_candidate("FreshMart Retail India"))

        # 2. Clean headline truncation (no dangling trailing comma) & placeholder 'None' exclusion handling
        stock_settings = {
            "product_name": "TrackPro AI",
            "what_it_does": "Inventory forecasting and replenishment for retail chains and wholesalers",
            "problems_solved": "Frequent stockouts, excess inventory, inaccurate stock records, manual inventory tracking,",
            "target_industries": "Retail, Wholesale, Distribution, FMCG",
            "target_geography": "India",
            "target_buyer_roles": "Head of Supply Chain, COO",
            "excluded_entities": "None",
            "min_fit_score": "60",
        }
        prof = extract_product_profile(stock_settings)
        self.assertEqual(prof["excluded_entities"], [])
        self.assertFalse(prof["main_features"][0]["headline"].endswith(","))

        # 3. HTML Organization / SoftwareApplication extraction rejects widget heading & SaaS vendor mismatch
        vendor_html = """
        <html>
          <head>
            <title>VendSuite | Retail Operations Software | India</title>
            <meta property="og:site_name" content="VendSuite" />
            <meta name="description" content="VendSuite is retail operations software for multi-store chains in India." />
            <script type="application/ld+json">
              {"@context":"https://schema.org","@graph":[
                {"@type":"Organization","name":"VendSuite","url":"https://vendsuite.example/"},
                {"@type":"SoftwareApplication","name":"VendSuite App"}
              ]}
            </script>
          </head>
          <body>
            <main>
              <h3>Store Health</h3>
              <p>Store health and KPIs at a glance. Book a Demo or start a Free Trial today.</p>
            </main>
          </body>
        </html>
        """
        parsed_vendor = extract_readable_text(vendor_html)
        self.assertEqual(parsed_vendor["org_name"], "VendSuite")
        self.assertIn("SoftwareApplication", parsed_vendor["schema_types"])

        ev_items = [{
            "title": parsed_vendor["title"],
            "url": "https://vendsuite.example/",
            "snippet": parsed_vendor["meta_description"],
            "fetched_text": parsed_vendor["text"],
            **{k: parsed_vendor[k] for k in ("site_name", "org_name", "legal_name", "org_url", "schema_types")},
        }]
        extracted_cands = extract_companies_from_evidence(ev_items, prof)
        extracted_names = [c["company_name"] for c in extracted_cands]
        self.assertNotIn("Store Health", extracted_names)
        self.assertNotIn("VendSuite", extracted_names)
        self.assertIsNotNone(is_software_vendor_for_non_software_buyer("VendSuite", parsed_vendor["meta_description"], prof, parsed_vendor["schema_types"]))

        # 4. Partially verified / mismatched entity with Problem=0, Cap=0, Buyer=0, no buying signal:
        # Must NEVER get HIGH confidence, 55% fit, mismatched official domain, or generic pitch hook
        bad_fit = score_company_fit(
            {
                "company_name": "Unverified Retail Label",
                "industry": "Retail",
                "domain": "unrelatedvendor.example",
                "website": "https://unrelatedvendor.example",
                "company_overview": "Unverified Retail Label is a retail category term in India.",
                "business_activities": ["General consumer category overview"],
                "recent_announcements": [],
                "prospects": [],
                "sources_retrieved": [{"url": "https://unrelatedvendor.example", "title": "General Page", "fetched_excerpt": "retail overview in India"}],
                "source_provenance": {"live_search_snippets": 1, "fetched_webpages": 1},
            },
            prof["main_features"],
            product_profile=prof,
        )
        self.assertFalse(bad_fit["has_verified_domain"])
        self.assertFalse(bad_fit["company_identity_verified"])
        self.assertFalse(bad_fit["buyer_verified"])
        self.assertLessEqual(bad_fit["company_fit_score"], 35)
        self.assertLessEqual(bad_fit["overall_qualification_score"], 32)
        self.assertLess(bad_fit["confidence"], 0.5)
        self.assertEqual(bad_fit["confidence_label"], "LOW")
        self.assertEqual(bad_fit["recommended_hook"], "")

        # 5. End-to-end auto_match_companies_for_product + select_and_launch_prospect Manual Review gate
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            db.save_product_settings(stock_settings)
            orch = OutreachOrchestrator(db=db, ollama=_OfflineMockLLM())

            pages = {
                "https://deccanretail.example/about": (
                    f"<html><head><title>DeccanRetail Pvt Ltd</title>"
                    f"<meta property='og:site_name' content='DeccanRetail' /></head><body><main>"
                    f"<p>Published: {today}. DeccanRetail Pvt Ltd operates 65 retail and FMCG distribution warehouses across India, "
                    f"preventing stockouts and automating inventory replenishment.</p>"
                    f"</main></body></html>"
                ),
                "https://bharatsupply.example/about": (
                    f"<html><head><title>BharatSupply Retail India</title>"
                    f"<meta property='og:site_name' content='BharatSupply' /></head><body><main>"
                    f"<p>Published: {today}. BharatSupply Retail India expanded 40 retail warehouses across India "
                    f"and is modernizing inventory forecasting to eliminate stockouts.</p>"
                    f"<p>Rohan Verma serves as Head of Supply Chain at BharatSupply Retail India.</p>"
                    f"</main></body></html>"
                ),
            }

            def match_router(q):
                ql = q.lower()
                if "unverified" in ql:
                    return [{
                        "title": "Unverified Retail Label article",
                        "url": "https://unrelatedvendor.example/blog/post",
                        "snippet": "Some retail discussion in India without official entity.",
                    }]
                if "deccanretail" in ql:
                    return [{
                        "title": "DeccanRetail Pvt Ltd Warehouse Expansion",
                        "url": "https://deccanretail.example/about",
                        "snippet": "DeccanRetail Pvt Ltd runs retail warehouses in India.",
                    }]
                if "bharatsupply" in ql:
                    return [{
                        "title": "BharatSupply Retail India Supply Chain Leadership",
                        "url": "https://bharatsupply.example/about",
                        "snippet": "BharatSupply Retail India expanded 40 warehouses in India. Rohan Verma is Head of Supply Chain.",
                    }]
                return [
                    {
                        "title": "BharatSupply Retail India Expands Warehouses",
                        "url": "https://bharatsupply.example/about",
                        "snippet": "BharatSupply Retail India operates retail distribution in India.",
                    },
                    {
                        "title": "DeccanRetail Pvt Ltd Overview",
                        "url": "https://deccanretail.example/about",
                        "snippet": "DeccanRetail Pvt Ltd runs wholesale and retail stores in India.",
                    },
                ]

            orch.discovery_engine.search_tool = _RoutingSearchMock(match_router)
            orch.discovery_engine.web_fetcher = _PageFetcherMock(pages)
            orch.discovery_engine._custom_page_fetcher = None

            # A. Unverified target must NOT inherit unrelated domain, must NOT get HIGH confidence, must stay MANUAL_REVIEW
            custom_unver = orch.match_companies_for_product(custom_companies=["Unverified Retail Label"])
            self.assertEqual(len(custom_unver), 1)
            cu = custom_unver[0]
            self.assertEqual(cu["domain"], "")
            self.assertEqual(cu["website"], "")
            self.assertFalse(cu["company_verified"])
            self.assertFalse(cu["buyer_verified"])
            self.assertEqual(cu["qualification_status"], "MANUAL_REVIEW")
            self.assertNotEqual(cu["confidence_label"], "HIGH")
            self.assertEqual(cu["recommended_hook"], "")

            # Attempting to launch unverified candidate MUST hold in MANUAL_REVIEW and create ZERO fake leads
            leads_before = len(db.list_leads())
            launch_unver = orch.select_and_launch_prospect(
                company=cu["company"],
                prospect_name=cu["prospect_name"],
                designation=cu["prospect_role"],
                context_dossier={**cu["context_dossier"], "buyer_verified": cu["buyer_verified"], "source_urls": cu["source_urls"]},
            )
            self.assertEqual(launch_unver["status"], "MANUAL_REVIEW")
            self.assertIsNone(launch_unver["lead_id"])
            self.assertEqual(len(db.list_leads()), leads_before)

            # B. Real retail company missing buyer role -> PARTIALLY_VERIFIED / MANUAL_REVIEW, NEVER HIGH confidence
            partial_matches = orch.match_companies_for_product(custom_companies=["DeccanRetail Pvt Ltd"])
            self.assertEqual(len(partial_matches), 1)
            pm = partial_matches[0]
            self.assertEqual(pm["domain"], "deccanretail.example")
            self.assertEqual(pm["qualification_status"], "MANUAL_REVIEW")
            self.assertFalse(pm["buyer_verified"])
            self.assertNotEqual(pm["confidence_label"], "HIGH")

            # C. Real company + official site + buying signal + verified Head of Supply Chain -> QUALIFIED & HIGH confidence
            qual_matches = orch.match_companies_for_product(custom_companies=["BharatSupply Retail India"])
            self.assertEqual(len(qual_matches), 1)
            qm = qual_matches[0]
            self.assertEqual(qm["domain"], "bharatsupply.example")
            self.assertTrue(qm["company_verified"])
            self.assertTrue(qm["buyer_verified"])
            self.assertEqual(qm["qualification_status"], "QUALIFIED")
            self.assertEqual(qm["confidence_label"], "HIGH")
            self.assertGreaterEqual(qm["fit_score"], 60)
            self.assertTrue(qm["recommended_hook"])

            # D. Web UI HTML includes clear qualification/confidence/hook/manual-review guardrails
            buf = io.BytesIO()
            html_handler = AgentWebHandler.__new__(AgentWebHandler)
            html_handler.path = "/"
            html_handler.headers = {}
            html_handler.wfile = buf
            html_handler.send_response = lambda *a, **kw: None
            html_handler.send_header = lambda *a, **kw: None
            html_handler.end_headers = lambda *a, **kw: None
            with patch("sales_agent.web_ui.orchestrator", orch), patch("sales_agent.web_ui.db", db):
                html_handler.do_GET()
            ui_html = buf.getvalue().decode("utf-8")
            for ui_marker in (
                "Hold in Manual Review",
                "CONFIDENCE",
                "No company-specific buying signal verified",
                "Official website unverified",
            ):
                self.assertIn(ui_marker, ui_html)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


class SearchBackendAndFilteringTests(unittest.TestCase):
    """Regression coverage for pure-Python RSS/Bing/reference search fallbacks, noise filtering, and NVIDIA thinking toggle."""

    def test_bing_url_decoder_and_html_parser_skip_style_and_ads(self):
        import base64
        from sales_agent.search.duckduckgo import _BingHtmlParser, _decode_bing_result_url

        encoded = "a1" + base64.urlsafe_b64encode(b"https://acmelogistics.com/about").decode("ascii").rstrip("=")
        self.assertEqual(
            _decode_bing_result_url(f"https://www.bing.com/ck/a?!&&p=123&u={encoded}&ntb=1"),
            "https://acmelogistics.com/about",
        )
        self.assertEqual(
            _decode_bing_result_url("https://www.bing.com/aclick?ld=xyz&u=https%3A%2F%2Fspam.example.com"),
            "",
        )
        self.assertEqual(
            _decode_bing_result_url("https://www.bing.com/ck/a?!&&u=http://127.0.0.1/admin"),
            "",
        )

        html_doc = f"""
        <html><body><ol id="b_results">
          <li class="b_algo">
            <style>.b_algo h2 {{ color: red; }}</style>
            <h2><a href="https://www.bing.com/ck/a?!&&u={encoded}">Acme Logistics Expands Warehouses</a></h2>
            <div class="b_caption"><p>Acme Logistics opens three fulfillment centers across regional hubs.</p></div>
          </li>
          <li class="b_algo">
            <h2><a href="https://www.bing.com/aclick?ld=ad">Sponsored Ad Link</a></h2>
            <p>Buy now</p>
          </li>
        </ol></body></html>
        """
        parser = _BingHtmlParser()
        parser.feed(html_doc)
        parser.close()
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["title"], "Acme Logistics Expands Warehouses")
        self.assertEqual(parser.results[0]["url"], "https://acmelogistics.com/about")
        self.assertNotIn("color: red", parser.results[0]["snippet"])

    def test_search_with_status_cooldown_and_bing_google_news_rss_fallback(self):
        from sales_agent.search.duckduckgo import DuckDuckGoSearchTool

        tool = DuckDuckGoSearchTool()
        tool.max_results = 4

        bing_rss_xml = """<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Allcargo Logistics opens new distribution hub</title>
            <link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3a%2f%2fretail.example.org%2fallcargo-hub</link>
            <description>Allcargo Logistics expanded warehouse automation across Mumbai and Pune.</description>
          </item>
        </channel></rss>"""

        gnews_rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>DeoDap scales multi-warehouse fulfillment - Business Daily</title>
            <link>https://news.google.com/rss/articles/CBMiTestArticle123?oc=5</link>
            <description>&lt;a href="https://news.google.com/rss/articles/CBMiTestArticle123"&gt;DeoDap scales multi-warehouse fulfillment&lt;/a&gt; Business Daily</description>
            <source url="https://businessdaily.example.net">Business Daily</source>
          </item>
        </channel></rss>"""

        class _MockResp:
            def __init__(self, status_code, text):
                self.status_code = status_code
                self.text = text

            def iter_content(self, chunk_size=16384):
                yield self.text.encode("utf-8")

            def close(self):
                pass

        ddg_calls = []

        def fake_urllib(query, limit):
            ddg_calls.append(query)
            return [], "DuckDuckGo endpoint returned challenge/rate-limit (HTTP 202)"

        def fake_requests_get(url, **kwargs):
            if "bing.com/news/search" in url:
                return _MockResp(200, bing_rss_xml)
            if "news.google.com/rss/search" in url:
                return _MockResp(200, gnews_rss_xml)
            return _MockResp(404, "")

        from unittest import mock
        with mock.patch.object(tool, "_search_urllib", side_effect=fake_urllib), \
             mock.patch("sales_agent.search.duckduckgo.requests.get", side_effect=fake_requests_get):
            res1 = tool.search_with_status("Retail India warehouse expansion", max_results=4)
            res2 = tool.search_with_status("E-commerce distributor growth", max_results=4)

        self.assertEqual(res1["status"], "SUCCESS")
        self.assertIn("bing_news_rss", res1["backend"])
        urls1 = [r["url"] for r in res1["results"]]
        self.assertIn("https://retail.example.org/allcargo-hub", urls1)
        self.assertTrue(any("news.google.com/rss/articles/CBMiTestArticle123" in u for u in urls1))
        # Second query skips DDG immediately during cooldown instead of re-burning timeout budget
        self.assertEqual(res2["status"], "SUCCESS")
        self.assertEqual(len(ddg_calls), 1)

    def test_bing_html_fallback_succeeds_over_script_challenge_markers_and_rejects_decoy(self):
        from sales_agent.search.duckduckgo import DuckDuckGoSearchTool

        tool = DuckDuckGoSearchTool()
        valid_bing_html = """
        <html><head><script>window.__challenge="verify you are human";</script></head>
        <body><ol id="b_results">
          <li class="b_algo">
            <h2><a href="https://deodap.in/">DeoDap Wholesale Shopping India</a></h2>
            <p>DeoDap manages pan-India wholesale distribution warehouses and retail fulfillment.</p>
          </li>
        </ol></body></html>"""

        poisoned_bing_html = """
        <html><body><ol id="b_results">
          <li class="b_algo">
            <h2><a href="https://www.zhihu.com/question/12345">Unrelated forum post</a></h2>
            <p>Unrelated content without query terms</p>
          </li>
        </ol></body></html>"""

        class _MockResp:
            def __init__(self, status_code, text):
                self.status_code = status_code
                self.text = text

            def iter_content(self, chunk_size=16384):
                yield self.text.encode("utf-8")

            def close(self):
                pass

        from unittest import mock
        with mock.patch.object(tool, "_search_urllib", return_value=([], "HTTP 202 challenge")), \
             mock.patch.object(tool, "_search_rss_fallback", return_value=([], "news_rss", None)), \
             mock.patch.object(tool, "_search_ddgs_isolated", return_value=([], None)):
            with mock.patch("sales_agent.search.duckduckgo.requests.get", return_value=_MockResp(200, valid_bing_html)):
                ok = tool.search_with_status("DeoDap wholesale India warehouse", max_results=3)
            self.assertEqual(ok["status"], "SUCCESS")
            self.assertEqual(ok["backend"], "bing_html")
            self.assertEqual(ok["results"][0]["url"], "https://deodap.in/")

        tool2 = DuckDuckGoSearchTool()
        with mock.patch.object(tool2, "_search_urllib", return_value=([], "HTTP 202 challenge")), \
             mock.patch.object(tool2, "_search_rss_fallback", return_value=([], "news_rss", None)), \
             mock.patch.object(tool2, "_search_ddgs_isolated", return_value=([], None)), \
             mock.patch("sales_agent.search.duckduckgo.requests.get", return_value=_MockResp(200, poisoned_bing_html)):
            bad = tool2.search_with_status("Meridian wholesale distributor warehouse India", max_results=3)
        self.assertNotEqual(bad["status"], "SUCCESS")

    def test_company_reference_lookup_strips_geo_and_rejects_org_noise(self):
        from sales_agent.search.duckduckgo import DuckDuckGoSearchTool

        tool = DuckDuckGoSearchTool()

        class _JsonResp:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload

            def json(self):
                return self._payload

        seen_cb_queries = []

        def fake_get(url, params=None, **kwargs):
            if "autocomplete.clearbit.com" in url:
                q = (params or {}).get("query", "")
                seen_cb_queries.append(q)
                if q == "Allcargo Logistics India":
                    return _JsonResp(200, [])
                if q == "Allcargo Logistics":
                    return _JsonResp(200, [{"name": "Allcargo Logistics", "domain": "allcargologistics.com"}])
                if q == "Amazon India":
                    return _JsonResp(200, [{"name": "Amazon-Indians.org", "domain": "amazon-indians.org"}])
                if q == "Amazon":
                    return _JsonResp(200, [{"name": "Amazon", "domain": "amazon.com"}])
            return _JsonResp(200, {"query": {"search": []}})

        from unittest import mock
        with mock.patch("sales_agent.search.duckduckgo.requests.get", side_effect=fake_get):
            res_ac, _ = tool._search_company_reference_lookup(
                "Allcargo Logistics India company overview official website products services -jobs", 5
            )
            res_amz, _ = tool._search_company_reference_lookup(
                "Amazon India company overview official website products services -jobs", 5
            )

        self.assertIn("Allcargo Logistics", seen_cb_queries)
        self.assertEqual(res_ac[0]["url"], "https://allcargologistics.com")
        self.assertEqual(res_amz[0]["url"], "https://amazon.com")

    def test_report_aggregator_listicle_domain_and_titlecase_headline_filtering(self):
        from sales_agent.search.product_intelligence import (
            extract_product_profile,
            extract_companies_from_evidence,
            is_market_report_or_directory_page,
            is_valid_company_candidate,
        )

        self.assertTrue(is_market_report_or_directory_page("https://www.ibef.org/industry/retail-india", "Retail Industry in India"))
        self.assertTrue(is_market_report_or_directory_page("https://www.inventiva.co.in/trends/top-10-best-dark-store/", "Top 10 Best Dark Store Companies"))
        self.assertFalse(is_valid_company_candidate("E-commerce Order Management Software"))
        self.assertFalse(is_valid_company_candidate("Inventory Tracking Platform"))

        profile = extract_product_profile({
            "product_name": "StockPilot AI",
            "target_industries": "Retail, Logistics",
            "target_geography": "India",
        })
        evidence = [
            {
                "title": "Retail Industry in India: Market Size - IBEF",
                "url": "https://www.ibef.org/industry/retail-india",
                "snippet": "IBEF sector overview report on Indian retail.",
            },
            {
                "title": "Top Warehouse Companies in India for E-commerce and Logistics",
                "url": "https://www.businessoutreach.in/top-warehouse-companies-in-india/",
                "snippet": "Top 10 providers include Best E-commerce Order Management Software and Mahindra Logistics.",
            },
            {
                "title": "Acme Distribution Expands Warehouse Network in Pune",
                "url": "https://www.moneycontrol.com/news/business/acme-distribution-expands.html",
                "snippet": "Acme Distribution announced a 50,000 sq ft fulfillment hub.",
            },
        ]
        cands = extract_companies_from_evidence(evidence, profile)
        names = {c["company_name"]: c for c in cands}
        self.assertNotIn("IBEF", names)
        self.assertNotIn("E-commerce Order Management Software", names)
        # A third-party listicle or news host may not NOMINATE a company identity.
        self.assertNotIn("Mahindra Logistics", names)
        self.assertNotIn("Acme Distribution", names)

        # The same company is still discovered, with its own domain (never the publisher's),
        # when the evidence is its own website.
        owned_evidence = [{
            "title": "Mahindra Logistics — Integrated Logistics Solutions",
            "url": "https://www.mahindralogistics.com/about",
            "snippet": "Mahindra Logistics provides integrated logistics and warehousing in India.",
        }]
        owned = {c["company_name"]: c for c in extract_companies_from_evidence(owned_evidence, profile)}
        self.assertIn("Mahindra Logistics", owned)
        self.assertEqual(owned["Mahindra Logistics"]["domain"], "mahindralogistics.com")
        self.assertTrue(owned["Mahindra Logistics"]["has_official_domain"])

    def test_nvidia_nim_disables_thinking_for_low_temp_and_retries_without_extra_payload(self):
        from sales_agent.llm.ollama_client import OllamaClient

        client = OllamaClient(provider="nvidia", nvidia_api_key="nvapi-test-token")
        captured_payloads = []

        class _FakeResp:
            def __init__(self, status_code, body):
                self.status_code = status_code
                self._body = body
                self.text = json.dumps(body)

            def json(self):
                return self._body

        calls = {"n": 0}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_payloads.append(dict(json or {}))
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeResp(400, {"error": {"message": "unsupported chat_template_kwargs"}})
            return _FakeResp(200, {"choices": [{"message": {"content": "{\"ok\": true}"}}]})

        from unittest import mock
        with mock.patch("sales_agent.llm.ollama_client.requests.post", side_effect=fake_post):
            out = client._generate_nvidia("Return JSON", temperature=0.1, max_tokens=200)

        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(len(captured_payloads), 2)
        self.assertEqual(captured_payloads[0].get("chat_template_kwargs"), {"enable_thinking": False})
        self.assertNotIn("chat_template_kwargs", captured_payloads[1])


class TestPhase1ProductSettingsIntegrity(unittest.TestCase):
    """Regression suite proving custom products (e.g. StockPilot AI) never inherit OutreachIQ defaults."""

    STOCKPILOT_SETTINGS = {
        "product_name": "StockPilot AI",
        "what_it_does": "Autonomous AI inventory forecasting, replenishment, and multi-warehouse demand planning platform.",
        "problems_solved": "Frequent stockouts, excess deadstock inventory, manual reorder spreadsheets, SKU demand swings",
        "value_proposition": "Cut stockouts by 45% and free working capital across warehouses and retail hubs.",
        "target_icp": "VP Supply Chain, Head of Operations, COO, Inventory Planning Manager at multi-warehouse retail and FMCG brands",
        "target_industries": "Retail, E-commerce, Wholesale, Distribution, FMCG, Consumer Goods, Logistics",
        "target_geography": "India",
    }

    CUSTOM_STOCKPILOT_FEATURES = [
        {
            "id": "feat_demand_forecast",
            "name": "SKU Demand Forecasting",
            "headline": "Predicts regional SKU demand across warehouses and prevents seasonal stockouts.",
            "description": "Forecasts SKU-level velocity using historical sell-through, seasonality, and supplier lead times.",
            "target_trigger": "Frequent stockouts and erratic seasonal demand",
            "pitch_angle": "Eliminating manual Excel reorder cycles across hubs",
        },
        {
            "id": "feat_auto_replenishment",
            "name": "Automated Reorder & Safety Stock",
            "headline": "Automates vendor PO triggers and safety stock buffers across distribution centers.",
            "description": "Computes optimal reorder points and safety stock buffers across multi-warehouse networks.",
            "target_trigger": "Excess deadstock tying up working capital",
            "pitch_angle": "Balancing warehouse stock levels automatically",
        },
    ]

    LEGACY_FORBIDDEN_NAMES = {
        "Autonomous RAG Market Recon",
        "1-Click Direct Email Dispatch",
        "Zero-Trust Pipeline State Machine",
        "Finite State Pipeline Governance",
        "Autonomous Cadence & Follow-Up Sequencer",
        "Multi-Touch Cadence Sequencer",
    }
    LEGACY_FORBIDDEN_IDS = {
        "feat_rag_recon",
        "feat_direct_email",
        "feat_crm_state_machine",
        "feat_pipeline_governance",
        "feat_cadence_sequencer",
    }
    LEGACY_FORBIDDEN_TOKENS = {
        "duckduckgo",
        "outreachiq",
        "gmail",
        "mailto",
        "smtp",
        "cadence",
        "sdr",
    }

    def test_a_stockpilot_does_not_inherit_or_retain_outreachiq_features(self):
        import sqlite3
        from sales_agent.db import Database, DEFAULT_PRODUCT_FEATURES
        from sales_agent.search.product_intelligence import extract_product_profile
        from sales_agent.search.discovery import CompanyDiscoveryEngine

        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(os.path.join(tmpdir, "phase1_a.db"))

            # Simulate legacy polluted DB state where StockPilot AI has OutreachIQ defaults + stale ID
            polluted_feats = [dict(f) for f in DEFAULT_PRODUCT_FEATURES]
            polluted_feats[2]["id"] = "feat_pipeline_governance"
            with sqlite3.connect(db.db_path) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("product_name", self.STOCKPILOT_SETTINGS["product_name"]),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("what_it_does", self.STOCKPILOT_SETTINGS["what_it_does"]),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("problems_solved", self.STOCKPILOT_SETTINGS["problems_solved"]),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("target_industries", self.STOCKPILOT_SETTINGS["target_industries"]),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("product_features", json.dumps(polluted_feats)),
                )
                conn.commit()

            loaded = db.get_product_settings()
            self.assertEqual(loaded["product_name"], "StockPilot AI")
            self.assertEqual(json.loads(loaded["product_features"]), [])

            # Also verify save_product_settings clears legacy features on custom switch without explicit product_features
            db.save_product_settings(dict(self.STOCKPILOT_SETTINGS))
            loaded_after_save = db.get_product_settings()
            self.assertEqual(json.loads(loaded_after_save["product_features"]), [])

            # Verify extract_product_profile strips any injected OutreachIQ features for StockPilot AI
            injected_settings = dict(self.STOCKPILOT_SETTINGS)
            injected_settings["product_features"] = polluted_feats
            profile = extract_product_profile(injected_settings)
            self.assertFalse(profile["is_default_product"])
            self.assertEqual(profile["product_features"], [])
            for feat in profile["main_features"]:
                title = feat.get("name", "") if isinstance(feat, dict) else str(feat)
                self.assertNotIn(title, self.LEGACY_FORBIDDEN_NAMES)
                self.assertNotIn("duckduckgo", title.lower())
                self.assertNotIn("gmail", title.lower())

            # Verify evaluate_feature_fit never falls back to OutreachIQ features for StockPilot AI
            engine = CompanyDiscoveryEngine()
            fit = engine.evaluate_feature_fit(
                company_data={
                    "company_name": "MetroMart Retail",
                    "industry": "Retail",
                    "company_overview": "Multi-warehouse grocery and FMCG chain scaling store replenishment in India.",
                },
                features=polluted_feats,
                product_profile=profile,
            )
            matched = fit.get("matched_feature") or {}
            self.assertNotIn(matched.get("name"), self.LEGACY_FORBIDDEN_NAMES)
            self.assertNotIn(matched.get("id"), self.LEGACY_FORBIDDEN_IDS)
            explanation_lower = f"{fit.get('relevance_reason', '')} {fit.get('recommended_hook', '')} {fit.get('explanation', '')}".lower()
            for tok in self.LEGACY_FORBIDDEN_TOKENS:
                self.assertNotIn(tok, explanation_lower)

            # Verify changing product_name to a third product does not silently retain StockPilot custom features
            db.save_product_settings({
                **self.STOCKPILOT_SETTINGS,
                "product_features": self.CUSTOM_STOCKPILOT_FEATURES,
            })
            self.assertEqual(len(json.loads(db.get_product_settings()["product_features"])), 2)
            db.save_product_settings({
                "product_name": "FreightPulse TMS",
                "what_it_does": "Cold-chain fleet telemetry and route optimization for pharma logistics.",
                "problems_solved": "Cold-chain temperature excursions and delayed carrier handoffs",
                "target_industries": "Logistics, Pharmaceuticals",
                "target_geography": "India",
            })
            renamed = db.get_product_settings()
            self.assertEqual(renamed["product_name"], "FreightPulse TMS")
            self.assertEqual(json.loads(renamed["product_features"]), [])

    def test_b_custom_features_preserved_even_with_mixed_defaults_and_ui_aligned(self):
        import json as _json
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from sales_agent.db import Database, DEFAULT_PRODUCT_FEATURES
        from sales_agent.search.product_intelligence import extract_product_profile, score_company_fit
        import sales_agent.web_ui as web_ui

        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(os.path.join(tmpdir, "phase1_b.db"))
            # Save mixed legacy + custom features; DB save and read must strip legacy and preserve custom
            mixed = [dict(DEFAULT_PRODUCT_FEATURES[0]), *self.CUSTOM_STOCKPILOT_FEATURES, dict(DEFAULT_PRODUCT_FEATURES[2])]
            db.save_product_settings({
                **self.STOCKPILOT_SETTINGS,
                "product_features": mixed,
            })
            loaded = db.get_product_settings()
            loaded_feats = _json.loads(loaded["product_features"])
            self.assertEqual([f["id"] for f in loaded_feats], ["feat_demand_forecast", "feat_auto_replenishment"])

            # Saving unrelated settings (same product, API key/metadata update without product_features) preserves custom features
            db.save_product_settings({
                "product_name": "StockPilot AI",
                "what_it_does": "Updated StockPilot AI demand planning & inventory optimization engine.",
                "nvidia_api_key": "nvapi-dummy-preserve-test",
            })
            reloaded = db.get_product_settings()
            reloaded_feats = _json.loads(reloaded["product_features"])
            self.assertEqual([f["id"] for f in reloaded_feats], ["feat_demand_forecast", "feat_auto_replenishment"])

            profile = extract_product_profile(loaded)
            self.assertEqual([f["id"] for f in profile["product_features"]], ["feat_demand_forecast", "feat_auto_replenishment"])
            scored = score_company_fit(
                company_data={
                    "company_name": "FreshBasket Distribution",
                    "industry": "FMCG Retail",
                    "company_overview": "Operating 18 fulfillment warehouses across India with rapid SKU replenishment challenges.",
                },
                features=loaded_feats,
                product_profile=profile,
            )
            self.assertIn(scored["matched_feature"]["id"], {"feat_demand_forecast", "feat_auto_replenishment"})

            # Verify Web UI API & HTML/JS alignment using ephemeral test HTTP server and mocked db
            orig_db = web_ui.db
            try:
                web_ui.db = db
                server = ThreadingHTTPServer(("127.0.0.1", 0), web_ui.AgentWebHandler)
                port = server.server_address[1]
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                try:
                    with opener.open(f"http://127.0.0.1:{port}/api/settings", timeout=5) as resp:
                        api_settings = _json.loads(resp.read().decode("utf-8"))
                    self.assertFalse(api_settings["is_default_product"])
                    self.assertEqual(
                        [f["id"] for f in api_settings["product_features"]],
                        ["feat_demand_forecast", "feat_auto_replenishment"],
                    )

                    # Verify HTML/JS canonical feature ID alignment & no minimum-1 card lock
                    with opener.open(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                        html_body = resp.read().decode("utf-8")
                    self.assertIn("DEFAULT_OUTREACHIQ_FEATURES", html_body)
                    js_default_start = html_body.index("const DEFAULT_OUTREACHIQ_FEATURES = [")
                    js_default_end = html_body.index("];", js_default_start)
                    js_default_block = html_body[js_default_start:js_default_end]
                    self.assertIn("feat_crm_state_machine", js_default_block)
                    self.assertNotIn("feat_pipeline_governance", js_default_block)
                    self.assertNotIn("At least one product feature is required", html_body)
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                web_ui.db = orig_db

    def test_c_empty_feature_lists_do_not_silently_load_defaults(self):
        from sales_agent.db import Database
        from sales_agent.search.product_intelligence import extract_product_profile, score_company_fit
        from sales_agent.search.discovery import CompanyDiscoveryEngine

        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(os.path.join(tmpdir, "phase1_c.db"))
            # Explicit empty feature list even when product_name is OutreachIQ
            db.save_product_settings({
                "product_name": "OutreachIQ",
                "what_it_does": "",
                "product_features": [],
            })
            loaded = db.get_product_settings()
            self.assertEqual(json.loads(loaded["product_features"]), [])

            profile_iq_empty = extract_product_profile({
                "product_name": "OutreachIQ",
                "what_it_does": "",
                "product_features": [],
            })
            self.assertEqual(profile_iq_empty["feature_fallback_mode"], "explicit_empty")
            self.assertEqual(profile_iq_empty["product_features"], [])
            self.assertEqual(profile_iq_empty["main_features"], [])

            profile_custom_empty = extract_product_profile({
                "product_name": "OutreachIQ",
                "what_it_does": "Minimal outbound workspace",
                "product_features": [],
            })
            self.assertFalse(profile_custom_empty["is_default_product"])
            self.assertEqual(profile_custom_empty["product_features"], [])
            self.assertEqual(profile_custom_empty["feature_fallback_mode"], "explicit_empty_synthesized")

            profile_stockpilot_empty = extract_product_profile({
                **self.STOCKPILOT_SETTINGS,
                "product_features": [],
            })
            self.assertEqual(profile_stockpilot_empty["feature_fallback_mode"], "explicit_empty_synthesized")
            self.assertEqual(profile_stockpilot_empty["product_features"], [])

            scored = score_company_fit(
                company_data={
                    "company_name": "Apex Retail",
                    "industry": "Retail",
                    "company_overview": "Retail chain managing multi-city stock and store replenishment.",
                    "product_name": "StockPilot AI",
                },
                features=[],
                product_profile=profile_stockpilot_empty,
            )
            self.assertNotIn(scored["matched_feature"].get("name"), self.LEGACY_FORBIDDEN_NAMES)
            self.assertNotIn(scored["matched_feature"].get("id"), self.LEGACY_FORBIDDEN_IDS)

            engine = CompanyDiscoveryEngine()
            fit_explicit = engine.evaluate_feature_fit(
                company_data={"company_name": "Apex Retail", "industry": "Retail", "company_overview": "Retail inventory operations."},
                features=[],
                product_profile=profile_stockpilot_empty,
            )
            self.assertNotIn(fit_explicit["matched_feature"].get("name"), self.LEGACY_FORBIDDEN_NAMES)
            self.assertNotIn(fit_explicit["matched_feature"].get("id"), self.LEGACY_FORBIDDEN_IDS)

            fit_none_custom = engine.evaluate_feature_fit(
                company_data={"company_name": "Apex Retail", "industry": "Retail", "company_overview": "Retail inventory operations."},
                features=None,
                product_profile=profile_stockpilot_empty,
            )
            self.assertNotIn(fit_none_custom["matched_feature"].get("name"), self.LEGACY_FORBIDDEN_NAMES)
            self.assertNotIn(fit_none_custom["matched_feature"].get("id"), self.LEGACY_FORBIDDEN_IDS)

            # Even without product_profile, explicit [] never injects OutreachIQ defaults
            fit_raw_empty = engine.evaluate_feature_fit(
                company_data={"company_name": "Apex Retail", "industry": "Retail", "company_overview": "Retail operations."},
                features=[],
                product_profile=None,
            )
            self.assertNotIn(fit_raw_empty["matched_feature"].get("name"), self.LEGACY_FORBIDDEN_NAMES)
            self.assertNotIn(fit_raw_empty["matched_feature"].get("id"), self.LEGACY_FORBIDDEN_IDS)

    def test_d_default_outreachiq_behavior_preserved(self):
        from sales_agent.db import Database, DEFAULT_PRODUCT_FEATURES
        from sales_agent.search.product_intelligence import extract_product_profile, score_company_fit
        from sales_agent.search.discovery import CompanyDiscoveryEngine

        with tempfile.TemporaryDirectory() as tmpdir:
            db = Database(os.path.join(tmpdir, "phase1_d.db"))
            defaults = db.get_product_settings()
            self.assertEqual(defaults["product_name"], "OutreachIQ")
            default_feats = json.loads(defaults["product_features"])
            self.assertEqual(len(default_feats), len(DEFAULT_PRODUCT_FEATURES))
            self.assertEqual(
                [f["id"] for f in default_feats],
                ["feat_rag_recon", "feat_direct_email", "feat_crm_state_machine", "feat_cadence_sequencer"],
            )

            profile = extract_product_profile({"product_name": "OutreachIQ", "what_it_does": ""})
            self.assertTrue(profile["is_default_product"])
            self.assertEqual(profile["feature_fallback_mode"], "outreachiq_defaults")
            self.assertEqual(len(profile["product_features"]), len(DEFAULT_PRODUCT_FEATURES))

            engine = CompanyDiscoveryEngine()
            fit = engine.evaluate_feature_fit(
                company_data={
                    "company_name": "CloudScale SaaS",
                    "industry": "B2B SaaS",
                    "company_overview": "Enterprise SaaS company scaling outbound SDR workflows and multi-touch email cadences.",
                },
                features=None,
                product_profile=profile,
            )
            self.assertIn(fit["matched_feature"].get("name"), {f["name"] for f in DEFAULT_PRODUCT_FEATURES})

            scored = score_company_fit(
                company_data={
                    "company_name": "CloudScale SaaS",
                    "industry": "B2B SaaS",
                    "company_overview": "Growing B2B SaaS sales team looking for CRM hygiene and automated outbound sequences.",
                },
                features=default_feats,
                product_profile=profile,
            )
            self.assertIn(scored["matched_feature"]["id"], {f["id"] for f in DEFAULT_PRODUCT_FEATURES})

    def test_e_stockpilot_keywords_and_industry_taxonomy_clean(self):
        from sales_agent.db import DEFAULT_PRODUCT_FEATURES
        from sales_agent.search.product_intelligence import extract_product_profile

        # Case 1: Full StockPilot settings contaminated with DEFAULT_PRODUCT_FEATURES
        profile = extract_product_profile({
            **self.STOCKPILOT_SETTINGS,
            "product_features": DEFAULT_PRODUCT_FEATURES,
        })
        self.assertFalse(profile["is_default_product"])
        self.assertNotIn("Sales, Revenue", profile["product_category"])
        joined_kw = " ".join(profile["problem_keywords"]).lower()
        for bad in self.LEGACY_FORBIDDEN_TOKENS:
            self.assertNotIn(bad, joined_kw)
        self.assertIn("stockout", joined_kw)

        # Case 2: StockPilot settings WITHOUT explicit target_industries -> taxonomy must infer Supply Chain/Inventory, never Sales/GTM
        minimal_stockpilot = {
            "product_name": "StockPilot AI",
            "what_it_does": "Autonomous inventory forecasting, replenishment, and warehouse optimization software.",
            "problems_solved": "Frequent stockouts, overstock, excess inventory, manual demand planning",
            "value_proposition": "Prevent stockouts and reduce holding costs across warehouses.",
            "target_icp": "VP Supply Chain, Head of Operations, Retail COO",
            "target_geography": "India",
            "product_features": DEFAULT_PRODUCT_FEATURES,
        }
        inferred = extract_product_profile(minimal_stockpilot)
        self.assertFalse(inferred["is_default_product"])
        self.assertNotIn("Sales, Revenue", inferred["product_category"])
        inferred_inds = " ".join(inferred["target_industries"]).lower()
        self.assertTrue(
            any(tok in inferred_inds for tok in ("retail", "supply", "logistics", "e-commerce", "fmcg", "wholesale")),
            f"Unexpected inferred industries for StockPilot AI: {inferred['target_industries']}",
        )
        inferred_kw = " ".join(inferred["problem_keywords"]).lower()
        for bad in self.LEGACY_FORBIDDEN_TOKENS:
            self.assertNotIn(bad, inferred_kw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
