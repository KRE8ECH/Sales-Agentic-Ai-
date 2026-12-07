"""Phase 2B.2 — universal geography matching regression tests.

Covers audit finding B2: alias-aware, full-phrase geography matching with sourced evidence,
GEO_MATCH / GEO_MISMATCH / GEO_UNKNOWN, and identical policy in the autonomous orchestrator
and the interactive matcher. Offline only, product-neutral fixtures.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.product_intelligence import (
    GEO_MATCH,
    GEO_MISMATCH,
    GEO_UNKNOWN,
    canonical_country_names,
    evaluate_geography,
    extract_product_profile,
    geography_qualification_gate,
    score_company_fit,
)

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


def _profile(geography: str = "India", mandatory: bool = False) -> Dict[str, Any]:
    settings = dict(BASE_SETTINGS)
    settings["target_geography"] = geography
    if mandatory:
        settings["geography_mandatory"] = "true"
    return extract_product_profile(settings)


def _company(url: str, excerpt: str, title: str = "About") -> Dict[str, Any]:
    return {"sources_retrieved": [{"url": url, "title": title, "fetched_excerpt": excerpt}]}


def _status(geography: str, company: Dict[str, Any], mandatory: bool = False) -> Dict[str, Any]:
    return evaluate_geography(company, _profile(geography, mandatory))


class TestGeographyAliases(unittest.TestCase):
    def test_india_and_indian_operations(self):
        india = _status("India", _company("https://a.example/about", "Headquartered in Mumbai, India."))
        indian = _status("India", _company("https://a.example/about", "An Indian retail operator."))
        bharat = _status("Bharat", _company("https://a.example/about", "Headquartered in Bharat."))
        for ev in (india, indian, bharat):
            self.assertEqual(ev["status"], GEO_MATCH, ev["reason"])

    def test_united_states_aliases(self):
        for configured in ("US", "USA", "U.S.", "U.S.A.", "United States", "United States of America"):
            ev = _status(configured, _company("https://a.example/about", "Based in Austin, United States."))
            self.assertEqual(ev["status"], GEO_MATCH, configured)

    def test_uk_and_uae_aliases(self):
        uk = _status("UK", _company("https://a.example/about", "Offices in London, Great Britain."))
        uae = _status("UAE", _company("https://a.example/about", "Headquarters in Dubai, United Arab Emirates."))
        self.assertEqual(uk["status"], GEO_MATCH)
        self.assertEqual(uae["status"], GEO_MATCH)

    def test_canonical_country_resolution(self):
        self.assertEqual(canonical_country_names("Bharat"), ["india"])
        self.assertEqual(canonical_country_names("U.S.A."), ["united states"])
        self.assertEqual(canonical_country_names("contact us"), [])
        self.assertEqual(canonical_country_names("north"), [])


class TestGeographyFalsePositives(unittest.TestCase):
    def test_us_configured_does_not_match_contact_us(self):
        ev = _status(
            "US",
            {
                "sources_retrieved": [{
                    "url": "https://a.example/about",
                    "title": "Contact us",
                    "fetched_excerpt": "Contact us for a demo. Our team is global.",
                }]
            },
        )
        self.assertEqual(ev["status"], GEO_UNKNOWN, ev["reason"])
        self.assertEqual(geography_qualification_gate(ev)[0], "MANUAL_REVIEW")

    def test_north_america_needs_full_phrase(self):
        north_only = _status(
            "North America", _company("https://a.example/about", "Expanding north of the city.")
        )
        full = _status(
            "North America", _company("https://a.example/about", "Operations across North America.")
        )
        via_country = _status(
            "North America", _company("https://a.example/about", "Based in the United States.")
        )
        self.assertEqual(north_only["status"], GEO_UNKNOWN)
        self.assertEqual(full["status"], GEO_MATCH)
        self.assertEqual(via_country["status"], GEO_MATCH)

    def test_token_of_configured_country_does_not_match_substring(self):
        ev = _status("India", _company("https://a.example/about", "Listed on IndiaMART and Indiana directories."))
        self.assertEqual(ev["status"], GEO_UNKNOWN, "substring hosts/words are not locations")


class TestGeographyScopeAndEvidence(unittest.TestCase):
    def test_exact_subnational_scope(self):
        ev = _status("Texas", _company("https://a.example/about", "Depots in Dallas, Texas."))
        self.assertEqual(ev["status"], GEO_MATCH)
        self.assertEqual(ev["confidence"], 0.85)

    def test_unknown_location_is_unknown(self):
        ev = _status("India", _company("https://a.example/about", "We serve customers worldwide."))
        self.assertEqual(ev["status"], GEO_UNKNOWN)
        self.assertEqual(geography_qualification_gate(ev)[0], "MANUAL_REVIEW")
        self.assertGreaterEqual(len(ev["evidence"]), 0)

    def test_verified_mismatch_and_mandatory_policy(self):
        company = _company("https://a.example/about", "Headquartered in Berlin, Germany.")
        optional = _status("India", company)
        self.assertEqual(optional["status"], GEO_MISMATCH)
        self.assertEqual(geography_qualification_gate(optional)[0], "MANUAL_REVIEW")
        self.assertFalse(optional["mandatory"])

        mandatory = _status("India", company, mandatory=True)
        self.assertEqual(mandatory["status"], GEO_MISMATCH)
        self.assertEqual(geography_qualification_gate(mandatory)[0], "REJECT")

    def test_news_only_mention_is_weak_unverified_match(self):
        ev = _status(
            "India",
            _company("https://news.example/news/expansion", "Retailer expands in India.", title="Retail news"),
        )
        self.assertEqual(ev["status"], GEO_MATCH)
        self.assertFalse(ev["verified"], "incidental news is not verified company location")
        self.assertLessEqual(ev["confidence"], 0.4)

    def test_search_snippet_evidence_is_sourced_but_weak(self):
        ev = _status(
            "Texas",
            {
                "recent_announcements": [{
                    "title": "LoneStar expands Texas depots",
                    "url": "https://news.example/lonestar",
                    "snippet": "LoneStar operates cold-chain depots across Texas.",
                    "evidence_type": "search_snippet",
                }]
            },
        )
        self.assertEqual(ev["status"], GEO_MATCH)
        self.assertFalse(ev["verified"])
        self.assertEqual(ev["evidence"][0]["source_type"], "search_snippet")
        self.assertEqual(ev["evidence"][0]["source_url"], "https://news.example/lonestar")

    def test_company_profile_evidence_outranks_news(self):
        company = {
            "sources_retrieved": [
                {"url": "https://news.example/news/x", "title": "News", "fetched_excerpt": "Expands in India."},
                {"url": "https://a.example/about", "title": "About", "fetched_excerpt": "Mumbai, India HQ."},
            ]
        }
        ev = _status("India", company)
        self.assertEqual(ev["status"], GEO_MATCH)
        self.assertTrue(ev["verified"])
        self.assertEqual(ev["confidence"], 0.85)
        self.assertEqual(ev["evidence"][0]["source_type"], "company_profile")
        self.assertTrue(ev["evidence"][0]["source_url"])

    def test_unsourced_geography_label_is_not_evidence(self):
        ev = _status("India", {"geography": "India", "company_overview": "Headquartered in India."})
        self.assertEqual(ev["status"], GEO_UNKNOWN, "a bare label without a source URL is not evidence")

    def test_different_profiles_same_company(self):
        company = _company("https://a.example/about", "Headquartered in Berlin, Germany.")
        self.assertEqual(_status("Germany", company)["status"], GEO_MATCH)
        self.assertEqual(_status("India", company)["status"], GEO_MISMATCH)


class TestGeographyScoring(unittest.TestCase):
    def _fit(self, geography: str, company: Dict[str, Any]) -> Dict[str, Any]:
        profile = _profile(geography)
        return score_company_fit(company, profile.get("main_features") or [], product_profile=profile)

    def test_match_scores_ten_and_exposes_evidence(self):
        fit = self._fit("India", _company("https://a.example/about", "Mumbai, India operations."))
        geo = fit["score_breakdown"]["geographic_fit"]
        self.assertEqual(geo["score"], 10)
        self.assertEqual(geo["max"], 10)
        self.assertEqual(geo["status"], GEO_MATCH)
        self.assertTrue(geo["evidence"])
        self.assertEqual(geo["evidence"][0]["source_type"], "company_profile")
        self.assertEqual(fit["geography_evaluation"]["status"], GEO_MATCH)

    def test_mismatch_scores_zero_with_reason(self):
        fit = self._fit("India", _company("https://a.example/about", "Berlin, Germany HQ."))
        geo = fit["score_breakdown"]["geographic_fit"]
        self.assertEqual(geo["score"], 0)
        self.assertEqual(geo["status"], GEO_MISMATCH)
        self.assertIn("outside the configured geography", geo["reason"])


# ------------------------------------------------- policy consistency (both paths)


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


def _strong_company(home_country_text: str) -> Dict[str, Any]:
    return {
        "status": "OK",
        "company_name": "More Retail",
        "domain": "moreretail.in",
        "website": "https://moreretail.in",
        "domain_verified": True,
        "company_identity_verified": True,
        "org_verified": True,
        "industry": "Retail",
        "company_overview": (
            "More Retail operates grocery stores and distribution warehouses, facing frequent "
            "stockouts and manual replenishment planning."
        ),
        "business_activities": ["Grocery retail stores and distribution centres"],
        "recent_announcements": [{
            "title": "More Retail expands stores",
            "url": "https://moreretail.in/news",
            "snippet": "More Retail announced store expansion and automated inventory replenishment.",
        }],
        "potential_business_needs": ["prevent stockouts across stores"],
        "sources_retrieved": [
            {
                "url": "https://moreretail.in/about",
                "title": "About",
                "fetched_excerpt": (
                    f"{home_country_text} Grocery retail stores and distribution warehouses, "
                    "stockouts and replenishment."
                ),
            },
            {
                "url": "https://moreretail.in/news",
                "title": "News",
                "fetched_excerpt": "Store expansion and inventory replenishment.",
            },
        ],
        "source_provenance": {"fetched_webpages": 2, "live_search_snippets": 2},
        "prospects": [{
            "name": "Rohan Mehta",
            "designation": "COO",
            "verification_status": "VERIFIED",
            "source_url": "https://moreretail.in/leadership",
            "source_title": "Leadership",
        }],
        "verified_facts": [{"fact": "Operates grocery stores", "source_url": "https://moreretail.in/about"}],
        "verification_status": "VERIFIED",
        "employee_count": 120,
        "employee_count_source": "wikidata:P1128",
        "employee_count_url": "https://www.wikidata.org/wiki/Q1",
    }


class TestGeographyPolicyConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _stub(self, home_country_text: str, settings: Dict[str, Any]):
        self.orch.db.save_product_settings(dict(settings))
        disc = _strong_company(home_country_text)

        candidate = {
            "name": "More Retail",
            "company_name": "More Retail",
            "domain": "moreretail.in",
            "website": "https://moreretail.in",
            "category": "Retail",
            "industry": "Retail",
            "source_urls": ["https://moreretail.in/about"],
            "supporting_evidence": [],
        }

        def fake_generate(**kwargs):
            self.orch.discovery_engine.last_match_diagnostics = {
                "status": "OK", "search_status": "SUCCESS", "errors": [],
            }
            return [candidate]

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = lambda *a, **k: copy.deepcopy(disc)
        return disc

    def test_autonomous_and_matcher_agree_on_unknown_geography(self):
        settings = dict(BASE_SETTINGS)
        settings["target_geography"] = "India"
        self._stub("We serve customers worldwide.", settings)

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "MANUAL_REVIEW")
        self.assertIn("configured geography", rows[0]["decision_reason"].lower())

        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertEqual(matches[0]["qualification_status"], "MANUAL_REVIEW")
        self.assertNotEqual(matches[0]["qualification_status"], "QUALIFIED")

    def test_autonomous_and_matcher_agree_on_confirmed_match(self):
        settings = dict(BASE_SETTINGS)
        settings["target_geography"] = "India"
        self._stub("Headquartered in Mumbai, India.", settings)

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "QUALIFIED", rows[0]["decision_reason"])

        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertEqual(matches[0]["qualification_status"], "QUALIFIED")

    def test_mandatory_mismatch_rejects_in_orchestrator(self):
        settings = dict(BASE_SETTINGS)
        settings["target_geography"] = "India"
        settings["geography_mandatory"] = "true"
        self._stub("Headquartered in Berlin, Germany.", settings)

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "REJECTED")
        self.assertIn("outside the configured geography", rows[0]["decision_reason"])

        # Phase 2B.5 unified the policy: the interactive matcher applies the same mandatory
        # gate, so it rejects exactly like the autonomous run instead of only reviewing.
        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertNotEqual(matches[0]["qualification_status"], "QUALIFIED")
        self.assertEqual(matches[0]["qualification_status"], "REJECTED")

    def test_optional_mismatch_is_manual_review_not_rejection(self):
        settings = dict(BASE_SETTINGS)
        settings["target_geography"] = "India"
        self._stub("Headquartered in Berlin, Germany.", settings)

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "MANUAL_REVIEW")
        self.assertIn("outside the configured geography", rows[0]["decision_reason"])


if __name__ == "__main__":
    unittest.main()
