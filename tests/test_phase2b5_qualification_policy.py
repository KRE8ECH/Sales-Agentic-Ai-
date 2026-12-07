"""Phase 2B.5 — unified qualification policy tests (audit finding B8).

Both discovery paths must reach one decision from one rule set, with company fit and
decision-maker fit kept separate, three-state evidence semantics preserved, and unknown
evidence never silently converted into a mismatch or a match. Offline, product-neutral.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.qualification_policy import (
    COMPANY_FIT_WEIGHT,
    DECISION_MAKER_FIT_WEIGHT,
    MANUAL_REVIEW,
    QUALIFIED,
    REJECTED,
    combine_fit_scores,
    evaluate_qualification,
    qualification_thresholds,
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


def _company(home_text: str = "Headquartered in Mumbai, India.") -> Dict[str, Any]:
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
            "More Retail operates grocery stores and distribution warehouses once more, "
            "facing frequent stockouts and manual replenishment planning."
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
                    f"{home_text} Grocery retail stores and distribution warehouses, "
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


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


# ---------------------------------------------------------------- formula / rules


class TestQualificationFormula(unittest.TestCase):
    def test_documented_weights(self):
        self.assertEqual(COMPANY_FIT_WEIGHT, 0.75)
        self.assertEqual(DECISION_MAKER_FIT_WEIGHT, 0.25)
        self.assertEqual(combine_fit_scores(80, 40), round(0.75 * 80 + 0.25 * 40))
        self.assertEqual(combine_fit_scores(100, 100), 100)
        self.assertEqual(combine_fit_scores(0, 0), 0)

    def test_no_decision_maker_caps(self):
        self.assertEqual(combine_fit_scores(100, 0), 55)
        self.assertEqual(combine_fit_scores(60, 0), 45)
        self.assertEqual(combine_fit_scores(100, 0, zero_requirement_evidence=True), 32)
        self.assertEqual(combine_fit_scores(20, 0, zero_requirement_evidence=True), 15)

    def test_thresholds_are_derived_not_duplicated(self):
        self.assertEqual(
            qualification_thresholds(60),
            {"min_fit_score": 60, "overall_reject_floor": 40, "company_only_reject_floor": 42},
        )
        # Floors never drop below their absolute minimums.
        self.assertEqual(qualification_thresholds(10)["overall_reject_floor"], 25)
        self.assertEqual(qualification_thresholds(10)["company_only_reject_floor"], 40)
        self.assertEqual(qualification_thresholds(100)["overall_reject_floor"], 80)

    def _qualified(self, **overrides) -> Dict[str, Any]:
        kwargs = dict(
            company_fit_score=80,
            decision_maker_fit_score=80,
            min_fit_score=60,
            company_evidence_verified=True,
            company_verified=True,
            decision_maker_state="VERIFIED_DECISION_MAKER",
            decision_maker_role="COO",
            buyer_verified=True,
            confidence_label="HIGH",
            confidence=0.8,
            evidence_pages=2,
            verified_facts=1,
        )
        kwargs.update(overrides)
        return evaluate_qualification(**kwargs)

    def test_verified_match_is_qualified(self):
        result = self._qualified()
        self.assertEqual(result["status"], QUALIFIED)
        self.assertIn("Qualified", result["reason"])
        self.assertEqual(result["scores"]["overall_qualification_score"], combine_fit_scores(80, 80))

    def test_score_boundary_is_inclusive_at_threshold(self):
        self.assertEqual(self._qualified(company_fit_score=60, decision_maker_fit_score=60)["status"], QUALIFIED)
        self.assertEqual(
            self._qualified(company_fit_score=59, decision_maker_fit_score=59)["status"],
            MANUAL_REVIEW,
        )

    def test_low_overall_score_band_rejects(self):
        result = self._qualified(company_fit_score=50, decision_maker_fit_score=50)
        self.assertEqual(result["scores"]["overall_qualification_score"], 50)
        self.assertEqual(result["status"], MANUAL_REVIEW)
        rejected = self._qualified(company_fit_score=39, decision_maker_fit_score=39)
        self.assertEqual(rejected["status"], REJECTED)
        self.assertTrue(rejected["rejection_reasons"])

    def test_unknown_evidence_is_manual_review_not_mismatch(self):
        result = self._qualified(company_evidence_verified=False)
        self.assertEqual(result["status"], MANUAL_REVIEW)
        self.assertIn("could not be verified", result["reason"])
        self.assertEqual(result["dimensions"]["company_evidence"], "UNKNOWN")
        self.assertEqual(result["rejection_reasons"], [])

        insufficient = self._qualified(confidence_label="INSUFFICIENT_EVIDENCE")
        self.assertEqual(insufficient["status"], MANUAL_REVIEW)
        self.assertNotEqual(insufficient["status"], REJECTED)

    def test_gate_actions_drive_reject_and_review(self):
        mandatory = self._qualified(size_gate="REJECT", size_gate_reason="employee size outside ICP")
        self.assertEqual(mandatory["status"], REJECTED)
        self.assertIn("employee size outside ICP", mandatory["reason"])

        unknown = self._qualified(
            size_gate="MANUAL_REVIEW", size_gate_reason="employee size could not be verified"
        )
        self.assertEqual(unknown["status"], MANUAL_REVIEW)
        self.assertIn("employee size could not be verified", unknown["reason"])

    def test_missing_and_unverified_decision_maker_are_distinct(self):
        missing = self._qualified(
            decision_maker_state="MISSING_DECISION_MAKER", buyer_verified=False,
            decision_maker_fit_score=0,
        )
        unverified = self._qualified(
            decision_maker_state="UNVERIFIED_DECISION_MAKER", buyer_verified=False,
            decision_maker_fit_score=0,
        )
        self.assertEqual(missing["status"], MANUAL_REVIEW)
        self.assertEqual(unverified["status"], MANUAL_REVIEW)
        self.assertIn("no decision-maker", missing["reason"])
        self.assertIn("unverified", unverified["reason"])
        self.assertNotEqual(missing["reason"], unverified["reason"])
        self.assertIn("decision-maker missing", missing["manual_review_reasons"])
        self.assertIn("decision-maker unverified", unverified["manual_review_reasons"])

    def test_missing_decision_maker_low_company_fit_rejects(self):
        result = self._qualified(
            company_fit_score=30,
            decision_maker_state="MISSING_DECISION_MAKER",
            buyer_verified=False,
            decision_maker_fit_score=0,
        )
        self.assertEqual(result["status"], REJECTED)

    def test_role_alignment_gate(self):
        partial = self._qualified(explicit_buyer_roles=True, role_alignment_level="PARTIAL")
        self.assertEqual(partial["status"], MANUAL_REVIEW)
        self.assertIn("Partial title overlap", partial["reason"])

        full = self._qualified(explicit_buyer_roles=True, role_alignment_level="FULL")
        self.assertEqual(full["status"], QUALIFIED)

    def test_snippet_only_evidence_needs_review(self):
        result = self._qualified(evidence_pages=0, verified_facts=0)
        self.assertEqual(result["status"], MANUAL_REVIEW)
        self.assertIn("search snippets", result["reason"])

    def test_buyer_function_signal_cannot_change_status(self):
        base = self._qualified()
        explained = self._qualified(buyer_function_status="BUYER_FUNCTION_EVIDENCED")
        self.assertEqual(base["status"], explained["status"])
        self.assertEqual(base["scores"], explained["scores"])
        self.assertEqual(explained["dimensions"]["buyer_function_plausibility"], "BUYER_FUNCTION_EVIDENCED")


# ---------------------------------------------------------------- both paths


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

        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(len(rows), 1, "the candidate must land in exactly one bucket")
        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertEqual(len(matches), 1)
        row, match = rows[0], matches[0]

        # Same decision, same component scores, same final score.
        self.assertEqual(
            row["qualification_status"], match["qualification_status"],
            (row.get("decision_reason"), match.get("manual_review_reason")),
        )
        self.assertEqual(row["company_fit_score"], match["company_fit_score"])
        self.assertEqual(row["decision_maker_fit_score"], match["decision_maker_fit_score"])
        self.assertEqual(row["overall_qualification_score"], match["overall_qualification_score"])
        self.assertEqual(row["fit_score"], match["fit_score"])
        self.assertEqual(row["fit_score"], row["overall_qualification_score"])

        # Both persist the same policy diagnostics for review.
        for rec in (row, match):
            policy = (rec.get("score_breakdown") or {}).get("qualification_policy") or {}
            self.assertEqual(policy.get("status"), rec["qualification_status"])
            self.assertTrue(policy.get("scores"))
            self.assertEqual(policy.get("weights"), {"company_fit": 0.75, "decision_maker_fit": 0.25})
        return row, match

    def test_strong_match_is_qualified_in_both_paths(self):
        row, match = self._both(dict(BASE_SETTINGS), _company())
        self.assertEqual(row["qualification_status"], QUALIFIED, row["decision_reason"])
        self.assertEqual(match["qualification_status"], QUALIFIED)
        self.assertGreaterEqual(row["overall_qualification_score"], 60)

    def test_mandatory_size_mismatch_rejects_in_both_paths(self):
        disc = _company()
        disc["employee_count"] = 9000
        row, match = self._both(dict(BASE_SETTINGS), disc)
        self.assertEqual(row["qualification_status"], REJECTED)
        self.assertIn("employee size", row["decision_reason"])
        self.assertEqual(match["qualification_status"], REJECTED)
        self.assertIn("employee size", match["manual_review_reason"])

    def test_mandatory_geography_mismatch_rejects_in_both_paths(self):
        settings = dict(BASE_SETTINGS)
        settings["geography_mandatory"] = "true"
        row, match = self._both(settings, _company("Headquartered in Berlin, Germany."))
        self.assertEqual(row["qualification_status"], REJECTED)
        self.assertEqual(match["qualification_status"], REJECTED)

    def test_mandatory_industry_mismatch_rejects_in_both_paths(self):
        settings = dict(BASE_SETTINGS)
        settings["industry_mandatory"] = "true"
        disc = _company()
        disc["industry"] = "Mining"
        disc["industry_evidence"] = "Wikidata P452 industry = 'Mining'"
        disc["company_overview"] = "A mining firm operating iron ore mines in Mumbai, India."
        disc["business_activities"] = ["Iron ore mining"]
        disc["recent_announcements"] = []
        disc["potential_business_needs"] = []
        disc["sources_retrieved"] = [{
            "url": "https://moremining.in/about",
            "title": "About",
            "fetched_excerpt": "A mining firm operating iron ore mines in Mumbai, India.",
        }]
        row, match = self._both(settings, disc)
        self.assertEqual(row["qualification_status"], REJECTED)
        self.assertEqual(match["qualification_status"], REJECTED)

    def test_unknown_mandatory_size_is_manual_review_in_both_paths(self):
        disc = _company()
        disc.pop("employee_count", None)
        disc.pop("employee_count_source", None)
        disc.pop("employee_count_url", None)
        row, match = self._both(dict(BASE_SETTINGS), disc)
        self.assertEqual(row["qualification_status"], MANUAL_REVIEW)
        self.assertIn("employee size could not be verified", row["decision_reason"])
        self.assertEqual(match["qualification_status"], MANUAL_REVIEW)

    def test_optional_geography_mismatch_is_manual_review_in_both_paths(self):
        row, match = self._both(dict(BASE_SETTINGS), _company("Headquartered in Berlin, Germany."))
        self.assertEqual(row["qualification_status"], MANUAL_REVIEW)
        self.assertEqual(match["qualification_status"], MANUAL_REVIEW)

    def test_missing_decision_maker_is_manual_review_in_both_paths(self):
        disc = _company()
        disc["prospects"] = []
        disc["candidate_prospects_all"] = []
        row, match = self._both(dict(BASE_SETTINGS), disc)
        self.assertEqual(row["qualification_status"], MANUAL_REVIEW)
        self.assertIn("no decision-maker", row["decision_reason"])
        self.assertEqual(match["qualification_status"], MANUAL_REVIEW)
        self.assertEqual(row["decision_maker_fit_score"], 0)
        self.assertEqual(match["decision_maker_fit_score"], 0)

    def test_unverified_decision_maker_is_manual_review_in_both_paths(self):
        disc = _company()
        unverified = {
            "name": "Rohan Mehta",
            "designation": "COO",
            "verification_status": "UNVERIFIED",
            "source_url": "https://moreretail.in/leadership",
        }
        disc["prospects"] = [unverified]
        disc["candidate_prospects_all"] = [unverified]
        row, match = self._both(dict(BASE_SETTINGS), disc)
        self.assertEqual(row["qualification_status"], MANUAL_REVIEW)
        self.assertIn("unverified", row["decision_reason"])
        self.assertEqual(match["qualification_status"], MANUAL_REVIEW)
        self.assertIn("unverified", match["manual_review_reason"])

    def test_partial_role_alignment_is_manual_review_in_both_paths(self):
        settings = dict(BASE_SETTINGS)
        settings["target_buyer_roles"] = "Operations"
        disc = _company()
        disc["prospects"] = [{
            "name": "Rohan Mehta",
            "designation": "Operations Manager",
            "verification_status": "VERIFIED",
            "source_url": "https://moreretail.in/leadership",
        }]
        row, match = self._both(settings, disc)
        self.assertEqual(row["qualification_status"], MANUAL_REVIEW)
        self.assertIn("Partial title overlap", row["decision_reason"])
        self.assertEqual(match["qualification_status"], MANUAL_REVIEW)

    def test_full_role_alignment_still_qualifies_in_both_paths(self):
        settings = dict(BASE_SETTINGS)
        settings["target_buyer_roles"] = "Operations Manager"
        disc = _company()
        disc["prospects"] = [{
            "name": "Rohan Mehta",
            "designation": "Operations Manager",
            "verification_status": "VERIFIED",
            "source_url": "https://moreretail.in/leadership",
        }]
        row, match = self._both(settings, disc)
        self.assertEqual(row["qualification_status"], QUALIFIED, row["decision_reason"])
        self.assertEqual(match["qualification_status"], QUALIFIED)

    def test_buyer_function_evidence_without_verified_person_cannot_qualify(self):
        disc = _company()
        disc["prospects"] = []
        disc["candidate_prospects_all"] = []
        row, match = self._both(dict(BASE_SETTINGS), disc)
        plausibility = row["score_breakdown"]["buyer_function_plausibility"]
        self.assertEqual(plausibility["score"], 0)
        self.assertEqual(plausibility["max"], 0)
        self.assertEqual(plausibility["status"], "BUYER_FUNCTION_EVIDENCED")
        self.assertEqual(row["decision_maker_fit_score"], 0)
        self.assertNotEqual(row["qualification_status"], QUALIFIED)
        self.assertNotEqual(match["qualification_status"], QUALIFIED)

    def test_different_product_profiles_share_one_policy(self):
        other = {
            "product_name": "ColdTrace",
            "what_it_does": "cold-chain temperature telemetry for pharmaceutical distributors",
            "problems_solved": "temperature excursions during transport",
            "target_industries": "Pharmaceutical Distribution",
            "target_geography": "India",
            "target_buyer_roles": "Head of Supply Chain",
            "min_fit_score": "60",
        }
        first_row, first_match = self._both(dict(BASE_SETTINGS), _company())
        # A second run needs its own database: the first run promoted Rohan Mehta to a Lead,
        # and a duplicate lead would be skipped rather than re-qualified.
        os.unlink(self.tmp.name)
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())
        second_row, second_match = self._both(other, _company())
        self.assertEqual(first_row["qualification_status"], first_match["qualification_status"])
        self.assertEqual(second_row["qualification_status"], second_match["qualification_status"])
        # Different profiles may score the same company differently, but the policy weights
        # and the decision rules stay identical (no product-specific branch).
        self.assertEqual(
            second_row["score_breakdown"]["qualification_policy"]["weights"],
            first_row["score_breakdown"]["qualification_policy"]["weights"],
        )


if __name__ == "__main__":
    unittest.main()
