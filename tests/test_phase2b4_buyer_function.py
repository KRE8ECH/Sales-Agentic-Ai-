"""Phase 2B.4 — buyer-function plausibility and role-alignment precision tests.

Audit findings B6 (no company-level buyer-function signal) and B7 (generic container/partial
title overlap awarded a perfect role match). Offline, product-neutral fixtures.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict, Optional

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.product_intelligence import (
    BUYER_FUNCTION_EVIDENCED,
    BUYER_FUNCTION_NOT_EVIDENCED,
    BUYER_FUNCTION_UNKNOWN,
    ROLE_ALIGNMENT_FULL,
    ROLE_ALIGNMENT_PARTIAL,
    ROLE_ALIGNMENT_WEAK,
    buyer_function_departments,
    evaluate_buyer_function,
    evaluate_role_alignment,
    extract_product_profile,
    score_company_fit,
)

BASE_SETTINGS: Dict[str, Any] = {
    "product_name": "LedgerLoop",
    "what_it_does": "automated inventory reconciliation and replenishment planning for retailers",
    "problems_solved": "frequent stockouts, excess inventory, manual replenishment planning",
    "target_industries": "Retail",
    "target_geography": "India",
    "target_company_size": "10-500 employees",
    "target_buyer_roles": "COO",
    "min_fit_score": "60",
}


def _profile(
    roles: Optional[str] = None,
    what_it_does: Optional[str] = None,
    problems: Optional[str] = None,
) -> Dict[str, Any]:
    settings = dict(BASE_SETTINGS)
    if roles is not None:
        settings["target_buyer_roles"] = roles
    if what_it_does is not None:
        settings["what_it_does"] = what_it_does
    if problems is not None:
        settings["problems_solved"] = problems
    return extract_product_profile(settings)


def _company(
    overview: str,
    activities: Optional[list] = None,
    announcements: Optional[list] = None,
    sources: Optional[list] = None,
    prospects: Optional[list] = None,
) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "company_name": "Northwind Foods",
        "company_overview": overview,
        "business_activities": activities or [],
        "recent_announcements": announcements or [],
        "sources_retrieved": (
            sources
            if sources is not None
            else [{"url": "https://nw.example/about", "title": "About", "fetched_excerpt": overview}]
        ),
        "source_provenance": {"fetched_webpages": 1},
        "domain": "nw.example",
        "domain_verified": True,
    }
    if prospects is not None:
        data["prospects"] = prospects
    return data


class TestBuyerFunctionEvidence(unittest.TestCase):
    def test_function_evidenced_from_business_activity(self):
        ev = evaluate_buyer_function(
            _company(
                "A regional food wholesaler.",
                activities=["Runs distribution warehouses and inventory replenishment across depots."],
            ),
            _profile(),
        )
        self.assertEqual(ev["status"], BUYER_FUNCTION_EVIDENCED, ev["reason"])
        self.assertIn("supply_chain", ev["functions"])
        self.assertTrue(ev["evidence"])
        self.assertEqual(ev["evidence"][0]["source_type"], "business_activity")
        self.assertGreater(ev["evidence"][0]["confidence"], 0.0)
        self.assertIn("plausibility", ev["reason"].lower())

    def test_function_evidenced_from_company_page(self):
        ev = evaluate_buyer_function(
            _company("Operates 40 grocery stores supported by a regional supply chain team."),
            _profile(),
        )
        self.assertEqual(ev["status"], BUYER_FUNCTION_EVIDENCED, ev["reason"])
        self.assertEqual(ev["evidence"][0]["source_url"], "https://nw.example/about")

    def test_function_not_evidenced_when_primary_evidence_lacks_it(self):
        ev = evaluate_buyer_function(
            _company("Designs wedding invitations and greeting cards.", activities=["Greeting card design"]),
            _profile(),
        )
        self.assertEqual(ev["status"], BUYER_FUNCTION_NOT_EVIDENCED, ev["reason"])
        self.assertEqual(ev["evidence"], [])
        self.assertIn("absence of evidence", ev["reason"].lower())

    def test_function_unknown_without_primary_evidence(self):
        ev = evaluate_buyer_function(
            _company(
                "",
                sources=[],
                announcements=[{
                    "title": "Warehouse expansion announced",
                    "url": "https://news.example/warehouse",
                    "snippet": "Warehouse expansion and logistics investment.",
                }],
            ),
            _profile(),
        )
        self.assertEqual(ev["status"], BUYER_FUNCTION_UNKNOWN, ev["reason"])
        self.assertIn("no primary company evidence", ev["reason"].lower())

    def test_configurable_departments_follow_configured_buyer_roles(self):
        ops_departments = buyer_function_departments(_profile())
        sec_departments = buyer_function_departments(
            _profile(
                roles="CISO",
                what_it_does="continuous SOC2 compliance auditing and vulnerability remediation",
                problems="manual compliance audits",
            )
        )
        self.assertIn("Operations & Supply Chain", ops_departments)
        self.assertIn("Security & Compliance", sec_departments)
        self.assertNotEqual(ops_departments, sec_departments)

    def test_different_profiles_require_different_functions(self):
        ops = evaluate_buyer_function(_company("Runs distribution warehouses."), _profile())
        sec = evaluate_buyer_function(
            _company("Runs distribution warehouses."),
            _profile(
                roles="CISO",
                what_it_does="security operations and incident response",
                problems="breach detection",
            ),
        )
        self.assertEqual(ops["status"], BUYER_FUNCTION_EVIDENCED)
        self.assertNotEqual(sec["status"], BUYER_FUNCTION_EVIDENCED)


class TestBuyerFunctionIsNotDecisionMaker(unittest.TestCase):
    def _fit(self, company: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
        return score_company_fit(company, profile.get("main_features") or [], product_profile=profile)

    def test_function_evidence_without_person_never_creates_decision_maker(self):
        profile = _profile()
        company = _company(
            "Operates grocery stores and distribution warehouses, facing frequent stockouts.",
            activities=["Grocery retail stores and distribution centres"],
        )
        fit = self._fit(company, profile)
        self.assertEqual(fit["buyer_function_evaluation"]["status"], BUYER_FUNCTION_EVIDENCED)
        self.assertEqual(fit["decision_maker_fit_score"], 0)
        self.assertFalse(fit["buyer_verified"])
        self.assertEqual(fit["role_alignment_evaluation"]["level"], "NONE")
        bf = fit["score_breakdown"]["buyer_function_plausibility"]
        self.assertEqual(bf["score"], 0)
        self.assertEqual(bf["status"], BUYER_FUNCTION_EVIDENCED)
        self.assertLessEqual(fit["overall_qualification_score"], 55)

    def test_verified_relevant_role_scores_full_alignment(self):
        profile = _profile()
        company = _company(
            "Operates grocery stores and distribution warehouses, facing frequent stockouts.",
            prospects=[{
                "name": "Asha Rao",
                "designation": "Chief Operating Officer",
                "verification_status": "VERIFIED",
                "source_url": "https://nw.example/team",
            }],
        )
        fit = self._fit(company, profile)
        dm = fit["score_breakdown"]["decision_maker_relevance"]
        self.assertEqual(dm["level"], ROLE_ALIGNMENT_FULL)
        self.assertEqual(dm["score"], 15)
        self.assertEqual(fit["decision_maker_fit_score"], 100)
        self.assertTrue(fit["buyer_verified"])

    def test_verified_unrelated_role_scores_low_alignment(self):
        profile = _profile()
        company = _company(
            "Operates grocery stores and distribution warehouses.",
            prospects=[{
                "name": "Nina Alvarez",
                "designation": "Marketing Director",
                "verification_status": "VERIFIED",
                "source_url": "https://nw.example/team",
            }],
        )
        fit = self._fit(company, profile)
        dm = fit["score_breakdown"]["decision_maker_relevance"]
        self.assertEqual(dm["level"], ROLE_ALIGNMENT_WEAK)
        self.assertEqual(dm["score"], 3)
        self.assertLess(fit["decision_maker_fit_score"], 30)

    def test_job_board_only_role_evidence_scores_zero(self):
        profile = _profile()
        company = _company(
            "Operates grocery stores and distribution warehouses.",
            prospects=[{
                "name": "Nina Alvarez",
                "designation": "COO",
                "verification_status": "VERIFIED",
                "source_url": "https://www.naukri.com/job/12345",
            }],
        )
        fit = self._fit(company, profile)
        dm = fit["score_breakdown"]["decision_maker_relevance"]
        self.assertEqual(dm["score"], 0)
        self.assertIn("job board", dm["reason"].lower())


class TestRoleAlignmentPrecision(unittest.TestCase):
    def _eval(self, target: str, prospect: str) -> Dict[str, Any]:
        return evaluate_role_alignment(
            prospect_role=prospect,
            verification_status="VERIFIED",
            target_roles=[target],
            role_hints=[],
            has_explicit_target_roles=True,
        )

    def test_bare_operations_target_is_partial_for_operations_manager(self):
        ev = self._eval("Operations", "Operations Manager")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_PARTIAL)
        self.assertEqual(ev["score"], 10)
        self.assertLess(ev["score"], 15)
        self.assertIn("without a seniority level", ev["reason"].lower())

    def test_bare_sales_target_is_partial_for_vp_sales(self):
        ev = self._eval("Sales", "VP Sales")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_PARTIAL)
        self.assertLess(ev["score"], 15)

    def test_generic_container_title_never_scores_full(self):
        ev = self._eval("VP Sales", "Manager")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_WEAK)
        self.assertEqual(ev["score"], 3)
        self.assertIn("container", ev["reason"].lower())

    def test_c_level_abbreviation_equivalent_is_full(self):
        ev = self._eval("COO", "Chief Operating Officer")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_FULL)
        self.assertEqual(ev["score"], 15)

    def test_vp_abbreviation_and_punctuation_is_full(self):
        ev = self._eval("VP Sales", "Vice President, Sales")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_FULL)
        self.assertEqual(ev["score"], 15)

    def test_adjacent_seniority_equivalence_is_full(self):
        ev = self._eval("VP Supply Chain", "Head of Supply Chain")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_FULL)
        self.assertEqual(ev["score"], 15)

    def test_lower_seniority_same_function_is_partial(self):
        ev = self._eval("VP Sales", "Sales Manager")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_PARTIAL)
        self.assertEqual(ev["score"], 10)

    def test_function_without_seniority_is_partial(self):
        ev = self._eval("Operations Manager", "Operations")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_PARTIAL)
        self.assertEqual(ev["score"], 10)

    def test_unrelated_function_is_low_alignment(self):
        ev = self._eval("COO", "Marketing Director")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_WEAK)
        self.assertEqual(ev["score"], 3)

    def test_ceo_target_does_not_give_full_points_to_below_seniority_role(self):
        ev = self._eval("CEO", "VP Sales")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_PARTIAL)
        self.assertLess(ev["score"], 15)

    def test_exact_target_match_is_full(self):
        ev = self._eval("Head of Supply Chain", "Head of Supply Chain")
        self.assertEqual(ev["level"], ROLE_ALIGNMENT_FULL)
        self.assertEqual(ev["score"], 15)


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


def _strong_company(designation: str) -> Dict[str, Any]:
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
        "sources_retrieved": [{
            "url": "https://moreretail.in/about",
            "title": "About",
            "fetched_excerpt": (
                "Headquartered in Mumbai, India; grocery retail stores, distribution warehouses, "
                "stockouts and replenishment. Employs 120 employees."
            ),
        }],
        "source_provenance": {"fetched_webpages": 1, "live_search_snippets": 1},
        "employee_count": 120,
        "employee_count_source": "wikidata:P1128",
        "employee_count_url": "https://moreretail.in/about",
        "prospects": [{
            "name": "Asha Rao",
            "designation": designation,
            "verification_status": "VERIFIED",
            "source_url": "https://moreretail.in/team",
            "source_title": "Team",
        }],
        "verified_facts": [{"fact": "Operates grocery stores", "source_url": "https://moreretail.in/about"}],
        "verification_status": "VERIFIED",
    }


class TestRoleAlignmentPolicyConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _stub(self, target_role: str, prospect_role: str):
        settings = dict(BASE_SETTINGS)
        settings["target_buyer_roles"] = target_role
        self.orch.db.save_product_settings(settings)
        disc = _strong_company(prospect_role)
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

    def test_partial_title_overlap_is_manual_review_in_both_paths(self):
        self._stub("Operations", "Operations Manager")
        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "MANUAL_REVIEW", rows[0]["decision_reason"])
        self.assertIn("partial", rows[0]["decision_reason"].lower())
        self.assertEqual(
            rows[0]["score_breakdown"]["decision_maker_relevance"]["level"],
            ROLE_ALIGNMENT_PARTIAL,
        )

        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertNotEqual(matches[0]["qualification_status"], "QUALIFIED")
        self.assertEqual(matches[0]["qualification_status"], "MANUAL_REVIEW")

    def test_full_role_match_still_qualifies_in_both_paths(self):
        self._stub("Operations Manager", "Operations Manager")
        run = self.orch._run_autonomous_discovery_impl()
        rows = run["qualified"] + run["manual_review"] + run["rejected"]
        self.assertEqual(rows[0]["qualification_status"], "QUALIFIED", rows[0]["decision_reason"])
        self.assertEqual(
            rows[0]["score_breakdown"]["decision_maker_relevance"]["level"],
            ROLE_ALIGNMENT_FULL,
        )

        matches = self.orch.match_companies_for_product(custom_companies=["More Retail"])
        self.assertEqual(matches[0]["qualification_status"], "QUALIFIED")


if __name__ == "__main__":
    unittest.main()
