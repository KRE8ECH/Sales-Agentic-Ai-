"""Unified, product-neutral qualification policy (Phase 2B.5 / audit B8).

Every qualification decision in this project is produced here, so autonomous discovery
(``OutreachOrchestrator._run_autonomous_discovery_impl``) and interactive product matching
(``CompanyDiscoveryEngine.auto_match_companies_for_product``) cannot diverge.

Score model
-----------
Two independent dimensions are kept separate and are never merged into one opaque number:

* ``company_fit_score`` (0-100): problem relevance, product capability match, industry,
  company profile/evidence and geography.
* ``decision_maker_fit_score`` (0-100): verified person + role alignment (0 when no person
  is verified, and never inflated by buyer-function plausibility).

The single final-score formula (see :func:`combine_fit_scores`) is::

    overall = round(0.75 * company_fit_score + 0.25 * decision_maker_fit_score)   # verified person
    overall = min(55, round(0.75 * company_fit_score))                           # no verified person

The 55-point cap is what prevents a high company score from auto-qualifying without a
verified decision-maker; a company with no evidenced problem/capability match is capped at
32. Buyer-function plausibility is an explanatory signal only: it contributes zero points
and can never change a status on its own.

Decision states
---------------
``QUALIFIED`` / ``MANUAL_REVIEW`` / ``REJECTED`` are preserved exactly as before.

Evidence semantics
------------------
Missing/unknown evidence is never treated as a mismatch and never as a match:

* unknown mandatory dimension -> ``MANUAL_REVIEW``
* confirmed mismatch on a mandatory dimension -> ``REJECTED``
* confirmed mismatch on an optional dimension -> ``MANUAL_REVIEW``
* company identity / evidence that could not be verified -> ``MANUAL_REVIEW``
* confirmed low fit (score band) -> ``REJECTED``
"""

from typing import Any, Dict, Iterable, List, Optional

QUALIFIED = "QUALIFIED"
MANUAL_REVIEW = "MANUAL_REVIEW"
REJECTED = "REJECTED"

GATE_CONTINUE = "CONTINUE"
GATE_REVIEW = "MANUAL_REVIEW"
GATE_REJECT = "REJECT"

# Decision-maker evidence states (missing evidence vs unverified vs verified).
MISSING_DECISION_MAKER = "MISSING_DECISION_MAKER"
UNVERIFIED_DECISION_MAKER = "UNVERIFIED_DECISION_MAKER"
VERIFIED_DECISION_MAKER = "VERIFIED_DECISION_MAKER"

# Mirrors ``product_intelligence.ROLE_ALIGNMENT_FULL``; only a FULL alignment can qualify
# when explicit buyer roles are configured. Partial title overlap is never verified alignment.
ROLE_ALIGNMENT_FULL = "FULL"

# Final-score weights (documented above and asserted by the Phase 2B.5 tests).
COMPANY_FIT_WEIGHT = 0.75
DECISION_MAKER_FIT_WEIGHT = 0.25

# Caps applied when no verified decision-maker exists.
NO_DECISION_MAKER_OVERALL_CAP = 55
NO_DECISION_MAKER_ZERO_EVIDENCE_CAP = 32

# Threshold bands (relative to the configured ``min_fit_score``).
MIN_ABSOLUTE_SCORE = 25          # overall floor never drops below this
MIN_SCORE_GAP = 20               # overall < max(25, min_fit_score - 20) -> rejected
COMPANY_ONLY_MIN_SCORE = 40      # company-only floor never drops below this
COMPANY_ONLY_SCORE_GAP = 18      # company < max(40, min_fit_score - 18) -> rejected


def clamp_score(value: Any) -> int:
    """Coerce any score-ish value into a 0-100 integer."""
    try:
        return max(0, min(100, int(round(float(value or 0)))))
    except (TypeError, ValueError):
        return 0


def combine_fit_scores(
    company_fit_score: Any,
    decision_maker_fit_score: Any = 0,
    *,
    zero_requirement_evidence: bool = False,
) -> int:
    """The one final-score formula used by every qualification path.

    ``zero_requirement_evidence`` marks a company with no evidenced problem relevance and
    no evidenced capability match; such companies are capped at 32 rather than 55.
    """
    company = clamp_score(company_fit_score)
    buyer = clamp_score(decision_maker_fit_score)
    if buyer > 0:
        return min(
            100,
            int(round(COMPANY_FIT_WEIGHT * company + DECISION_MAKER_FIT_WEIGHT * buyer)),
        )
    cap = (
        NO_DECISION_MAKER_ZERO_EVIDENCE_CAP
        if zero_requirement_evidence
        else NO_DECISION_MAKER_OVERALL_CAP
    )
    return min(cap, int(round(COMPANY_FIT_WEIGHT * company)))


def qualification_thresholds(min_fit_score: Any = 60) -> Dict[str, int]:
    """Expose the derived thresholds so diagnostics can explain a decision."""
    minimum = clamp_score(min_fit_score)
    return {
        "min_fit_score": minimum,
        "overall_reject_floor": max(MIN_ABSOLUTE_SCORE, minimum - MIN_SCORE_GAP),
        "company_only_reject_floor": max(
            COMPANY_ONLY_MIN_SCORE, minimum - COMPANY_ONLY_SCORE_GAP
        ),
    }


def _first_blocking_gate(
    size_gate: str,
    size_reason: str,
    geography_gate: str,
    geography_reason: str,
    industry_gate: str,
    industry_reason: str,
    action: str,
) -> Optional[Dict[str, str]]:
    for dimension, gate, reason in (
        ("size", size_gate, size_reason),
        ("geography", geography_gate, geography_reason),
        ("industry", industry_gate, industry_reason),
    ):
        if (gate or GATE_CONTINUE) == action:
            return {"dimension": dimension, "action": action, "reason": reason or ""}
    return None


def evaluate_qualification(
    *,
    company_fit_score: Any = 0,
    decision_maker_fit_score: Any = 0,
    overall_qualification_score: Any = None,
    min_fit_score: Any = 60,
    excluded: bool = False,
    exclusion_reason: str = "",
    person_hard_mismatch: bool = False,
    person_hard_mismatch_reasons: Optional[Iterable[str]] = None,
    company_evidence_verified: bool = False,
    company_verified: bool = False,
    decision_maker_state: str = MISSING_DECISION_MAKER,
    decision_maker_role: str = "",
    buyer_verified: bool = False,
    confidence_label: str = "",
    confidence: float = 0.0,
    size_gate: str = GATE_CONTINUE,
    size_gate_reason: str = "",
    geography_gate: str = GATE_CONTINUE,
    geography_gate_reason: str = "",
    industry_gate: str = GATE_CONTINUE,
    industry_gate_reason: str = "",
    explicit_buyer_roles: bool = False,
    role_alignment_level: str = "",
    role_alignment_reason: str = "",
    evidence_pages: int = 0,
    verified_facts: int = 0,
    buyer_function_status: str = "",
) -> Dict[str, Any]:
    """Apply the shared policy and return a status plus its full explanation.

    The returned dict is JSON-serialisable so both paths can persist it with the candidate
    (``score_breakdown.qualification_policy``) for review/diagnostics.
    """
    company = clamp_score(company_fit_score)
    buyer = clamp_score(decision_maker_fit_score)
    overall = (
        combine_fit_scores(company, buyer)
        if overall_qualification_score is None
        else clamp_score(overall_qualification_score)
    )
    thresholds = qualification_thresholds(min_fit_score)
    minimum = thresholds["min_fit_score"]
    overall_floor = thresholds["overall_reject_floor"]
    company_only_floor = thresholds["company_only_reject_floor"]
    state = decision_maker_state or MISSING_DECISION_MAKER

    status = ""
    reason = ""

    reject_gate = _first_blocking_gate(
        size_gate, size_gate_reason,
        geography_gate, geography_gate_reason,
        industry_gate, industry_gate_reason,
        GATE_REJECT,
    )
    review_gate = _first_blocking_gate(
        size_gate, size_gate_reason,
        geography_gate, geography_gate_reason,
        industry_gate, industry_gate_reason,
        GATE_REVIEW,
    )

    if excluded:
        status = REJECTED
        reason = exclusion_reason or "Excluded by configured product filters."
    elif person_hard_mismatch:
        status = REJECTED
        reason = "; ".join(
            [str(r) for r in (person_hard_mismatch_reasons or []) if str(r).strip()]
        ) or "Decision-maker identity does not match the company."
    elif reject_gate:
        status = REJECTED
        reason = f"Rejected: {reject_gate['reason'] or reject_gate['dimension'] + ' constraint failed'}."
    elif confidence_label == "INSUFFICIENT_EVIDENCE" or not company_evidence_verified:
        # Unknown evidence is not a mismatch: it is held for a human, never auto-rejected.
        status = MANUAL_REVIEW
        if not company_evidence_verified:
            reason = (
                "Requires manual review: company identity and primary business evidence "
                "could not be verified."
            )
        else:
            reason = (
                "Requires manual review: available evidence is insufficient to evaluate this "
                "company objectively (no silent rejection)."
            )
    elif state != VERIFIED_DECISION_MAKER:
        if company < company_only_floor:
            status = REJECTED
            reason = (
                f"Rejected: company fit {company}/100 is below the plausible ICP floor "
                f"({company_only_floor}/100) and no verified decision-maker was identified."
            )
        else:
            status = MANUAL_REVIEW
            if state == UNVERIFIED_DECISION_MAKER:
                reason = (
                    "Requires manual review: a decision-maker candidate was found but their "
                    "identity and role are unverified (0 buyer points awarded)."
                )
            else:
                reason = (
                    "Requires manual review: no decision-maker matching the configured buyer "
                    "roles was identified (0 buyer points awarded)."
                )
    elif overall < overall_floor:
        status = REJECTED
        reason = (
            f"Low product/ICP fit (Company {company}/100, Buyer {buyer}/100, "
            f"Overall {overall}/100 < {overall_floor}/100): confirmed low relevance."
        )
    elif review_gate:
        status = MANUAL_REVIEW
        reason = f"Requires manual review: {review_gate['reason'] or review_gate['dimension'] + ' could not be confirmed'}."
    elif not company_verified:
        status = MANUAL_REVIEW
        reason = "Requires manual review: company legal/brand identity or official domain is unverified."
    elif confidence_label == "LOW":
        status = MANUAL_REVIEW
        reason = (
            f"Requires manual review: evidence confidence is LOW ({float(confidence or 0):.2f}); "
            "cannot auto-qualify."
        )
    elif not buyer_verified or buyer == 0:
        status = MANUAL_REVIEW
        reason = (
            f"Requires manual review: decision-maker identity/role is not verified "
            f"(Company {company}/100, Buyer {buyer}/100, Overall {overall}/100)."
        )
    elif explicit_buyer_roles and role_alignment_level != ROLE_ALIGNMENT_FULL:
        status = MANUAL_REVIEW
        reason = (
            f"Requires manual review: {role_alignment_reason or 'verified role does not fully match configured buyer roles'} "
            "Partial title overlap is not treated as verified role alignment."
        )
    elif company < minimum or overall < minimum:
        status = MANUAL_REVIEW
        reason = (
            f"Requires manual review: Company {company}/100, Buyer {buyer}/100, "
            f"Overall {overall}/100 below minimum threshold {minimum}/100."
        )
    elif int(evidence_pages or 0) == 0 and int(verified_facts or 0) == 0:
        status = MANUAL_REVIEW
        reason = (
            f"Requires manual review: only unverified search snippets were available "
            f"(Overall {overall}/100)."
        )
    else:
        status = QUALIFIED
        reason = (
            f"Qualified (Company {company}/100, Buyer {buyer}/100, Overall {overall}/100 "
            f">= {minimum}/100) & verified role '{decision_maker_role}'."
        )

    rejection_reasons: List[str] = []
    manual_review_reasons: List[str] = []
    if excluded:
        rejection_reasons.append(exclusion_reason or "Excluded by configured product filters.")
    if person_hard_mismatch:
        rejection_reasons.extend(
            [str(r) for r in (person_hard_mismatch_reasons or []) if str(r).strip()]
        )
    if reject_gate:
        rejection_reasons.append(reject_gate["reason"] or f"{reject_gate['dimension']} mismatch")
    if not company_evidence_verified:
        manual_review_reasons.append("company identity/primary evidence unverified")
    if confidence_label == "INSUFFICIENT_EVIDENCE":
        manual_review_reasons.append("insufficient evidence")
    if state != VERIFIED_DECISION_MAKER:
        manual_review_reasons.append(
            "decision-maker unverified" if state == UNVERIFIED_DECISION_MAKER
            else "decision-maker missing"
        )
    if review_gate:
        manual_review_reasons.append(
            review_gate["reason"] or f"{review_gate['dimension']} unconfirmed"
        )
    if confidence_label == "LOW":
        manual_review_reasons.append("low evidence confidence")
    if explicit_buyer_roles and role_alignment_level != ROLE_ALIGNMENT_FULL:
        manual_review_reasons.append("role alignment is not full")
    if company < minimum or overall < minimum:
        manual_review_reasons.append(
            f"below minimum fit threshold {minimum}/100"
        )
    if int(evidence_pages or 0) == 0 and int(verified_facts or 0) == 0:
        manual_review_reasons.append("snippet-only evidence")
    if status == REJECTED and reason not in rejection_reasons:
        rejection_reasons.append(reason)
    if status == MANUAL_REVIEW and reason not in manual_review_reasons:
        manual_review_reasons.append(reason)

    return {
        "status": status,
        "reason": reason,
        "rejection_reasons": rejection_reasons,
        "manual_review_reasons": manual_review_reasons,
        "scores": {
            "company_fit_score": company,
            "decision_maker_fit_score": buyer,
            "overall_qualification_score": overall,
            **thresholds,
        },
        "weights": {
            "company_fit": COMPANY_FIT_WEIGHT,
            "decision_maker_fit": DECISION_MAKER_FIT_WEIGHT,
        },
        "gates": {
            "size": {"action": size_gate or GATE_CONTINUE, "reason": size_gate_reason},
            "geography": {"action": geography_gate or GATE_CONTINUE, "reason": geography_gate_reason},
            "industry": {"action": industry_gate or GATE_CONTINUE, "reason": industry_gate_reason},
        },
        "dimensions": {
            "company_evidence": "VERIFIED" if company_evidence_verified else "UNKNOWN",
            "company_identity": "VERIFIED" if company_verified else "UNVERIFIED",
            "decision_maker": state,
            "role_alignment": role_alignment_level or "",
            "buyer_function_plausibility": buyer_function_status or "UNKNOWN",
            "confidence_label": confidence_label,
        },
    }


def summarize_policy(result: Dict[str, Any]) -> Dict[str, Any]:
    """Compact, JSON-safe policy snapshot for persistence in candidate review output."""
    if not isinstance(result, dict):
        return {}
    return {
        "status": result.get("status", ""),
        "reason": result.get("reason", ""),
        "rejection_reasons": list(result.get("rejection_reasons") or []),
        "manual_review_reasons": list(result.get("manual_review_reasons") or []),
        "scores": dict(result.get("scores") or {}),
        "weights": dict(result.get("weights") or {}),
        "gates": dict(result.get("gates") or {}),
        "dimensions": dict(result.get("dimensions") or {}),
    }
