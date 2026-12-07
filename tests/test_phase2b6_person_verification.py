"""Phase 2B.6 — person-verification integrity tests.

The Phase 2B live validation audit found that discovery propagated only some person
verification outcomes, so UNVERIFIED / ROLE_NOT_VERIFIED / CONFLICTING_SOURCES people were
still counted as VERIFIED decision-makers and received full buyer points.

These tests pin the whole lifecycle: extraction -> cleaning -> employment verification ->
role verification -> reconciliation -> buyer scoring -> qualification policy. They are
offline, product-neutral, and cover two substantially different product profiles.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict, List

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.discovery import (
    CompanyDiscoveryEngine,
    are_designations_conflicting,
    extract_role_from_text,
    normalize_role_family,
    score_source_authority,
)
from sales_agent.search.duckduckgo import DuckDuckGoSearchTool
from sales_agent.search.product_intelligence import (
    ROLE_ALIGNMENT_NONE,
    evaluate_role_alignment,
    extract_product_profile,
    score_company_fit,
)
from sales_agent.verification import (
    is_plausible_person_name,
    is_plausible_role,
    is_verified_decision_maker,
    reconcile_person_verification,
    verify_person_prospect,
)

# Two substantially different products / ICPs.
SUPPLY_PROFILE = {
    "product_name": "StockPilot AI",
    "what_it_does": "automated inventory reconciliation and replenishment planning for retailers",
    "problems_solved": "frequent stockouts, excess inventory, manual replenishment planning",
    "target_industries": "Consumer Health",
    "target_geography": "India",
    "target_company_size": "10-500 employees",
    "target_buyer_roles": "Chief Supply Chain Officer",
    "min_fit_score": "60",
}

CLINICAL_PROFILE = {
    "product_name": "ClinicalFlow",
    "what_it_does": "patient scheduling and insurance billing automation for outpatient clinics",
    "problems_solved": "manual patient scheduling, delayed insurance billing",
    "target_industries": "Healthcare",
    "target_geography": "India",
    "target_company_size": "10-500 employees",
    "target_buyer_roles": "VP Clinical Operations",
    "min_fit_score": "60",
}


class _OfflineLLM:
    last_fallback_reason = ""
    last_provider_used = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


class MockSearchTool(DuckDuckGoSearchTool):
    def __init__(self, results: List[Dict[str, str]]):
        super().__init__()
        self.mock_results = results

    def search_with_status(self, query: str, max_results=None) -> Dict[str, Any]:
        return {"status": "SUCCESS", "results": list(self.mock_results), "error": None}


def _verify(name: str, company: str, role: str, sources: List[Dict[str, str]]) -> Dict[str, Any]:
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


def _company_payload(prospects: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A fully evidenced company payload; only the people vary between tests."""
    return {
        "status": "OK",
        "company_name": "Zydus Wellness",
        "domain": "zyduswellness.in",
        "website": "https://zyduswellness.in",
        "domain_verified": True,
        "company_identity_verified": True,
        "org_verified": True,
        "industry": "Consumer Health",
        "company_overview": (
            "Zydus Wellness makes consumer health products and runs a nationwide supply "
            "chain facing frequent stockouts and manual replenishment planning."
        ),
        "business_activities": ["Consumer health products and distribution"],
        "recent_announcements": [{
            "title": "Zydus Wellness expands distribution",
            "url": "https://zyduswellness.in/news",
            "snippet": "Zydus Wellness announced distribution expansion and replenishment automation.",
        }],
        "potential_business_needs": ["prevent stockouts across distributors"],
        "sources_retrieved": [
            {
                "url": "https://zyduswellness.in/about",
                "title": "About",
                "fetched_excerpt": (
                    "Zydus Wellness makes consumer health products with a nationwide "
                    "distribution chain, stockouts and replenishment planning."
                ),
            },
            {
                "url": "https://zyduswellness.in/news",
                "title": "News",
                "fetched_excerpt": "Distribution expansion and inventory replenishment.",
            },
        ],
        "source_provenance": {"fetched_webpages": 2, "live_search_snippets": 2},
        "prospects": prospects,
        "verified_facts": [{
            "fact": "Makes consumer health products",
            "source_url": "https://zyduswellness.in/about",
        }],
        "verification_status": "VERIFIED",
    }


# --------------------------------------------------------------- plausibility gates


class TestNamePlausibility(unittest.TestCase):
    def test_rejects_publication_brand(self):
        # WhatsApp-style defect: a publication/brand name was used as a person.
        self.assertFalse(is_plausible_person_name("WhatsApp"))
        self.assertFalse(is_plausible_person_name("World Pumps"))
        self.assertFalse(is_plausible_person_name("Cambridge Dictionary"))

    def test_rejects_job_title_used_as_name(self):
        # Vakrangee-style defect: "Chairman Emeritus" was accepted as a person's name.
        self.assertFalse(is_plausible_person_name("Chairman Emeritus"))
        self.assertFalse(is_plausible_person_name("Chief Supply Chain Officer"))

    def test_rejects_education_headline_and_fragments(self):
        self.assertFalse(is_plausible_person_name("MBA | SPJIMR"))
        self.assertFalse(is_plausible_person_name("Vice President of"))
        self.assertFalse(is_plausible_person_name("Rohit"))          # fragment: one token
        self.assertFalse(is_plausible_person_name("Leadership Team"))

    def test_rejects_the_company_itself(self):
        self.assertFalse(is_plausible_person_name("Zydus Wellness", company="Zydus Wellness"))

    def test_accepts_real_individuals(self):
        for name in ("Raj Nayak", "Neha Kulkarni", "Satya Nadella", "Rohit Sharma"):
            self.assertTrue(is_plausible_person_name(name), name)


class TestRolePlausibility(unittest.TestCase):
    def test_rejects_incomplete_and_education_roles(self):
        self.assertFalse(is_plausible_role("Vice President of"))
        self.assertFalse(is_plausible_role("MBA | SPJIMR"))
        self.assertFalse(is_plausible_role("Head of"))
        self.assertFalse(is_plausible_role("Role not verified"))

    def test_accepts_real_titles(self):
        for role in ("Chief Supply Chain Officer", "COO", "Chief Operating Officer", "VP Clinical Operations"):
            self.assertTrue(is_plausible_role(role), role)


# ------------------------------------------------------- employment / role verification


class TestEmploymentAndRoleVerification(unittest.TestCase):
    def test_outdated_employment_is_not_verified(self):
        # Viacom18-style: a 2017 COO role must not be treated as current.
        pv = _verify(
            "Raj Nayak",
            "Viacom18",
            "Chief Operating Officer",
            [{
                "title": "Viacom18 leadership change",
                "url": "https://example-news.com/viacom18-coo",
                "snippet": "Raj Nayak was the Chief Operating Officer of Viacom18 until 2017.",
            }],
        )
        self.assertEqual(pv["status"], "OUTDATED_EMPLOYMENT")
        self.assertTrue(pv["identity_verified"])
        self.assertFalse(pv["employment_verified"])
        self.assertFalse(pv["role_verified"])
        self.assertFalse(pv["decision_maker_verified"])
        self.assertIn("https://example-news.com/viacom18-coo", pv["evidence_urls"])
        self.assertIn("Outdated employment", pv["verification_reason"])

    def test_role_not_verified_keeps_employment_dimension(self):
        pv = _verify(
            "Rohit Sharma",
            "Zydus Wellness",
            "Chief Supply Chain Officer",
            [{
                "title": "Zydus Wellness investor update",
                "url": "https://zyduswellness.in/investors",
                "snippet": "Zydus Wellness announced its quarterly results. Rohit Sharma attended the call.",
            }],
        )
        self.assertEqual(pv["status"], "ROLE_NOT_VERIFIED")
        self.assertTrue(pv["identity_verified"])
        self.assertTrue(pv["employment_verified"])
        self.assertFalse(pv["role_verified"])
        self.assertFalse(pv["decision_maker_verified"])

    def test_conflicting_sources_is_preserved(self):
        pv = _verify(
            "Rohit Sharma",
            "Zydus Wellness",
            "Chief Supply Chain Officer",
            [
                {
                    "title": "Zydus Wellness leadership",
                    "url": "https://zyduswellness.in/leadership",
                    "snippet": "Rohit Sharma serves as Chief Supply Chain Officer at Zydus Wellness.",
                },
                {
                    "title": "Zydus Wellness board update",
                    "url": "https://zyduswellness.in/news/board-update",
                    "snippet": "Rohit Sharma is the Chief Financial Officer at Zydus Wellness.",
                },
            ],
        )
        self.assertEqual(pv["status"], "CONFLICTING_SOURCES")
        self.assertTrue(pv["employment_verified"])
        self.assertFalse(pv["role_verified"])
        self.assertFalse(pv["decision_maker_verified"])
        self.assertTrue(pv["evidence_urls"])

    def test_valid_person_with_current_employment_and_role(self):
        pv = _verify(
            "Rohit Sharma",
            "Zydus Wellness",
            "Chief Supply Chain Officer",
            [{
                "title": "Zydus Wellness leadership",
                "url": "https://zyduswellness.in/leadership",
                "snippet": "Rohit Sharma serves as Chief Supply Chain Officer at Zydus Wellness.",
            }],
        )
        self.assertEqual(pv["status"], "VERIFIED")
        self.assertTrue(pv["identity_verified"])
        self.assertTrue(pv["employment_verified"])
        self.assertTrue(pv["role_verified"])
        self.assertTrue(pv["decision_maker_verified"])
        self.assertTrue(is_verified_decision_maker(pv))
        self.assertIn("https://zyduswellness.in/leadership", pv["evidence_urls"])

    def test_missing_evidence_is_unknown_never_verified(self):
        pv = _verify(
            "Rohit Sharma",
            "Zydus Wellness",
            "Chief Supply Chain Officer",
            [{
                "title": "Zydus Wellness quarterly results",
                "url": "https://zyduswellness.in/results",
                "snippet": "Zydus Wellness reported quarterly results.",
            }],
        )
        self.assertEqual(pv["status"], "UNKNOWN")
        self.assertFalse(pv["identity_verified"])
        self.assertFalse(pv["decision_maker_verified"])
        self.assertFalse(is_verified_decision_maker(pv))


# ------------------------------------------------------------------- reconciliation


class TestReconciliation(unittest.TestCase):
    def _pv(self, status: str) -> Dict[str, Any]:
        return {
            "status": status,
            "person_verified": status in ("VERIFIED", "ROLE_NOT_VERIFIED", "CONFLICTING_SOURCES"),
            "company_match": status not in ("UNKNOWN", "UNVERIFIED", "COMPANY_MISMATCH"),
            "employment_status": "CURRENT" if status in ("VERIFIED", "ROLE_NOT_VERIFIED", "CONFLICTING_SOURCES") else "MISMATCH",
            "role_match": status == "VERIFIED",
            "warnings": [f"person:{status}"],
            "best_source_url": "https://zyduswellness.in/leadership",
        }

    def test_unverified_person_is_never_upgraded(self):
        # Zydus Wellness-style defect: role check said VERIFIED but employment was not.
        result = reconcile_person_verification("VERIFIED", self._pv("UNVERIFIED"))
        self.assertEqual(result["verification_status"], "UNVERIFIED")
        self.assertFalse(result["employment_verified"])
        self.assertFalse(result["decision_maker_verified"])

    def test_role_not_verified_propagates(self):
        result = reconcile_person_verification("VERIFIED", self._pv("ROLE_NOT_VERIFIED"))
        self.assertEqual(result["verification_status"], "ROLE_NOT_VERIFIED")
        self.assertTrue(result["employment_verified"])
        self.assertFalse(result["role_verified"])

    def test_conflicting_sources_propagates(self):
        result = reconcile_person_verification("VERIFIED", self._pv("CONFLICTING_SOURCES"))
        self.assertEqual(result["verification_status"], "CONFLICTING_SOURCES")
        self.assertFalse(result["decision_maker_verified"])

    def test_role_check_failure_wins_over_verified_person(self):
        result = reconcile_person_verification("ROLE_NOT_VERIFIED", self._pv("VERIFIED"))
        self.assertEqual(result["verification_status"], "ROLE_NOT_VERIFIED")
        self.assertFalse(result["decision_maker_verified"])

    def test_outdated_and_mismatch_are_hard_failures(self):
        for status in ("OUTDATED_EMPLOYMENT", "COMPANY_MISMATCH"):
            result = reconcile_person_verification("VERIFIED", self._pv(status))
            self.assertEqual(result["verification_status"], status)
            self.assertFalse(result["decision_maker_verified"])

    def test_fully_verified_inputs_stay_verified(self):
        result = reconcile_person_verification("VERIFIED", self._pv("VERIFIED"))
        self.assertEqual(result["verification_status"], "VERIFIED")
        self.assertTrue(result["decision_maker_verified"])
        self.assertTrue(result["evidence_urls"])

    def test_missing_verification_is_not_verified(self):
        result = reconcile_person_verification(None, {})
        self.assertNotEqual(result["verification_status"], "VERIFIED")
        self.assertEqual(result["verification_status"], "UNVERIFIED")
        self.assertFalse(result["decision_maker_verified"])
        self.assertEqual(result["person_verification_status"], "UNKNOWN")


# --------------------------------------------------------------------- buyer points


class TestNoBuyerPointsFromUnverifiedPeople(unittest.TestCase):
    def _alignment(self, status: str) -> Dict[str, Any]:
        return evaluate_role_alignment(
            prospect_role="Chief Supply Chain Officer",
            verification_status=status,
            target_roles=["Chief Supply Chain Officer"],
            role_hints=[],
            has_explicit_target_roles=True,
            evidence_urls=["https://zyduswellness.in/leadership"],
        )

    def test_every_unverified_status_scores_zero(self):
        for status in (
            "UNVERIFIED",
            "ROLE_NOT_VERIFIED",
            "CONFLICTING_SOURCES",
            "ROLE_CONFLICT",
            "COMPANY_MISMATCH",
            "OUTDATED_EMPLOYMENT",
            "UNKNOWN",
            "",
        ):
            ev = self._alignment(status)
            self.assertEqual(ev["score"], 0, status)
            self.assertEqual(ev["level"], ROLE_ALIGNMENT_NONE, status)

    def test_verified_person_scores_full_alignment(self):
        ev = self._alignment("VERIFIED")
        self.assertEqual(ev["level"], "FULL")
        self.assertEqual(ev["score"], 15)

    def test_score_company_fit_awards_no_buyer_points_without_verification(self):
        profile = extract_product_profile(dict(SUPPLY_PROFILE))
        for status in ("UNVERIFIED", "ROLE_NOT_VERIFIED", "CONFLICTING_SOURCES", ""):
            company = _company_payload([{
                "name": "Rohit Sharma",
                "designation": "Chief Supply Chain Officer",
                "verification_status": status,
                "source_url": "https://zyduswellness.in/leadership",
            }])
            if status == "":
                company["prospects"][0].pop("verification_status")
            fit = score_company_fit(
                company,
                profile.get("main_features") or [],
                product_profile=profile,
                target_prospect=company["prospects"][0],
            )
            self.assertEqual(fit["decision_maker_fit_score"], 0, status)
            self.assertFalse(fit["buyer_verified"], status)

    def test_stale_verified_label_cannot_override_unverified_person_verification(self):
        profile = extract_product_profile(dict(SUPPLY_PROFILE))
        company = _company_payload([{
            "name": "Rohit Sharma",
            "designation": "Chief Supply Chain Officer",
            "verification_status": "VERIFIED",
            "source_url": "https://zyduswellness.in/leadership",
            "person_verification": {"status": "UNVERIFIED", "person_verified": False},
        }])
        fit = score_company_fit(
            company,
            profile.get("main_features") or [],
            product_profile=profile,
            target_prospect=company["prospects"][0],
        )
        self.assertEqual(fit["decision_maker_fit_score"], 0)
        self.assertFalse(fit["buyer_verified"])

    def test_verified_person_still_earns_points(self):
        profile = extract_product_profile(dict(SUPPLY_PROFILE))
        company = _company_payload([{
            "name": "Rohit Sharma",
            "designation": "Chief Supply Chain Officer",
            "verification_status": "VERIFIED",
            "source_url": "https://zyduswellness.in/leadership",
            "person_verification": {
                "status": "VERIFIED",
                "identity_verified": True,
                "employment_verified": True,
                "role_verified": True,
            },
        }])
        fit = score_company_fit(
            company,
            profile.get("main_features") or [],
            product_profile=profile,
            target_prospect=company["prospects"][0],
        )
        self.assertGreater(fit["decision_maker_fit_score"], 0)
        self.assertTrue(fit["buyer_verified"])


# --------------------------------------------------------- discovery propagation


class TestDiscoveryPropagation(unittest.TestCase):
    def _engine(self, results: List[Dict[str, str]]) -> CompanyDiscoveryEngine:
        return CompanyDiscoveryEngine(
            ollama=_OfflineLLM(),
            search_tool=MockSearchTool(results),
            page_fetcher=lambda _url: None,
        )

    _COMPANY_CHUNK = {
        "title": "Zydus Wellness — Consumer Health",
        "url": "https://zyduswellness.example.com/about",
        "snippet": "Zydus Wellness makes consumer health products and runs a distribution chain.",
    }

    def test_unverified_person_is_not_promoted_in_synthesis(self):
        # Role is stated, but no source supports current employment at the company.
        person_chunk = {
            "title": "Rohit Sharma, Chief Supply Chain Officer",
            "url": "https://example-business-daily.com/rohit-sharma",
            "snippet": "Rohit Sharma is the Chief Supply Chain Officer.",
        }
        disc = self._engine([self._COMPANY_CHUNK, person_chunk])._synthesize_live_discovery(
            "Zydus Wellness",
            [dict(self._COMPANY_CHUNK), dict(person_chunk)],
            "2026-12-06 00:00:00 UTC",
            dict(SUPPLY_PROFILE),
            use_llm=False,
        )
        self.assertEqual(disc["prospects"], [])
        self.assertEqual(disc["feature_fit"]["decision_maker_fit_score"], 0)
        self.assertFalse(disc["feature_fit"]["buyer_verified"])
        candidates = disc.get("candidate_prospects_all") or []
        self.assertTrue(candidates)
        person = candidates[0]
        self.assertEqual(person["verification_status"], "UNVERIFIED")
        # The role itself was verified, but current employment was not: both are preserved and
        # the conservative status wins instead of being upgraded to VERIFIED.
        self.assertEqual(person["designation"], "Chief Supply Chain Officer")
        self.assertEqual(person["person_verification_status"], "UNVERIFIED")
        self.assertTrue(person["identity_verified"])
        self.assertFalse(person["employment_verified"])
        self.assertTrue(person["verification_reason"])
        self.assertTrue(person["verification_evidence_urls"])

    def test_outdated_employment_is_not_promoted_in_synthesis(self):
        person_chunk = {
            "title": "Raj Nayak, Chief Operating Officer",
            "url": "https://example-business-daily.com/raj-nayak",
            "snippet": "Raj Nayak was the Chief Operating Officer at Viacom18 until 2019.",
        }
        disc = self._engine([person_chunk])._synthesize_live_discovery(
            "Viacom18",
            [dict(person_chunk)],
            "2026-12-06 00:00:00 UTC",
            dict(SUPPLY_PROFILE),
            use_llm=False,
        )
        self.assertEqual(disc["prospects"], [])
        candidates = disc.get("candidate_prospects_all") or []
        self.assertTrue(candidates)
        self.assertEqual(candidates[0]["verification_status"], "OUTDATED_EMPLOYMENT")
        self.assertFalse(candidates[0]["employment_verified"])
        self.assertFalse(candidates[0]["decision_maker_verified"])

    def test_publication_brand_is_rejected_as_person(self):
        engine = self._engine([])
        result = engine._verify_person_and_role(
            candidate_name="World Pumps",
            candidate_role="CTO",
            sources=[{
                "title": "World Pumps",
                "url": "https://www.worldpumps.com/news/cto",
                "snippet": "World Pumps reports on pump technology.",
            }],
            retrieval_timestamp="2026-12-06 00:00:00 UTC",
            company="World Pumps",
        )
        self.assertIsNone(result)

    def test_job_title_is_rejected_as_person(self):
        engine = self._engine([])
        result = engine._verify_person_and_role(
            candidate_name="Chairman Emeritus",
            candidate_role="Chairman",
            sources=[{
                "title": "Vakrangee leadership",
                "url": "https://vakrangee.in/leadership",
                "snippet": "Chairman Emeritus Vakrangee attends the annual meeting.",
            }],
            retrieval_timestamp="2026-12-06 00:00:00 UTC",
            company="Vakrangee",
        )
        self.assertIsNone(result)


# --------------------------------------------------- autonomous / interactive parity


class TestAutonomousInteractiveParity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _both(self, settings: Dict[str, Any], disc: Dict[str, Any]):
        self.orch.db.save_product_settings(dict(settings))
        candidate = {
            "name": "Zydus Wellness",
            "company_name": "Zydus Wellness",
            "domain": "zyduswellness.in",
            "website": "https://zyduswellness.in",
            "category": "Consumer Health",
            "industry": "Consumer Health",
            "source_urls": ["https://zyduswellness.in/about"],
            "supporting_evidence": [],
        }

        def fake_generate(**kwargs):
            self.orch.discovery_engine.last_match_diagnostics = {
                "status": "OK", "search_status": "SUCCESS", "errors": [],
            }
            return [candidate]

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = lambda *a, **k: copy.deepcopy(disc)

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(len(rows), 1)
        matches = self.orch.match_companies_for_product(custom_companies=["Zydus Wellness"])
        self.assertEqual(len(matches), 1)
        row, match = rows[0], matches[0]
        self.assertEqual(row["qualification_status"], match["qualification_status"])
        self.assertEqual(row["company_fit_score"], match["company_fit_score"])
        self.assertEqual(row["decision_maker_fit_score"], match["decision_maker_fit_score"])
        self.assertEqual(row["overall_qualification_score"], match["overall_qualification_score"])
        return row, match

    def _unverified_disc(self) -> Dict[str, Any]:
        pv = reconcile_person_verification(
            "VERIFIED",
            _verify(
                "Rohit Sharma",
                "Zydus Wellness",
                "Chief Supply Chain Officer",
                [{
                    "title": "Rohit Sharma, Chief Supply Chain Officer",
                    "url": "https://example-business-daily.com/rohit-sharma",
                    "snippet": "Rohit Sharma is the Chief Supply Chain Officer.",
                }],
            ),
        )
        person = {
            "name": "Rohit Sharma",
            "designation": "Chief Supply Chain Officer",
            "verification_status": pv["verification_status"],
            "identity_verified": pv["identity_verified"],
            "employment_verified": pv["employment_verified"],
            "role_verified": pv["role_verified"],
            "verification_reason": pv["reason"],
            "source_url": "https://example-business-daily.com/rohit-sharma",
        }
        disc = _company_payload([person])
        disc["candidate_prospects_all"] = [person]
        return disc

    def test_unverified_person_awards_no_buyer_points_in_either_path(self):
        disc = self._unverified_disc()
        row, match = self._both(dict(SUPPLY_PROFILE), disc)
        self.assertEqual(row["decision_maker_fit_score"], 0)
        self.assertEqual(match["decision_maker_fit_score"], 0)
        self.assertNotEqual(row["qualification_status"], "QUALIFIED")
        self.assertNotEqual(match["qualification_status"], "QUALIFIED")
        self.assertEqual(row["qualification_status"], "MANUAL_REVIEW")

    def test_unverified_person_parity_holds_for_a_second_product_profile(self):
        disc = self._uncertain_for_clinic()
        row, match = self._both(dict(CLINICAL_PROFILE), disc)
        self.assertEqual(row["decision_maker_fit_score"], 0)
        self.assertEqual(match["decision_maker_fit_score"], 0)
        self.assertEqual(row["qualification_status"], match["qualification_status"])
        self.assertNotEqual(match["qualification_status"], "QUALIFIED")

    def _uncertain_for_clinic(self) -> Dict[str, Any]:
        pv = reconcile_person_verification(
            "VERIFIED",
            _verify(
                "Neha Kulkarni",
                "Crestwood Dental",
                "VP Clinical Operations",
                [{
                    "title": "Neha Kulkarni, MBA",
                    "url": "https://example-education-news.com/neha-kulkarni",
                    "snippet": "Neha Kulkarni is the VP Clinical Operations.",
                }],
            ),
        )
        person = {
            "name": "Neha Kulkarni",
            "designation": "VP Clinical Operations",
            "verification_status": pv["verification_status"],
            "source_url": "https://example-education-news.com/neha-kulkarni",
        }
        disc = _company_payload([person])
        disc.update({
            "company_name": "Crestwood Dental",
            "domain": "crestwooddental.in",
            "website": "https://crestwooddental.in",
            "industry": "Healthcare",
            "company_overview": (
                "Crestwood Dental operates outpatient dental clinics with manual patient "
                "scheduling and delayed insurance billing."
            ),
            "business_activities": ["Outpatient dental clinics"],
            "candidate_prospects_all": [person],
        })
        return disc

    def test_fully_verified_person_keeps_buyer_points_in_both_paths(self):
        pv = _verify(
            "Rohit Sharma",
            "Zydus Wellness",
            "Chief Supply Chain Officer",
            [{
                "title": "Zydus Wellness leadership",
                "url": "https://zyduswellness.in/leadership",
                "snippet": "Rohit Sharma serves as Chief Supply Chain Officer at Zydus Wellness.",
            }],
        )
        self.assertTrue(is_verified_decision_maker(pv))
        person = {
            "name": "Rohit Sharma",
            "designation": "Chief Supply Chain Officer",
            "verification_status": pv["status"],
            "person_verification": pv,
            "source_url": "https://zyduswellness.in/leadership",
        }
        disc = _company_payload([person])
        disc["candidate_prospects_all"] = [person]
        row, match = self._both(dict(SUPPLY_PROFILE), disc)
        self.assertGreater(row["decision_maker_fit_score"], 0)
        self.assertEqual(row["decision_maker_fit_score"], match["decision_maker_fit_score"])
        self.assertEqual(row["qualification_status"], match["qualification_status"])


if __name__ == "__main__":
    unittest.main()
