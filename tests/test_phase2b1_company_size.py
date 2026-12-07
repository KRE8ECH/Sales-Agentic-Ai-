"""Phase 2B.1 — employee size & profile integrity regression tests.

Covers audit findings B1 (size never enforced), B4 (generic vocabulary inflating size fit) and
the size-related part of B11 (unknown vs mismatch). Offline only, product-neutral fixtures.
"""

import copy
import os
import tempfile
import unittest
from typing import Any, Dict

from sales_agent.agents.orchestrator import OutreachOrchestrator
from sales_agent.db import Database
from sales_agent.search.product_intelligence import (
    SIZE_MATCH,
    SIZE_MISMATCH,
    SIZE_UNKNOWN,
    evaluate_company_size,
    extract_employee_count_evidence,
    extract_product_profile,
    parse_company_size_range,
    score_company_fit,
    size_qualification_gate,
)

BASE_SETTINGS = {
    "product_name": "LedgerLoop",
    "what_it_does": "automated inventory reconciliation and replenishment planning for multi-site retailers",
    "problems_solved": "frequent stockouts, excess inventory, manual replenishment planning",
    "target_industries": "Retail",
    "target_geography": "India",
    "target_company_size": "10-500 employees",
    "target_buyer_roles": "COO",
    "min_fit_score": "60",
}

STRONG_COMPANY: Dict[str, Any] = {
    "status": "OK",
    "company_name": "More Retail",
    "domain": "moreretail.in",
    "website": "https://moreretail.in",
    "domain_verified": True,
    "company_identity_verified": True,
    "org_verified": True,
    "industry": "Retail",
    "company_overview": (
        "More Retail operates 200 grocery stores and distribution warehouses across India, "
        "facing frequent stockouts and manual replenishment planning."
    ),
    "business_activities": ["Grocery retail stores and distribution centres"],
    "recent_announcements": [{
        "title": "More Retail expands 200 stores",
        "url": "https://moreretail.in/news",
        "snippet": "More Retail announced store expansion and adopted automated inventory replenishment.",
    }],
    "potential_business_needs": ["prevent stockouts across stores"],
    "sources_retrieved": [
        {
            "url": "https://moreretail.in/about",
            "title": "About",
            "fetched_excerpt": (
                "Headquartered in Mumbai, India; grocery retail stores, distribution warehouses, "
                "stockouts and replenishment"
            ),
        },
        {
            "url": "https://moreretail.in/news",
            "title": "News",
            "fetched_excerpt": "More Retail expansion stores inventory replenishment",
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
}


def _profile(size: str = "10-500 employees") -> Dict[str, Any]:
    settings = dict(BASE_SETTINGS)
    settings["target_company_size"] = size
    return extract_product_profile(settings)


def _features(profile: Dict[str, Any]):
    return profile.get("main_features") or []


class TestParseCompanySizeRange(unittest.TestCase):
    def test_explicit_numeric_range(self):
        rng = parse_company_size_range("10-500 employees")
        self.assertEqual((rng["min"], rng["max"], rng["bounds_source"]), (10, 500, "EXPLICIT"))

    def test_thousands_separator_and_open_ended(self):
        rng = parse_company_size_range("1,000+ employees")
        self.assertEqual((rng["min"], rng["max"], rng["bounds_source"]), (1000, None, "EXPLICIT"))
        up_to = parse_company_size_range("up to 50 employees")
        self.assertEqual((up_to["min"], up_to["max"]), (None, 50))

    def test_range_embedded_in_descriptive_text(self):
        rng = parse_company_size_range("SMB and mid-market (10-500 employees)")
        self.assertEqual((rng["min"], rng["max"], rng["bounds_source"]), (10, 500, "EXPLICIT"))

    def test_bucket_only_is_marked_as_bucket_and_not_mandatory(self):
        rng = parse_company_size_range("mid-market")
        self.assertEqual(rng["bounds_source"], "BUCKET")
        self.assertEqual(rng["bucket"], "mid-market")
        profile = _profile("mid-market")
        evaluation = evaluate_company_size(
            {**STRONG_COMPANY, "employee_count": 5000, "employee_count_source": "wikidata:P1128"},
            profile,
        )
        self.assertEqual(evaluation["status"], SIZE_MISMATCH)
        self.assertFalse(evaluation["mandatory"], "conventional bucket bounds never hard-reject")
        self.assertEqual(size_qualification_gate(evaluation)[0], "CONTINUE")

    def test_empty_description_has_no_bounds(self):
        rng = parse_company_size_range("")
        self.assertEqual((rng["min"], rng["max"], rng["bounds_source"]), (None, None, "NONE"))


class TestEvaluateCompanySize(unittest.TestCase):
    def setUp(self):
        self.profile = _profile()

    def test_in_range_count_is_match(self):
        evaluation = evaluate_company_size(
            {"employee_count": 120, "employee_count_source": "wikidata:P1128"}, self.profile
        )
        self.assertEqual(evaluation["status"], SIZE_MATCH)
        self.assertEqual(evaluation["count"], 120)
        self.assertEqual(evaluation["source"], "wikidata:P1128")
        self.assertTrue(evaluation["mandatory"])
        self.assertEqual(size_qualification_gate(evaluation)[0], "CONTINUE")

    def test_below_range_count_is_mismatch(self):
        evaluation = evaluate_company_size(
            {"employee_count": 4, "employee_count_source": "wikidata:P1128"}, self.profile
        )
        self.assertEqual(evaluation["status"], SIZE_MISMATCH)
        self.assertEqual(size_qualification_gate(evaluation)[0], "REJECT")

    def test_above_range_count_is_mismatch(self):
        evaluation = evaluate_company_size(
            {"employee_count": 25000, "employee_count_source": "wikidata:P1128"}, self.profile
        )
        self.assertEqual(evaluation["status"], SIZE_MISMATCH)
        self.assertEqual(size_qualification_gate(evaluation)[0], "REJECT")

    def test_missing_count_is_unknown_and_never_rejected(self):
        evaluation = evaluate_company_size({"company_overview": "stores"}, self.profile)
        self.assertEqual(evaluation["status"], SIZE_UNKNOWN)
        self.assertEqual(size_qualification_gate(evaluation)[0], "MANUAL_REVIEW")

    def test_unreliable_count_is_unknown(self):
        no_source = evaluate_company_size({"employee_count": 9000}, self.profile)
        self.assertEqual(no_source["status"], SIZE_UNKNOWN)
        self.assertIn("no verifiable source", no_source["reason"].lower())

        estimated = evaluate_company_size(
            {"employee_count": 9000, "employee_count_source": "estimated from LinkedIn"}, self.profile
        )
        self.assertEqual(estimated["status"], SIZE_UNKNOWN)

        invalid = evaluate_company_size(
            {"employee_count": 0, "employee_count_source": "wikidata:P1128"}, self.profile
        )
        self.assertEqual(invalid["status"], SIZE_UNKNOWN)

    def test_source_url_and_confidence_preserved(self):
        evaluation = evaluate_company_size(
            {
                "employee_count": "1,200",
                "employee_count_source": "wikidata:P1128",
                "employee_count_url": "https://www.wikidata.org/wiki/Q1",
            },
            _profile("1000-5000 employees"),
        )
        self.assertEqual(evaluation["status"], SIZE_MATCH)
        self.assertEqual(evaluation["count"], 1200)
        self.assertEqual(evaluation["source_url"], "https://www.wikidata.org/wiki/Q1")
        self.assertGreaterEqual(evaluation["confidence"], 0.9)

    def test_no_configured_range_is_unknown(self):
        evaluation = evaluate_company_size(
            {"employee_count": 120, "employee_count_source": "wikidata:P1128"},
            _profile(""),
        )
        self.assertEqual(evaluation["status"], SIZE_UNKNOWN)


class TestSizeScoring(unittest.TestCase):
    def _company(self, **extra) -> Dict[str, Any]:
        company = copy.deepcopy(STRONG_COMPANY)
        company.pop("prospects", None)
        company.pop("verified_facts", None)
        company.update(extra)
        return company

    def test_generic_vocabulary_does_not_increase_profile_points(self):
        plain = self._company(
            company_overview="More Retail runs regional operations.",
            business_activities=["Regional operations"],
            recent_announcements=[],
        )
        vocabulary = copy.deepcopy(plain)
        vocabulary["company_overview"] = (
            "More Retail runs stores, warehouses, branches, outlets, locations and employees."
        )
        profile = _profile()
        plain_score = score_company_fit(plain, _features(profile), product_profile=profile)
        vocab_score = score_company_fit(vocabulary, _features(profile), product_profile=profile)
        self.assertEqual(
            plain_score["score_breakdown"]["company_profile_match"]["score"],
            vocab_score["score_breakdown"]["company_profile_match"]["score"],
            "employees/warehouses/stores/branches must not earn size points",
        )
        self.assertEqual(plain_score["size_evaluation"]["status"], SIZE_UNKNOWN)
        self.assertEqual(vocab_score["size_evaluation"]["status"], SIZE_UNKNOWN)
        self.assertEqual(vocab_score["score_breakdown"]["company_size_fit"]["score"], 0)

    def test_evidenced_match_adds_five_points_and_unknown_adds_none(self):
        profile = _profile()
        unknown = score_company_fit(self._company(), _features(profile), product_profile=profile)
        matched = score_company_fit(
            self._company(employee_count=120, employee_count_source="wikidata:P1128"),
            _features(profile),
            product_profile=profile,
        )
        self.assertEqual(unknown["score_breakdown"]["company_size_fit"]["score"], 0)
        self.assertEqual(matched["score_breakdown"]["company_size_fit"]["score"], 5)
        self.assertEqual(
            matched["score_breakdown"]["company_profile_match"]["score"]
            - unknown["score_breakdown"]["company_profile_match"]["score"],
            5,
        )

    def test_size_component_is_mathematically_consistent(self):
        profile = _profile()
        fit = score_company_fit(
            self._company(employee_count=120, employee_count_source="wikidata:P1128"),
            _features(profile),
            product_profile=profile,
        )
        breakdown = fit["score_breakdown"]
        components = (
            breakdown["industry_match"]["score"]
            + breakdown["product_capability_match"]["score"]
            + breakdown["problem_relevance"]["score"]
            + breakdown["company_profile_match"]["score"]
            + breakdown["geographic_fit"]["score"]
        )
        self.assertLessEqual(breakdown["company_size_fit"]["score"], breakdown["company_profile_match"]["max"])
        self.assertEqual(
            fit["company_fit_score"], min(100, round(components * 100 / 85)),
            "company score must equal the component sum over the 85-point company scale",
        )
        # The compatibility `fit_score` without prospect context is the company score (pre-existing
        # B8 behaviour, out of scope here); only the size component's contribution is asserted.
        self.assertEqual(fit["overall_qualification_score"], min(55, round(0.75 * fit["company_fit_score"])))

    def test_same_count_different_profiles(self):
        company = self._company(employee_count=250, employee_count_source="wikidata:P1128")
        wide = _profile("10-500 employees")
        narrow = _profile("1-50 employees")
        wide_eval = evaluate_company_size(company, wide)
        narrow_eval = evaluate_company_size(company, narrow)
        self.assertEqual(wide_eval["status"], SIZE_MATCH)
        self.assertEqual(narrow_eval["status"], SIZE_MISMATCH)
        self.assertEqual(size_qualification_gate(narrow_eval)[0], "REJECT")
        self.assertEqual(size_qualification_gate(wide_eval)[0], "CONTINUE")


class TestEmployeeCountEvidence(unittest.TestCase):
    def test_explicit_statement_is_extracted_with_source(self):
        evidence = extract_employee_count_evidence([
            {
                "url": "https://moreretail.in/about",
                "fetched_text": "More Retail employs 1,200 employees across its store network.",
            }
        ])
        self.assertEqual(evidence["count"], 1200)
        self.assertEqual(evidence["source"], "company_page_text")
        self.assertEqual(evidence["source_url"], "https://moreretail.in/about")

    def test_absent_or_vocabulary_only_text_yields_nothing(self):
        self.assertEqual(extract_employee_count_evidence([
            {"url": "https://x.example", "fetched_text": "A large enterprise with warehouses and stores."}
        ]), {})
        self.assertEqual(extract_employee_count_evidence([]), {})

    def test_numeric_noise_without_employee_statement_is_ignored(self):
        self.assertEqual(extract_employee_count_evidence([
            {"url": "https://x.example", "fetched_text": "Founded in 1998, opened 12 stores in 2024."}
        ]), {})


# ------------------------------------------------------- qualification outcomes


class _OfflineLLM:
    last_fallback_reason = ""

    def is_connected(self) -> bool:
        return False

    def generate_json(self, *args, **kwargs) -> Dict[str, Any]:
        return {}

    def generate_text(self, *args, **kwargs) -> str:
        return ""


class TestSizeQualificationOutcomes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orch = OutreachOrchestrator(db=Database(self.tmp.name), ollama=_OfflineLLM())
        self.orch.db.save_product_settings(dict(BASE_SETTINGS))

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def _run(self, employee_count=None, employee_count_source=""):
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
        if employee_count is not None:
            candidate["employee_count"] = employee_count
            candidate["employee_count_source"] = employee_count_source

        def fake_generate(**kwargs):
            self.orch.discovery_engine.last_match_diagnostics = {
                "status": "OK",
                "search_status": "SUCCESS",
                "errors": [],
            }
            return [candidate]

        def fake_discover(*args, **kwargs):
            return copy.deepcopy(STRONG_COMPANY)

        self.orch.discovery_engine._generate_dynamic_candidates_for_product = fake_generate
        self.orch.discovery_engine.discover = fake_discover
        result = self.orch._run_autonomous_discovery_impl()
        rows = result["qualified"] + result["manual_review"] + result["rejected"]
        self.assertTrue(rows, "the candidate must be accounted for in exactly one bucket")
        return result, rows[0]

    def test_confirmed_match_can_still_qualify(self):
        _result, row = self._run(employee_count=120, employee_count_source="wikidata:P1128")
        self.assertEqual(row["qualification_status"], "QUALIFIED", row["decision_reason"])
        self.assertEqual(row["score_breakdown"]["company_size_fit"]["status"], SIZE_MATCH)
        self.assertEqual(row["score_breakdown"]["company_size_fit"]["count"], 120)

    def test_confirmed_mismatch_is_rejected(self):
        _result, row = self._run(employee_count=9000, employee_count_source="wikidata:P1128")
        self.assertEqual(row["qualification_status"], "REJECTED")
        self.assertIn("employee size is outside the configured ICP range", row["decision_reason"])
        self.assertEqual(row["score_breakdown"]["company_size_fit"]["status"], SIZE_MISMATCH)

    def test_unknown_size_goes_to_manual_review_not_rejection(self):
        _result, row = self._run()
        self.assertEqual(row["qualification_status"], "MANUAL_REVIEW")
        self.assertIn("employee size could not be verified", row["decision_reason"])
        self.assertEqual(row["score_breakdown"]["company_size_fit"]["status"], SIZE_UNKNOWN)

    def test_unreliable_count_is_review_not_rejection(self):
        _result, row = self._run(employee_count=9000, employee_count_source="estimated")
        self.assertEqual(row["qualification_status"], "MANUAL_REVIEW")
        self.assertEqual(row["score_breakdown"]["company_size_fit"]["status"], SIZE_UNKNOWN)


if __name__ == "__main__":
    unittest.main()
