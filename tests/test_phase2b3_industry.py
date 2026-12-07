"""Phase 2B.3 — universal industry qualification regression tests.

Audit finding B3: industry match must come from primary business evidence, never from news,
generic snippets or an unsourced LLM label; substring matching is gone; unknown industry goes
to manual review and only a mandatory confirmed mismatch rejects. Offline, product-neutral.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.product_intelligence import (
    INDUSTRY_MATCH,
    INDUSTRY_MISMATCH,
    INDUSTRY_UNKNOWN,
    _industry_phrase_in_text,
    evaluate_industry,
    extract_product_profile,
    industry_qualification_gate,
    score_company_fit,
)
from sales_agent.search.structured_company_discovery import _industry_matches

BASE_SETTINGS = {
    "product_name": "LedgerLoop",
    "what_it_does": "automated inventory reconciliation and replenishment planning for retailers",
    "problems_solved": "frequent stockouts, excess inventory, manual replenishment planning",
    "target_industries": "Retail",
    "target_geography": "India",
    "target_company_size": "10-500 employees",
    "target_buyer_roles": "COO",
    "min_fit_score": "60",
}


def _profile(industries: str = "Retail", mandatory: bool = False) -> Dict[str, Any]:
    settings = dict(BASE_SETTINGS)
    settings["target_industries"] = industries
    if mandatory:
        settings["industry_mandatory"] = "true"
    return extract_product_profile(settings)


def _evaluate(industries: str, company: Dict[str, Any], mandatory: bool = False) -> Dict[str, Any]:
    return evaluate_industry(company, _profile(industries, mandatory))


def _about(text: str, title: str = "About") -> Dict[str, Any]:
    return {"sources_retrieved": [{"url": "https://a.example/about", "title": title, "fetched_excerpt": text}]}


class TestIndustryMatchingCorrectness(unittest.TestCase):
    def test_exact_industry_match_from_profile_page(self):
        ev = _evaluate("Retail", _about("A grocery retail operator with 200 stores."))
        self.assertEqual(ev["status"], INDUSTRY_MATCH)
        self.assertTrue(ev["verified"])
        self.assertEqual(ev["evidence"][0]["source_type"], "company_profile")
        self.assertEqual(ev["evidence"][0]["source_url"], "https://a.example/about")

    def test_relevant_business_activity_match(self):
        ev = _evaluate("Retail", {
            "business_activities": ["Grocery retail stores and distribution warehouses"],
            "company_overview": "Chain operating grocery stores.",
        })
        self.assertEqual(ev["status"], INDUSTRY_MATCH)
        self.assertEqual(ev["evidence"][0]["source_type"], "business_activity")

    def test_news_only_industry_mention_is_unknown(self):
        ev = _evaluate("Retail", {
            "recent_announcements": [{
                "title": "Retail sector expansion",
                "url": "https://news.example/retail-expansion",
                "snippet": "Retail chains expand aggressively this quarter.",
            }],
            "company_overview": "The company operates warehouses.",
            "sources_retrieved": [{
                "url": "https://a.example/about",
                "title": "About",
                "fetched_excerpt": "The company operates 40 warehouses.",
            }],
        })
        self.assertEqual(ev["status"], INDUSTRY_UNKNOWN)
        self.assertEqual(industry_qualification_gate(ev)[0], "MANUAL_REVIEW")
        self.assertNotIn("INDUSTRY_MATCH", ev["status"])

    def test_unsupported_llm_industry_label_is_not_evidence(self):
        ev = _evaluate("Retail", {
            "industry": "Retail",
            "company_overview": "The company serves business customers.",
            "sources_retrieved": [{
                "url": "https://a.example/about",
                "title": "About",
                "fetched_excerpt": "The company serves business customers.",
            }],
        })
        self.assertEqual(ev["status"], INDUSTRY_UNKNOWN)

    def test_india_versus_indiamart(self):
        ev = _evaluate("India logistics", {
            "business_activities": ["IndiaMART seller directory listing"],
            "company_overview": "An IndiaMART seller directory listing.",
        })
        self.assertEqual(ev["status"], INDUSTRY_UNKNOWN)
        self.assertFalse(_industry_phrase_in_text("india", "indiamart seller directory"))
        self.assertFalse(_industry_matches(["IndiaMART"], "IndiaMART seller", ["india"]))

    def test_stock_versus_stockholm(self):
        ev = _evaluate("Stock analytics", {
            "business_activities": ["Stockholm office"],
            "company_overview": "Nordic office in Stockholm.",
        })
        self.assertEqual(ev["status"], INDUSTRY_UNKNOWN)
        self.assertFalse(_industry_phrase_in_text("stock", "stockholm office"))

    def test_foods_versus_seafoods(self):
        seafood = _evaluate("Foods", {
            "business_activities": ["Seafoods processing"],
            "company_overview": "Seafoods processing.",
        })
        packaged = _evaluate("Foods", {
            "business_activities": ["Packaged foods manufacturing"],
            "company_overview": "Packaged foods.",
        })
        self.assertEqual(seafood["status"], INDUSTRY_UNKNOWN)
        self.assertEqual(packaged["status"], INDUSTRY_MATCH)
        self.assertFalse(_industry_phrase_in_text("foods", "seafoods processing"))

    def test_unknown_industry_gets_no_match_points(self):
        ev = _evaluate("Retail", {
            "company_overview": "We serve customers worldwide.",
            "sources_retrieved": [{
                "url": "https://a.example/about",
                "title": "About",
                "fetched_excerpt": "We serve customers worldwide.",
            }],
        })
        self.assertEqual(ev["status"], INDUSTRY_UNKNOWN)
        self.assertEqual(ev["matched"], [])

    def test_no_baseline_points_without_configured_industries(self):
        bare_profile = {"explicit_industries": [], "target_industries": []}
        fit = score_company_fit(
            _about("A grocery retail operator."),
            [],
            product_profile=bare_profile,
        )
        self.assertEqual(fit["score_breakdown"]["industry_match"]["score"], 0)
        self.assertEqual(fit["industry_evaluation"]["status"], INDUSTRY_UNKNOWN)

    def test_structured_industry_matcher_keeps_token_boundaries(self):
        self.assertEqual(_industry_matches(["Retail"], "Consumer retail group", ["retail"]), "retail")
        self.assertIsNone(_industry_matches(["Stockholm"], "Stockholm office", ["stock"]))
        self.assertIsNone(_industry_matches(["Seafoods"], "Seafoods processing", ["foods"]))


class TestIndustryEvidenceAndPolicy(unittest.TestCase):
    def test_confirmed_mismatch_optional_versus_mandatory(self):
        company = {
            "industry": "Mining",
            "industry_evidence": "Wikidata P452 industry = 'Mining'",
            "company_overview": "A mining firm.",
        }
        optional = _evaluate("Retail", company)
        self.assertEqual(optional["status"], INDUSTRY_MISMATCH)
        self.assertEqual(industry_qualification_gate(optional)[0], "MANUAL_REVIEW")
        self.assertFalse(optional["mandatory"])

        mandatory = _evaluate("Retail", company, mandatory=True)
        self.assertEqual(mandatory["status"], INDUSTRY_MISMATCH)
        self.assertEqual(industry_qualification_gate(mandatory)[0], "REJECT")

    def test_primary_evidence_outranks_news_titles(self):
        company = {
            "sources_retrieved": [
                {"url": "https://news.example/x", "title": "Retail news", "fetched_excerpt": "Retail."},
                {"url": "https://a.example/about", "title": "About", "fetched_excerpt": "Grocery retail stores."},
            ],
        }
        ev = _evaluate("Retail", company)
        self.assertEqual(ev["status"], INDUSTRY_MATCH)
        self.assertEqual(ev["evidence"][0]["source_type"], "company_profile")
        self.assertEqual(ev["confidence"], 0.85)

    def test_different_profiles_same_company(self):
        company = _about("Grocery retail stores and distribution.")
        self.assertEqual(_evaluate("Retail", company)["status"], INDUSTRY_MATCH)
        self.assertEqual(_evaluate("Mining", company)["status"], INDUSTRY_UNKNOWN)

    def test_score_and_evidence_breakdown_consistency(self):
        profile = _profile("Retail")
        matched = score_company_fit(
            _about("Grocery retail stores and distribution."), [], product_profile=profile
        )
        unknown = score_company_fit(
            _about("We serve customers worldwide."), [], product_profile=profile
        )
        m = matched["score_breakdown"]["industry_match"]
        u = unknown["score_breakdown"]["industry_match"]
        self.assertEqual(m["score"], 20)
        self.assertEqual(m["max"], 20)
        self.assertEqual(m["status"], INDUSTRY_MATCH)
        self.assertTrue(m["evidence"])
        self.assertIn("source_type", m["evidence"][0])
        self.assertEqual(u["score"], 0)
        self.assertEqual(u["status"], INDUSTRY_UNKNOWN)
        self.assertLess(matched["company_fit_score"], 100)
        self.assertGreater(matched["company_fit_score"], unknown["company_fit_score"])


# ------------------------------------------------- policy consistency (both paths)


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


def _company(business_text: str, announcement: str = "") -> Dict[str, Any]:
    announcements = []
    if announcement:
        announcements.append({
            "title": announcement,
            "url": "https://metrosupply.in/news",
            "snippet": announcement,
            "evidence_type": "search_snippet",
        })
    return {
        "status": "OK",
        "company_name": "Metro Supply Co",
        "domain": "metrosupply.in",
        "website": "https://metrosupply.in",
        "domain_verified": True,
        "company_identity_verified": True,
        "org_verified": True,
        "industry": "Retail",
        "company_overview": business_text,
        "business_activities": [business_text],
        "recent_announcements": announcements,
        "potential_business_needs": ["prevent stockouts across stores"],
        "sources_retrieved": [
            {"url": "https://metrosupply.in/about", "title": "About", "fetched_excerpt": business_text},
            {"url": "https://metrosupply.in/news", "title": "News", "fetched_excerpt": "Store expansion update."},
        ],
        "source_provenance": {"fetched_webpages": 2, "live_search_snippets": 2},
        "prospects": [{
            "name": "Rohan Mehta",
            "designation": "COO",
            "verification_status": "VERIFIED",
            "source_url": "https://metrosupply.in/leadership",
            "source_title": "Leadership",
        }],
        "verified_facts": [{"fact": "Operates stores", "source_url": "https://metrosupply.in/about"}],
        "verification_status": "VERIFIED",
        "employee_count": 120,
        "employee_count_source": "wikidata:P1128",
        "employee_count_url": "https://www.wikidata.org/wiki/Q1",
    }


class TestIndustryPolicyConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _stub(self, business_text: str, announcement: str = ""):
        self.orch.db.save_product_settings(dict(BASE_SETTINGS))
        disc = _company(business_text, announcement)
        candidate = {
            "name": "Metro Supply Co",
            "company_name": "Metro Supply Co",
            "domain": "metrosupply.in",
            "website": "https://metrosupply.in",
            "category": "Retail",
            "industry": "Retail",
            "source_urls": ["https://metrosupply.in/about"],
            "supporting_evidence": [],
        }

        def fake_generate(**kwargs):
            self.orch.discovery_engine.last_match_diagnostics = {
                "status": "OK", "search_status": "SUCCESS", "errors": [],
            }
            return [candidate]

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = lambda *a, **k: copy.deepcopy(disc)

    def test_autonomous_and_matcher_agree_on_primary_industry_match(self):
        self._stub("Metro Supply Co operates grocery retail stores and distribution warehouses in Mumbai, India.")
        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "QUALIFIED", rows[0]["decision_reason"])

        matches = self.orch.match_companies_for_product(custom_companies=["Metro Supply Co"])
        self.assertEqual(matches[0]["qualification_status"], "QUALIFIED")

    def test_autonomous_and_matcher_agree_on_news_only_industry(self):
        self._stub(
            "Metro Supply Co operates 40 distribution depots in Mumbai, India.",
            announcement="Retail chain expansion accelerates",
        )
        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "MANUAL_REVIEW")
        self.assertIn("industry", rows[0]["decision_reason"].lower())

        matches = self.orch.match_companies_for_product(custom_companies=["Metro Supply Co"])
        self.assertEqual(matches[0]["qualification_status"], "MANUAL_REVIEW")

    def test_autonomous_and_matcher_agree_on_unknown_industry(self):
        self._stub("Metro Supply Co operates distribution facilities in Mumbai, India.")
        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "MANUAL_REVIEW")

        matches = self.orch.match_companies_for_product(custom_companies=["Metro Supply Co"])
        self.assertNotEqual(matches[0]["qualification_status"], "QUALIFIED")
        self.assertEqual(matches[0]["qualification_status"], "MANUAL_REVIEW")


if __name__ == "__main__":
    unittest.main()
