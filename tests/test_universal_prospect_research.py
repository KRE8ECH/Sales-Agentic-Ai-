"""
Parameterized regression tests for Universal Prospect Research & Outreach Quality.

Covers:
1. Universal identity parsing across varied formats and industries.
2. Dynamic company research across 6 industries (Tech, SaaS, Fintech,
   Manufacturing, Healthcare, and limited-info lesser-known business) with
   zero company-specific hardcoding.
3. Universal person verification (verified, company mismatch, outdated tenure,
   conflicting roles/sources, unverified/unknown).
4. Universal news verification (future-dated, stale, conflicting, snippet-only vs
   fetched article verification).
5. Email validation (VALID, INVALID, NOT_PROVIDED) and zero fake-email synthesis.
6. Outreach quality validation (neutral intro fallback, no truncated snippets,
   no broken grammar like "to Automates", no invented announcements).
7. Pre-approval safety gates preserving human-in-the-loop workflow.
8. Static guard confirming no company-specific special cases in core modules.
"""

import ast
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from sales_agent.agents.drafting_agent import DraftingAgent
from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.agents.research_agent import ResearchAgent
from sales_agent.commands import parse_user_command
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.search.discovery import (
    CompanyDiscoveryEngine,
    are_designations_conflicting,
    extract_role_from_text,
    normalize_role_family,
    score_source_authority,
)
from sales_agent.verification import (
    clean_complete_sentence,
    format_capability_clause,
    parse_prospect_identity,
    validate_email_address,
    validate_outreach_draft,
    verify_news_sources,
    verify_person_prospect,
)
from sales_agent.web_ui import AgentWebHandler


class _DummyOllama(OllamaClient):
    """Offline mock LLM client returning structured JSON or controlled drafts."""

    def __init__(self, forced_draft=None):
        super().__init__(base_url="http://localhost:11434", model="mock")
        self.forced_draft = forced_draft

    def check_health(self):
        return True

    def generate(self, prompt, system_prompt="", temperature=0.4, max_tokens=1024):
        if self.forced_draft is not None:
            return self.forced_draft
        if "STRUCTURED" in prompt or "JSON" in prompt.upper():
            return json.dumps({
                "overview": "Enterprise operational platform.",
                "use_case_fit": "Streamlines workflow automation.",
            })
        return "Hello,\n\nWe noticed your operational workflow initiatives.\n\nBest regards,"


class _MockSearchTool:
    """Deterministic search mock matching DuckDuckGoSearchTool return formats."""

    def __init__(self, query_handlers=None, status="SUCCESS"):
        self.query_handlers = query_handlers or {}
        self.status = status
        self.queries_seen = []

    def search(self, query, max_results=5):
        return self.search_with_status(query, max_results=max_results).get("results", [])

    def search_with_status(self, query, max_results=5):
        self.queries_seen.append(query)
        q_lower = (query or "").lower()
        for key, items in self.query_handlers.items():
            if key == "default":
                continue
            if key.lower() in q_lower:
                norm_items = [
                    {
                        "title": it.get("title", ""),
                        "url": it.get("url") or it.get("href", ""),
                        "snippet": it.get("snippet") or it.get("body", ""),
                    }
                    for it in items[:max_results]
                ]
                return {
                    "status": self.status,
                    "results": norm_items,
                    "error": "",
                }
        default = self.query_handlers.get("default", [])
        norm_default = [
            {
                "title": it.get("title", ""),
                "url": it.get("url") or it.get("href", ""),
                "snippet": it.get("snippet") or it.get("body", ""),
            }
            for it in default[:max_results]
        ]
        return {
            "status": "NO_RESULTS" if not norm_default and self.status == "SUCCESS" else self.status,
            "results": norm_default,
            "error": "" if self.status != "FAILED" else "mock failure",
        }

    def search_lead_context(self, name, company, role=""):
        queries = [
            f"{company} official website overview products services",
            f'"{name}" "{company}" leadership OR team OR biography'.strip(),
            f"{name} {company} {role}".strip(),
            f"{company} news announcements expansion hiring technology",
        ]
        aggregated = []
        seen_urls = set()
        for q in queries:
            for item in self.search(q, max_results=4):
                url = item.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    aggregated.append(item)
        return aggregated


class _MockPageFetcher:
    """Deterministic SafeWebFetcher + callable page_fetcher mock."""

    def __init__(self, pages=None):
        self.pages = pages or {}

    def __call__(self, url):
        res = self.fetch_page(url)
        return res.get("raw_html") or res.get("text") or ""

    def fetch_page(self, url):
        if url in self.pages:
            entry = self.pages[url]
            if isinstance(entry, dict):
                out = {
                    "fetch_status": entry.get("fetch_status", "SUCCESS"),
                    "url": url,
                    "final_url": entry.get("final_url", url),
                    "title": entry.get("title", ""),
                    "meta_description": entry.get("meta_description", ""),
                    "text": entry.get("text", ""),
                    "raw_html": entry.get("raw_html", ""),
                    "content_type": entry.get("content_type", "text/html"),
                    "retrieval_timestamp": "2026-06-15 12:00:00 UTC",
                    "error": entry.get("error"),
                }
                return out
            return {
                "fetch_status": "SUCCESS",
                "url": url,
                "final_url": url,
                "title": f"Page {url}",
                "meta_description": "",
                "text": str(entry),
                "raw_html": f"<html><head><title>Page {url}</title></head><body><p>{entry}</p></body></html>",
                "content_type": "text/html",
                "retrieval_timestamp": "2026-06-15 12:00:00 UTC",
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
            "retrieval_timestamp": "2026-06-15 12:00:00 UTC",
            "error": "Not found in mock",
        }


def _make_temp_orchestrator(forced_draft=None):
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    ollama = _DummyOllama(forced_draft=forced_draft)
    orch = OutreachOrchestrator(db=db, ollama=ollama)
    return tmp.name, db, orch


class TestUniversalIdentityParsingAndEmailValidation(unittest.TestCase):
    """Test universal parsing of arbitrary identities and strict email validation."""

    def test_parameterized_identity_parsing_across_formats(self):
        cases = [
            (
                "Jensen Huang, NVIDIA, CEO",
                {
                    "name": "Jensen Huang",
                    "company": "NVIDIA",
                    "role": "CEO",
                    "email": "",
                    "email_status": "NOT_PROVIDED",
                },
            ),
            (
                "Sarah Chen, LatticeFlow Cloud, VP of Engineering",
                {
                    "name": "Sarah Chen",
                    "company": "LatticeFlow Cloud",
                    "role": "VP of Engineering",
                    "email": "",
                    "email_status": "NOT_PROVIDED",
                },
            ),
            (
                "Alice Brown, Principal Financial Group, Director of Health Services, alice@pfg.com, Finance",
                {
                    "name": "Alice Brown",
                    "company": "Principal Financial Group",
                    "role": "Director of Health Services",
                    "email": "alice@pfg.com",
                    "email_status": "VALID",
                    "industry": "Finance",
                },
            ),
            (
                "John Miller, Acme, Inc., Chief Technology Officer",
                {
                    "name": "John Miller",
                    "company": "Acme, Inc.",
                    "role": "Chief Technology Officer",
                    "email_status": "NOT_PROVIDED",
                },
            ),
            (
                "Maya Lin | PayLedger Systems | Head of Risk | maya@payledger.io | Fintech",
                {
                    "name": "Maya Lin",
                    "company": "PayLedger Systems",
                    "role": "Head of Risk",
                    "email": "maya@payledger.io",
                    "email_status": "VALID",
                    "industry": "Fintech",
                },
            ),
            (
                "Name: Dr. Elena Rostova\nCompany: CareBridge Health\nRole: Chief Medical Officer\nEmail: elena@carebridge.org\nIndustry: Healthcare",
                {
                    "name": "Dr. Elena Rostova",
                    "company": "CareBridge Health",
                    "role": "Chief Medical Officer",
                    "email": "elena@carebridge.org",
                    "email_status": "VALID",
                    "industry": "Healthcare",
                },
            ),
            (
                "Satya Nadella at Microsoft, CEO",
                {
                    "name": "Satya Nadella",
                    "company": "Microsoft",
                    "role": "CEO",
                },
            ),
        ]

        for raw, expected in cases:
            with self.subTest(raw=raw):
                parsed = parse_prospect_identity(raw)
                self.assertTrue(parsed["parsed_ok"], msg=f"Failed to parse: {raw}")
                for key, val in expected.items():
                    self.assertEqual(parsed[key], val, msg=f"Mismatch for {key} in {raw}")
                if parsed["company"] and parsed["role"]:
                    self.assertNotEqual(parsed["company"], parsed["role"])
                    self.assertNotIn(parsed["role"].lower(), parsed["company"].lower())

    def test_email_validation_states(self):
        valid = validate_email_address("  alice@pfg.com  ")
        self.assertEqual(valid["status"], "VALID")
        self.assertTrue(valid["is_valid"])
        self.assertEqual(valid["email"], "alice@pfg.com")

        for bad in ["bad@.com", "not-an-email", "user@domain", "a b@test.com", "user@test..com"]:
            with self.subTest(bad=bad):
                res = validate_email_address(bad)
                self.assertEqual(res["status"], "INVALID")
                self.assertFalse(res["is_valid"])

        for missing in ["", None, "N/A", "none", "unknown"]:
            with self.subTest(missing=missing):
                res = validate_email_address(missing)
                self.assertEqual(res["status"], "NOT_PROVIDED")
                self.assertFalse(res["is_valid"])

    def test_command_parser_guards_greeting_commas_and_parses_structured_leads(self):
        greeting = parse_user_command("Hello, how does this sales pipeline work?")
        self.assertNotEqual(greeting.get("type"), "named_lead")

        lead_cmd = parse_user_command("Priya Nair, Apex Robotics, VP of Operations")
        self.assertEqual(lead_cmd.get("type"), "named_lead")
        self.assertEqual(lead_cmd.get("name"), "Priya Nair")
        self.assertEqual(lead_cmd.get("company"), "Apex Robotics")
        self.assertEqual(lead_cmd.get("role"), "VP of Operations")


class TestCrossIndustryDiscoveryAndScoring(unittest.TestCase):
    """Parameterized discovery, research, and fit scoring across 6 diverse industries."""

    def test_six_industries_research_and_fit_scoring(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        scenarios = [
            {
                "industry": "Technology",
                "name": "Aarav Patel",
                "company": "Vertex Semiconductor",
                "role": "VP of Silicon Engineering",
                "domain": "vertexsemi.example",
                "email": "aarav@vertexsemi.example",
                "overview": "Vertex Semiconductor builds high-throughput inference accelerators and developer SDKs for edge data centers.",
                "news": f"Published: {today}. Vertex Semiconductor expands automated validation engineering workflows across two fabrication facilities.",
                "expect_limited": False,
            },
            {
                "industry": "SaaS",
                "name": "Hannah Kim",
                "company": "FlowMetrics Cloud",
                "role": "Chief Revenue Officer",
                "domain": "flowmetrics.example",
                "email": "hannah@flowmetrics.example",
                "overview": "FlowMetrics Cloud delivers B2B SaaS revenue analytics and automated CRM intelligence for mid-market sales teams.",
                "news": f"Published: {today}. FlowMetrics Cloud launches automated pipeline operations suite for distributed account executives.",
                "expect_limited": False,
            },
            {
                "industry": "Fintech",
                "name": "Lucas Moreau",
                "company": "PayLedger Systems",
                "role": "Head of Risk",
                "domain": "payledger.example",
                "email": "lucas@payledger.example",
                "overview": "PayLedger Systems operates real-time cross-border treasury settlement and compliance automation APIs.",
                "news": f"Published: {today}. PayLedger Systems automates merchant onboarding workflows across European financial hubs.",
                "expect_limited": False,
            },
            {
                "industry": "Manufacturing",
                "name": "Ingrid Bauer",
                "company": "Apex Metalworks",
                "role": "Plant Director",
                "domain": "apexmetalworks.example",
                "email": "ingrid@apexmetalworks.example",
                "overview": "Apex Metalworks manufactures precision CNC aerospace assemblies and industrial robotics tooling.",
                "news": f"Published: {today}. Apex Metalworks invests in predictive quality inspection and procurement automation across three plants.",
                "expect_limited": False,
            },
            {
                "industry": "Healthcare",
                "name": "Dr. Samir Haddad",
                "company": "CareBridge Diagnostics",
                "role": "Chief Medical Officer",
                "domain": "carebridgedx.example",
                "email": "samir@carebridgedx.example",
                "overview": "CareBridge Diagnostics operates regional clinical pathology labs and patient triage coordination platforms.",
                "news": f"Published: {today}. CareBridge Diagnostics modernizes prior-authorization and laboratory turnaround operations.",
                "expect_limited": False,
            },
            {
                "industry": "Retail",
                "name": "Jordan Nobody",
                "company": "SmallTown Hardware Co.",
                "role": "Owner",
                "domain": "",
                "email": "",
                "overview": "",
                "news": "",
                "expect_limited": True,
            },
        ]

        product_settings = {
            "product_name": "AutoOps AI",
            "product_category": "B2B Workflow Automation",
            "what_it_does": "Automates manual operational coordination and intake workflows",
            "target_industries": "Technology, SaaS, Fintech, Manufacturing, Healthcare",
        }

        for sc in scenarios:
            with self.subTest(industry=sc["industry"], company=sc["company"]):
                tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
                tmp.close()
                try:
                    db = Database(tmp.name)
                    db.save_product_settings(product_settings)

                    if sc["expect_limited"]:
                        search_tool = _MockSearchTool(query_handlers={})
                        page_fetcher = _MockPageFetcher(pages={})
                    else:
                        about_url = f"https://{sc['domain']}/about"
                        team_url = f"https://{sc['domain']}/leadership"
                        news_url = f"https://reuters.com/{sc['domain']}-expansion"
                        pr_url = f"https://businesswire.com/{sc['domain']}-release"

                        search_tool = _MockSearchTool(
                            query_handlers={
                                "official website": [
                                    {
                                        "title": f"{sc['company']} - Official Site",
                                        "url": about_url,
                                        "snippet": sc["overview"],
                                    }
                                ],
                                "leadership": [
                                    {
                                        "title": f"Leadership Team | {sc['company']}",
                                        "url": team_url,
                                        "snippet": f"{sc['name']}, {sc['role']} at {sc['company']}.",
                                    }
                                ],
                                sc["name"]: [
                                    {
                                        "title": f"{sc['name']} - {sc['role']} | {sc['company']}",
                                        "url": team_url,
                                        "snippet": f"{sc['name']} serves as {sc['role']} at {sc['company']}.",
                                    }
                                ],
                                "news": [
                                    {
                                        "title": f"{sc['company']} Operations Expansion Update",
                                        "url": news_url,
                                        "snippet": sc["news"],
                                    },
                                    {
                                        "title": f"{sc['company']} Announces Workflow Initiative",
                                        "url": pr_url,
                                        "snippet": sc["news"],
                                    },
                                ],
                            }
                        )
                        page_fetcher = _MockPageFetcher(
                            pages={
                                about_url: {
                                    "fetch_status": "SUCCESS",
                                    "title": f"{sc['company']} Overview & Products",
                                    "text": (
                                        f"Published: {today}. {sc['overview']} "
                                        f"Our engineering, operations, sales, and compliance teams serve enterprise customers in {sc['industry']}."
                                    ),
                                },
                                team_url: {
                                    "fetch_status": "SUCCESS",
                                    "title": f"{sc['company']} Leadership",
                                    "text": f"Published: {today}. Executive Team: {sc['name']} is {sc['role']} at {sc['company']}.",
                                },
                                news_url: {
                                    "fetch_status": "SUCCESS",
                                    "title": f"{sc['company']} Operations Expansion Update",
                                    "text": sc["news"],
                                },
                                pr_url: {
                                    "fetch_status": "SUCCESS",
                                    "title": f"{sc['company']} Announces Workflow Initiative",
                                    "text": sc["news"],
                                },
                            }
                        )

                    ollama = _DummyOllama()
                    lead_id = db.create_lead(
                        name=sc["name"],
                        company=sc["company"],
                        role=sc["role"],
                        email=sc["email"],
                        industry=sc["industry"],
                    )
                    research = ResearchAgent(
                        ollama=ollama,
                        db=db,
                        search_tool=search_tool,
                        web_fetcher=page_fetcher,
                    )
                    dossier = research.research_lead(lead_id)

                    self.assertEqual(dossier["company_name"], sc["company"])
                    if sc["expect_limited"]:
                        self.assertEqual(dossier["verified_facts"], [])
                        self.assertEqual(dossier["role_priorities"], ["UNKNOWN / UNVERIFIED"])
                        self.assertFalse(dossier["person_verification"]["person_verified"])
                    else:
                        self.assertEqual(dossier["domain"], sc["domain"])
                        self.assertTrue(dossier["website"].startswith("https://"))
                        self.assertTrue(dossier["person_verification"]["person_verified"])
                        self.assertTrue(dossier["person_verification"]["company_match"])
                        self.assertGreater(len(dossier["verified_facts"]), 0)
                        fit = dossier.get("feature_fit") or {}
                        self.assertIsInstance(fit.get("fit_score"), (int, float))
                        self.assertGreater(fit.get("fit_score", 0), 0)
                        self.assertTrue(fit.get("explanation"))
                        self.assertGreaterEqual(len(fit.get("score_breakdown", {})), 4)
                        self.assertGreater(len(dossier.get("relevant_departments", [])), 0)

                    engine = CompanyDiscoveryEngine(
                        ollama=ollama,
                        search_tool=search_tool,
                        page_fetcher=page_fetcher,
                        web_fetcher=page_fetcher,
                    )
                    disc = engine.discover(sc["company"], my_product_settings=product_settings, mode="live")
                    if not sc["expect_limited"]:
                        self.assertEqual(disc["company_name"], sc["company"])
                        disc_fit = disc.get("feature_fit") or {}
                        self.assertTrue(disc_fit.get("score_breakdown") or disc.get("supporting_evidence"))
                finally:
                    if os.path.exists(tmp.name):
                        os.unlink(tmp.name)


class TestUniversalPersonAndNewsVerification(unittest.TestCase):
    """Test mismatch detection, outdated roles, conflicts, and strict news verification."""

    def _run_person_verify(self, name, company, role, sources):
        return verify_person_prospect(
            name=name,
            company=company,
            claimed_role=role,
            sources=sources,
            extract_role_fn=extract_role_from_text,
            normalize_role_fn=normalize_role_family,
            are_conflicting_fn=are_designations_conflicting,
            score_authority_fn=score_source_authority,
        )

    def test_company_mismatch_detected(self):
        sources = [
            {
                "url": "https://othercorp.example/leadership",
                "title": "OtherCorp Leadership Team",
                "fetched_text": "Jordan Ellis is Chief Executive Officer at OtherCorp Inc.",
                "snippet": "Jordan Ellis serves as CEO of OtherCorp Inc.",
                "fetch_status": "SUCCESS",
                "published_date": "2025-11-01",
            }
        ]
        res = self._run_person_verify("Jordan Ellis", "TargetWave Systems", "CEO", sources)
        self.assertFalse(res["person_verified"])
        self.assertFalse(res["company_match"])
        self.assertEqual(res["status"], "COMPANY_MISMATCH")

    def test_outdated_employment_detected(self):
        sources = [
            {
                "url": "https://northstar.example/team",
                "title": "Northstar Robotics Alumni & Board",
                "fetched_text": "Taylor Brooks is Former CEO of Northstar Robotics, having stepped down in 2022.",
                "snippet": "Former CEO of Northstar Robotics.",
                "fetch_status": "SUCCESS",
                "published_date": "2024-06-15",
            }
        ]
        res = self._run_person_verify("Taylor Brooks", "Northstar Robotics", "CEO", sources)
        self.assertFalse(res["person_verified"])
        self.assertEqual(res["status"], "OUTDATED_EMPLOYMENT")

    def test_conflicting_role_claims_flagged(self):
        sources = [
            {
                "url": "https://reuters.com/cobalt-cfo",
                "title": "Cobalt Health CFO Appointment",
                "fetched_text": "Morgan Hayes is Chief Financial Officer at Cobalt Health.",
                "snippet": "Morgan Hayes serves as CFO at Cobalt Health.",
                "fetch_status": "SUCCESS",
                "published_date": "2025-10-01",
            }
        ]
        res = self._run_person_verify("Morgan Hayes", "Cobalt Health", "CTO", sources)
        self.assertFalse(res["role_match"])
        self.assertEqual(res["status"], "ROLE_CONFLICT")

    def test_unknown_unverified_when_missing_evidence(self):
        res = self._run_person_verify("Unknown Person", "Unknown Company", "Director", [])
        self.assertFalse(res["person_verified"])
        self.assertIn(res["status"], ("UNKNOWN", "UNVERIFIED"))

    def test_news_verification_filters_future_stale_conflicting_and_snippet_only(self):
        ref_date = datetime(2026, 6, 15, tzinfo=timezone.utc).date()
        items = [
            {
                "title": "Future Expansion Announcement",
                "url": "https://reuters.com/future-item",
                "snippet": "Company plans factory opening.",
                "fetched_text": "Published: 2028-09-01. Acme Dynamics opened 50 factories worldwide.",
                "fetch_status": "SUCCESS",
                "published_date": "2028-09-01",
            },
            {
                "title": "Old 2019 Press Note",
                "url": "https://businesswire.com/old-item",
                "snippet": "Acme Dynamics upgraded warehouse software.",
                "fetched_text": "Published: 2019-03-10. Acme Dynamics upgraded warehouse software.",
                "fetch_status": "SUCCESS",
                "published_date": "2019-03-10",
            },
            {
                "title": "Snippet Only Search Hit",
                "url": "https://exampleblog.net/snippet-only",
                "snippet": "Acme Dynamics might expand into Asia next year...",
                "fetched_text": "",
                "fetch_status": "FAILED",
                "published_date": "2026-05-01",
            },
            {
                "title": "Acme Dynamics Expands Automation",
                "url": "https://reuters.com/acme-expands",
                "snippet": "Acme Dynamics expands automation.",
                "fetched_text": "Published: 2026-05-10. Acme Dynamics announced an expansion with automated assembly operations in Ohio.",
                "fetch_status": "SUCCESS",
                "published_date": "2026-05-10",
            },
            {
                "title": "Acme Dynamics Shuttering Concerns",
                "url": "https://apnews.com/acme-halted",
                "snippet": "Acme Dynamics bankruptcy filings.",
                "fetched_text": "Published: 2026-05-11. Reports indicate Acme Dynamics entered insolvency and is shutting down units.",
                "fetch_status": "SUCCESS",
                "published_date": "2026-05-11",
            },
        ]

        checked = verify_news_sources(items, company="Acme Dynamics", reference_date=ref_date)
        self.assertTrue(checked["has_future_dated_news"])
        self.assertTrue(checked["has_stale_news"])
        self.assertTrue(checked["has_conflicting_news"])

        for item in checked["verified_facts"]:
            self.assertNotIn(
                item.get("verification_tier"),
                ("SNIPPET_ONLY_UNVERIFIED", "FUTURE_DATED", "STALE", "CONFLICTING"),
            )

        snippet_items = [
            i for i in checked["unverified_items"]
            if i.get("url") == "https://exampleblog.net/snippet-only"
        ]
        self.assertEqual(len(snippet_items), 1)
        self.assertFalse(snippet_items[0].get("is_verified_fact", False))
        self.assertEqual(snippet_items[0].get("verification_tier"), "SNIPPET_ONLY_UNVERIFIED")

        clean_items = [
            {
                "title": "HarborGrid Launches Smart Metering",
                "url": "https://reuters.com/harborgrid-smart",
                "snippet": "HarborGrid deploys smart metering.",
                "fetched_text": "Published: 2026-05-20. HarborGrid Corp launched utility smart metering analytics across 12 municipalities.",
                "fetch_status": "SUCCESS",
                "published_date": "2026-05-20",
            },
            {
                "title": "HarborGrid Utility Rollout",
                "url": "https://bloomberg.com/harborgrid-rollout",
                "snippet": "HarborGrid utility rollout.",
                "fetched_text": "Published: 2026-05-21. HarborGrid Corp deployed its grid monitoring platform in 12 municipal utilities.",
                "fetch_status": "SUCCESS",
                "published_date": "2026-05-21",
            },
        ]
        clean_res = verify_news_sources(clean_items, company="HarborGrid Corp", reference_date=ref_date)
        self.assertEqual(len(clean_res["verified_facts"]), 2)
        self.assertEqual(clean_res["independent_verified_domains"], 2)
        self.assertTrue(all(f["is_verified_fact"] for f in clean_res["verified_facts"]))


class TestEmailSynthesisRemovalAndOutreachQuality(unittest.TestCase):
    """Ensure zero synthetic @company.com emails and strict drafting quality checks."""

    def test_no_fake_email_synthesis_in_orchestrator_or_web_api(self):
        db_path, db, orch = _make_temp_orchestrator()
        try:
            mock_search = _MockSearchTool(query_handlers={})
            orch.researcher.search_tool = mock_search
            orch.researcher.web_fetcher = _MockPageFetcher()

            # 1. Orchestrator onboarding with missing email must NOT invent an email
            res = orch.onboard_and_launch_lead(
                name="Claire Bennett",
                company="BluePeak Logistics",
                role="VP Operations",
                email="",
                industry="Logistics",
            )
            lead = db.get_lead(res["lead_id"])
            self.assertEqual(lead["email"], "")
            self.assertNotIn("@bluepeak", (lead["email"] or "").lower())
            self.assertEqual(res["email_validation"]["status"], "NOT_PROVIDED")

            # 2. Prospect selection without explicit email must NOT invent one
            sel = orch.select_and_launch_prospect(
                company="Nordic Solar",
                prospect_name="Erik Lind",
                designation="CTO",
                industry="Energy",
                email="",
            )
            sel_lead = db.get_lead(sel["lead_id"])
            self.assertEqual(sel_lead["email"], "")

            # 3. Updating email rejects malformed addresses without autocorrection
            with self.assertRaises(ValueError):
                orch.update_lead_email(sel["lead_id"], "invalid-email@")

            # 4. Web UI /api/leads & /api/lead-email enforce no invention and strict validation
            handler = AgentWebHandler.__new__(AgentWebHandler)
            with patch("sales_agent.web_ui.orchestrator", orch), patch(
                "sales_agent.web_ui.db", db
            ):
                payload = json.dumps({
                    "name": "Nora Walsh",
                    "company": "GreenLeaf Foods",
                    "role": "Operations Lead",
                }).encode("utf-8")
                captured = {}

                def fake_json_resp(data, status=200):
                    captured["status"] = status
                    captured["data"] = data

                handler.send_json = fake_json_resp
                handler.headers = {"Content-Length": str(len(payload))}
                handler.rfile = BytesIO(payload)
                handler.path = "/api/leads"
                handler.do_POST()

                self.assertEqual(captured["status"], 200)
                created_lead = db.get_lead(captured["data"]["lead_id"])
                self.assertEqual(created_lead["email"], "")

                bad_payload = json.dumps({
                    "lead_id": created_lead["id"],
                    "email": "bad@.com",
                }).encode("utf-8")
                handler.headers = {"Content-Length": str(len(bad_payload))}
                handler.rfile = BytesIO(bad_payload)
                handler.path = "/api/lead-email"
                handler.do_POST()
                self.assertEqual(captured["status"], 400)
                self.assertEqual(db.get_lead(created_lead["id"])["email"], "")
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_drafting_quality_neutral_fallback_and_bad_llm_rejection(self):
        clause = format_capability_clause("Automates manual B2B sales research & approvals")
        self.assertTrue(clause.startswith("automate"), msg=f"Unexpected clause: {clause}")
        self.assertNotIn("to Automates", f"to {clause}")

        self.assertEqual(clean_complete_sentence("Incomplete truncated snippet..."), "")
        clean = clean_complete_sentence("First complete sentence works well. Second cut off...")
        self.assertEqual(clean, "First complete sentence works well.")

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            db = Database(tmp.name)
            db.save_product_settings({
                "product_name": "OpsPulse",
                "what_it_does": "Automates production floor scheduling",
                "company_name": "OpsPulse Inc.",
                "sender_name": "Taylor",
            })
            lead_id = db.create_lead(
                name="Alex Rivera",
                company="Redwood Plastics",
                role="Plant Manager",
                email="alex@redwood.example",
                industry="Manufacturing",
            )
            dossier = {
                "company": "Redwood Plastics",
                "industry": "Manufacturing",
                "verified_facts": [],
                "unverified_claims": ["Redwood Plastics might open..."],
                "recent_news": ["Snippet..."],
                "person_verification": {"status": "UNVERIFIED", "person_verified": False},
            }
            db.save_research_dossier(lead_id, dossier)

            bad_llm = _DummyOllama(
                forced_draft=(
                    '{"subject": "Quick question", '
                    '"content": "Hi Alex, we help teams to Automates workflows and saw NOT FOUND in snippet..."}'
                )
            )
            drafter = DraftingAgent(ollama=bad_llm, db=db)
            draft = drafter.draft_touch(lead_id, touch_number=1)
            body = draft["content"]
            self.assertNotIn("...", body)
            self.assertNotIn("NOT FOUND", body)
            self.assertNotIn("to Automates", body)
            self.assertIn("Redwood Plastics", body)

            lead = db.get_lead(lead_id)
            check = validate_outreach_draft(draft["subject"], body, lead, dossier, db.get_product_settings())
            self.assertTrue(check["is_valid"], msg=f"Draft failed validation: {check}")
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


class TestApprovalSafetyGateAndWorkflowPreservation(unittest.TestCase):
    """Test pre-approval validation blocks critical issues while preserving HITL approval."""

    def test_approval_gate_blocks_critical_failures_and_allows_valid_touch(self):
        db_path, db, orch = _make_temp_orchestrator()
        try:
            orch.researcher.search_tool = _MockSearchTool(query_handlers={})
            orch.researcher.web_fetcher = _MockPageFetcher()

            # Case A: Missing email must block approval
            res = orch.onboard_and_launch_lead(
                name="Samir Nair",
                company="ClearPath Medical",
                role="Director of Operations",
                email="",
                industry="Healthcare",
            )
            touch_id = res["first_touch"]["touch_id"]
            with self.assertRaises(ValueError):
                orch.approve_and_send(touch_id)
            touch_row = db.get_touch(touch_id)
            self.assertEqual(touch_row["status"], "AWAITING_APPROVAL")

            # Case B: Company mismatch in dossier must block approval even with valid email
            orch.update_lead_email(res["lead_id"], "samir@clearpath.example")
            db.save_research_dossier(
                res["lead_id"],
                {
                    "company": "ClearPath Medical",
                    "person_verification": {
                        "status": "COMPANY_MISMATCH",
                        "person_verified": False,
                        "company_match": False,
                        "found_company": "OtherMed Corp",
                    },
                    "verified_facts": [],
                },
            )
            val_mismatch = orch.validate_touch_approval(touch_id)
            self.assertFalse(val_mismatch["approved_to_send"])
            self.assertEqual(val_mismatch["status"], "BLOCKED")
            with self.assertRaises(ValueError):
                orch.approve_and_send(touch_id)
            self.assertEqual(db.get_touch(touch_id)["status"], "AWAITING_APPROVAL")

            # Case C: Invalid draft quality blocks approval
            db.save_research_dossier(
                res["lead_id"],
                {
                    "company": "ClearPath Medical",
                    "person_verification": {
                        "status": "VERIFIED",
                        "person_verified": True,
                        "company_match": True,
                        "employment_status": "CURRENT",
                        "verified_role": "Director of Operations",
                    },
                    "verified_facts": [
                        {
                            "statement": "ClearPath Medical operates regional diagnostic clinics.",
                            "verification_tier": "VERIFIED_ARTICLE",
                            "is_verified_fact": True,
                        }
                    ],
                },
            )
            bad_touch_id = db.save_touch(
                res["lead_id"],
                touch_number=1,
                channel="email",
                subject="ClearPath Medical intro",
                content="Hi Samir, we help teams to Automates clinic intake based on snippet...",
                evidence="",
            )
            val_bad_draft = orch.validate_touch_approval(bad_touch_id)
            self.assertFalse(val_bad_draft["approved_to_send"])
            with self.assertRaises(ValueError):
                orch.approve_and_send(bad_touch_id)
            self.assertEqual(db.get_touch(bad_touch_id)["status"], "AWAITING_APPROVAL")

            # Case D: Fix draft cleanly -> PASS & HITL approve succeeds cleanly
            good_touch_id = db.save_touch(
                res["lead_id"],
                touch_number=1,
                channel="email",
                subject="ClearPath Medical operational workflow",
                content="Hi Samir,\n\nI am reaching out because our platform helps healthcare teams automate intake coordination across regional clinics.\n\nWould you be open to a brief introductory call next week?\n\nBest regards,",
                evidence="ClearPath Medical operates regional diagnostic clinics.",
            )
            val_pass = orch.validate_touch_approval(good_touch_id)
            self.assertTrue(val_pass["approved_to_send"], msg=f"Unexpected block: {val_pass}")
            approved = orch.approve_and_send(good_touch_id)
            self.assertEqual(approved["status"], "SENT")
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)


class TestNoHardcodedCompanySpecialCases(unittest.TestCase):
    """Static check ensuring core modules contain no hardcoded company special cases in code literals."""

    def test_no_hardcoded_companies_in_core_modules(self):
        forbidden_tokens = [
            "jensen huang",
            "sundar pichai",
            "salil parekh",
            "satya nadella",
            "abc.xyz",
            "infosys",
        ]
        target_files = [
            "sales_agent/verification.py",
            "sales_agent/commands.py",
            "sales_agent/agents/research_agent.py",
            "sales_agent/agents/drafting_agent.py",
            "sales_agent/agents/orchestrator.py",
        ]
        repo_root = Path(__file__).resolve().parents[1]
        for rel in target_files:
            source = (repo_root / rel).read_text(encoding="utf-8")
            tree = ast.parse(source)
            # Extract string literals ignoring module/function docstrings
            doc_ids = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                        doc_ids.add(id(node.body[0].value))
            code_strings = [
                str(node.value).lower()
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids
            ]
            joined = "\n".join(code_strings)
            for tok in forbidden_tokens:
                self.assertNotIn(
                    tok,
                    joined,
                    msg=f"Found forbidden company-specific string literal '{tok}' in {rel}",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
