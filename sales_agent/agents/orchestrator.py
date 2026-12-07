import signal
import threading
import uuid
from typing import Dict, Any, List, Optional
from sales_agent.config import config
from sales_agent.db import Database, DEMO_LEADS_DATA
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.agents.research_agent import ResearchAgent
from sales_agent.agents.sequence_planner import SequencePlannerAgent
from sales_agent.agents.drafting_agent import DraftingAgent
from sales_agent.agents.reply_classifier import ReplyClassifierAgent
from sales_agent.agents.decision_agent import DecisionAgent
from sales_agent.search.discovery import CompanyDiscoveryEngine
from sales_agent.search.product_intelligence import (
    extract_product_profile,
    generate_product_discovery_queries,
    score_company_fit,
)
from sales_agent.search.qualification_policy import (
    MISSING_DECISION_MAKER,
    UNVERIFIED_DECISION_MAKER,
    VERIFIED_DECISION_MAKER,
    evaluate_qualification,
    summarize_policy,
)
from sales_agent.verification import validate_email_address

class OutreachOrchestrator:
    """
    Coordinates the multi-agent pipeline with Human-in-the-Loop approval:
    Company Discovery -> Decision-Maker Identification -> Research -> Sequence Planning -> Drafting (Awaiting Approval) -> User Approval & Send -> Reply Classification -> Decision Engine
    All state is stored and persisted in SQLite.
    """

    def __init__(self, db: Optional[Database] = None, ollama: Optional[OllamaClient] = None):
        self.db = db or Database()
        self.ollama = ollama or OllamaClient()
        self.researcher = ResearchAgent(self.ollama, self.db)
        self.planner = SequencePlannerAgent(self.db)
        self.drafter = DraftingAgent(self.ollama, self.db)
        self.classifier = ReplyClassifierAgent(self.ollama, self.db)
        self.decision_engine = DecisionAgent(self.db)
        self.discovery_engine = CompanyDiscoveryEngine(self.ollama)
        # Single-flight guard: at most one autonomous discovery run per process at a time.
        self._discovery_run_lock = threading.Lock()

    def discover_company(self, company_name: str, mode: str = "live") -> Dict[str, Any]:
        """Discovers company overview, business activities, and up to 3 verified decision-makers."""
        settings = self.db.get_product_settings()
        discovery_result = self.discovery_engine.discover(company_name, my_product_settings=settings, mode=mode)

        # Log decision into audit table
        prospects = discovery_result.get("prospects", [])
        status = discovery_result.get("status", "OK")
        reasoning = (
            f"Company discovery executed for '{company_name}' in mode='{mode}'. "
            f"Identified {len(prospects)} decision-makers via {discovery_result.get('data_source', 'LIVE_SEARCH')}. "
            f"{discovery_result.get('search_warning', '') or ''}"
        )
        self.db.log_decision(
            lead_id=0,
            stage="COMPANY_DISCOVERY",
            decision="DISCOVERY_COMPLETED" if prospects else "DISCOVERY_NO_PROSPECTS",
            reasoning=reasoning.strip(),
            metadata={
                "company": company_name,
                "mode": mode,
                "data_source": discovery_result.get("data_source"),
                "is_demo_mode": discovery_result.get("is_demo_mode", False),
                "search_status": discovery_result.get("search_status"),
                "prospects_count": len(prospects),
                "status": status
            }
        )

        return discovery_result

    def match_companies_for_product(
        self,
        category: Optional[str] = None,
        custom_companies: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Discovers target companies and ranks them based on feature-need fit
        using the user's saved product settings and capabilities.
        """
        settings = self.db.get_product_settings()
        matched = self.discovery_engine.auto_match_companies_for_product(
            my_product_settings=settings,
            category=category,
            custom_companies=custom_companies
        )
        self.db.log_decision(
            lead_id=0,
            stage="MARKET_FEATURE_MATCHING",
            decision="FEATURE_MATCH_COMPLETED",
            reasoning=f"Evaluated market demand against {len(matched)} target enterprises (category: {category or 'all'}). Ranked companies by product feature fit.",
            metadata={"companies_count": len(matched), "category": category or "all"}
        )
        return matched

    @staticmethod
    def _is_unverified_prospect_placeholder(
        prospect_name: str,
        designation: str,
        context_dossier: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Detect unverified placeholder contacts so we never create fake leads."""
        p_low = (prospect_name or "").strip().lower()
        r_low = (designation or "").strip().lower()
        if not p_low or p_low in {"unknown", "unverified", "none", "n/a", "executive contact unverified"}:
            return True
        if p_low.startswith("executive contact unverified") or "role not verified" in r_low or "manual review required" in r_low:
            return True
        if isinstance(context_dossier, dict):
            is_demo_or_ref = (
                context_dossier.get("search_status") == "DEMO_REALISTIC_CONTEXT"
                or context_dossier.get("data_source") == "VERIFIED_RESEARCH"
                or context_dossier.get("is_offline_fallback") is True
            )
            if not is_demo_or_ref and context_dossier.get("buyer_verified") is False:
                return True
        return False

    def _queue_manual_review_candidate(
        self,
        company: str,
        prospect_name: str,
        designation: str,
        industry: str = "",
        context_dossier: Optional[Dict[str, Any]] = None,
        reason: str = "",
    ) -> Dict[str, Any]:
        """Persist an unverified candidate into MANUAL_REVIEW without creating a fake lead row."""
        run_id = "manual_review_queue"
        settings = self.db.get_product_settings()
        profile = extract_product_profile(settings)
        if not self.db.get_discovery_run(run_id):
            self.db.create_discovery_run(run_id, profile["product_name"], settings, [])
            with self.db.get_connection() as conn:
                conn.execute("UPDATE discovery_runs SET status = 'MANUAL_QUEUE' WHERE run_id = ?", (run_id,))
                conn.commit()

        dossier = context_dossier if isinstance(context_dossier, dict) else {}
        fit = (dossier.get("feature_fit") or {}) if isinstance(dossier, dict) else {}
        domain = str(dossier.get("domain") or "").strip()
        website = str(dossier.get("website") or (f"https://{domain}" if domain else "")).strip()
        urls = [u for u in (dossier.get("source_urls") or []) if u]
        clean_p = "" if self._is_unverified_prospect_placeholder(prospect_name, designation, dossier) else prospect_name.strip()
        clean_r = "" if ("role not verified" in (designation or "").lower() or "manual review" in (designation or "").lower()) else designation.strip()
        company_fit = int(fit.get("company_fit_score", dossier.get("company_fit_score", 0)) or 0)
        dm_fit = int(fit.get("decision_maker_fit_score", dossier.get("decision_maker_fit_score", 0)) or 0)
        overall_fit = int(fit.get("overall_qualification_score", dossier.get("fit_score", 0)) or 0)
        final_reason = reason or (
            "Company or executive buyer identity/role could not be verified — held in Manual Review (no fake lead created)."
        )
        cand_id = self.db.add_discovery_candidate({
            "run_id": run_id,
            "company_name": company,
            "domain": domain,
            "website": website,
            "industry": industry or dossier.get("industry") or "Unknown / Unverified",
            "prospect_name": clean_p,
            "prospect_role": clean_r,
            "email": "NOT_PROVIDED",
            "email_status": "NOT_PROVIDED",
            "qualification_status": "MANUAL_REVIEW",
            "decision_reason": final_reason,
            "fit_score": overall_fit,
            "company_fit_score": company_fit,
            "decision_maker_fit_score": dm_fit,
            "overall_qualification_score": overall_fit,
            "score_breakdown": fit.get("score_breakdown", {}),
            "verification": {"status": dossier.get("verification_status", "UNVERIFIED")},
            "evidence": {
                "company_overview": dossier.get("company_overview", ""),
                "explanation": fit.get("explanation", ""),
                "supporting_evidence": fit.get("supporting_evidence", []),
            },
            "source_urls": urls[:6],
            "provenance": dossier.get("source_provenance", {}),
        })
        self.db.log_decision(
            lead_id=0,
            stage="MANUAL_REVIEW",
            decision="HELD_IN_MANUAL_REVIEW",
            reasoning=f"Held '{company}' in Manual Review (candidate #{cand_id}): {final_reason}",
            metadata={"company": company, "candidate_id": cand_id, "run_id": run_id},
        )
        return {
            "status": "MANUAL_REVIEW",
            "queued_for_manual_review": True,
            "lead_id": None,
            "candidate_id": cand_id,
            "run_id": run_id,
            "reason": final_reason,
        }

    @staticmethod
    def _normalize_candidate_identity_value(value: Any) -> str:
        return " ".join(str(value or "").strip().lower().split())

    def _candidate_identity_matches(self, left: Dict[str, Any], right: Dict[str, Any]) -> bool:
        if not left or not right:
            return False
        if self._normalize_candidate_identity_value(left.get("company_name")) != self._normalize_candidate_identity_value(right.get("company_name")):
            return False
        if self._normalize_candidate_identity_value(left.get("prospect_name")) != self._normalize_candidate_identity_value(right.get("prospect_name")):
            return False
        left_domain = str(left.get("domain") or "").strip().lower()
        right_domain = str(right.get("domain") or "").strip().lower()
        if left_domain and right_domain and left_domain != right_domain:
            return False
        return True

    def _resolve_persisted_launch_candidate(
        self,
        company: str,
        prospect_name: str,
        candidate_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve a persisted discovery candidate without trusting request-supplied qualification status.

        An invalid or stale supplied ID falls back to identity resolution so a known candidate
        cannot silently become a manual-research prospect.
        """
        if candidate_id is not None:
            try:
                cid = int(candidate_id)
            except (TypeError, ValueError):
                cid = None
            if cid is not None and cid > 0:
                supplied = self.db.get_discovery_candidate(cid)
                if supplied is not None:
                    return supplied
        return self.db.get_discovery_candidate_by_identity(company, prospect_name)

    def select_and_launch_prospect(
        self,
        company: str,
        prospect_name: str,
        designation: str,
        industry: str = "",
        context_dossier: Optional[Dict[str, Any]] = None,
        email: str = "",
        candidate_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Onboards a verified prospect and drafts Touch 1 awaiting approval, or holds unverified targets in MANUAL_REVIEW."""
        # Server-side qualification gate: resolve the candidate's *persisted* qualification status
        # from the database. Never trust qualification_status supplied by the browser/request payload.
        supplied_candidate = None
        supplied_cid = None
        if candidate_id is not None:
            try:
                supplied_cid = int(candidate_id)
            except (TypeError, ValueError):
                supplied_cid = None
            if supplied_cid is not None and supplied_cid > 0:
                supplied_candidate = self.db.get_discovery_candidate(supplied_cid)

        stale_reference = False
        persisted_candidate = None
        if supplied_candidate is not None:
            latest_for_identity = self.db.get_discovery_candidate_by_identity(
                supplied_candidate.get("company_name"),
                supplied_candidate.get("prospect_name"),
            )
            if latest_for_identity is not None and int(latest_for_identity.get("id")) != int(supplied_candidate.get("id")):
                stale_reference = True
            persisted_candidate = supplied_candidate
        else:
            persisted_candidate = self._resolve_persisted_launch_candidate(
                company=company,
                prospect_name=prospect_name,
                candidate_id=None,
            )

        if persisted_candidate is not None:
            raw_status = persisted_candidate.get("qualification_status")
            norm_status = str(raw_status or "").strip().upper()
            run_id = persisted_candidate.get("run_id")
            run = self.db.get_discovery_run(str(run_id)) if run_id else None
            stale_run = run is None
            if run is not None:
                run_status = str(run.get("status") or "").strip().upper()
                if run_status not in {"COMPLETED", "MANUAL_QUEUE"}:
                    stale_run = True
            if norm_status != "QUALIFIED" or stale_run or stale_reference:
                blocked_status = norm_status if norm_status in {"REJECTED", "MANUAL_REVIEW"} else "REJECTED"
                if stale_run or stale_reference:
                    blocked_status = "REJECTED"
                if blocked_status == "MANUAL_REVIEW":
                    blocked_status = "MANUAL_REVIEW"
                reason = str(persisted_candidate.get("decision_reason") or "").strip()
                if stale_reference:
                    reason = (reason + " [Launch blocked: supplied candidate is not the latest authoritative decision for this identity.]\n").strip()
                if stale_run:
                    reason = (reason + f" [Launch blocked: source run status '{run.get('status') if run else 'missing'}' is not a valid completed qualification run.]\n").strip()
                if not stale_reference and not stale_run:
                    reason = (reason + " [Launch blocked: only QUALIFIED candidates may be launched.]\n").strip()
                self.db.log_decision(
                    lead_id=0,
                    stage="LAUNCH_GATE",
                    decision="BLOCKED",
                    reasoning=f"Blocked launch for candidate #{persisted_candidate.get('id')} ({persisted_candidate.get('prospect_name')} at {persisted_candidate.get('company_name')}).",
                    metadata={
                        "candidate_id": persisted_candidate.get("id"),
                        "run_id": run_id,
                        "qualification_status": norm_status or "MISSING",
                        "stale_reference": stale_reference,
                        "stale_run": stale_run,
                    },
                )
                return {
                    "status": blocked_status,
                    "blocked": True,
                    "lead_id": None,
                    "candidate_id": persisted_candidate.get("id"),
                    "run_id": run_id,
                    "qualification_status": norm_status or "MISSING",
                    "decision_reason": reason,
                    "error": "Launch blocked: candidate is not QUALIFIED.",
                }

        if self._is_unverified_prospect_placeholder(prospect_name, designation, context_dossier):
            return self._queue_manual_review_candidate(
                company=company,
                prospect_name=prospect_name,
                designation=designation,
                industry=industry,
                context_dossier=context_dossier,
            )

        email_check = validate_email_address(email)
        clean_email = email_check["email"]

        # 1. Create lead record (never invent or guess synthetic email addresses)
        lead_id = self.db.create_lead(
            name=prospect_name,
            company=company,
            role=designation,
            email=clean_email,
            industry=industry or (context_dossier.get("industry") if isinstance(context_dossier, dict) else "") or "Business",
        )

        # 2. Compile research dossier
        if context_dossier and context_dossier.get("company_overview"):
            is_ref_catalog = context_dossier.get("data_source") == "VERIFIED_RESEARCH"
            facts = []
            for ann in context_dossier.get("recent_announcements", []):
                if not isinstance(ann, dict):
                    continue
                is_ver = ann.get("is_verified_fact")
                if is_ver is None:
                    is_ver = is_ref_catalog
                facts.append({
                    "fact": (ann.get("title", "") + ": " + ann.get("snippet", "")).strip(": "),
                    "source_url": ann.get("url", ""),
                    "source_title": ann.get("title", ""),
                    "published_date": ann.get("published_date", "Unknown"),
                    "verification_tier": ann.get("verification_tier", "VERIFIED_REFERENCE_CATALOG" if is_ref_catalog else "SNIPPET_ONLY_UNVERIFIED"),
                    "is_verified_fact": bool(is_ver),
                })

            matched_p = next(
                (p for p in (context_dossier.get("prospects") or []) if p.get("name", "").lower() == prospect_name.lower()),
                None,
            )
            pv_inner = (matched_p.get("person_verification") if isinstance(matched_p, dict) else {}) or {}
            pv_status = str(pv_inner.get("status") or (matched_p.get("verification_status") if isinstance(matched_p, dict) else "") or "UNVERIFIED").upper()
            is_verified = bool(
                matched_p
                and str(matched_p.get("verification_status") or "").upper() == "VERIFIED"
                and pv_status in ("", "VERIFIED")
                and pv_inner.get("decision_maker_verified") is not False
            )
            person_v = {
                "status": pv_status or ("VERIFIED" if is_verified else (matched_p.get("verification_status", "UNVERIFIED") if isinstance(matched_p, dict) else "UNVERIFIED")),
                "person_verified": bool(is_verified and pv_inner.get("person_verified", is_verified) is True),
                "company_match": bool(pv_inner.get("company_match", bool(matched_p))),
                "employment_status": pv_inner.get("employment_status", "CURRENT" if is_verified else "UNKNOWN"),
                "verified_role": (matched_p.get("designation", "UNKNOWN / UNVERIFIED") if matched_p else "UNKNOWN / UNVERIFIED") if is_verified else (pv_inner.get("verified_role") or "UNKNOWN / UNVERIFIED"),
                "claimed_role": designation or "NOT_PROVIDED",
                "role_match": bool(pv_inner.get("role_match", is_verified)),
                "found_company": company if is_verified else (pv_inner.get("found_company") or "UNKNOWN"),
                "best_source_url": (matched_p.get("source_url", "") if matched_p else "") or pv_inner.get("best_source_url", ""),
                "best_source_title": (matched_p.get("source_title", "") if matched_p else "") or pv_inner.get("best_source_title", ""),
                "warnings": pv_inner.get("warnings", []) or [],
                "verification_reason": pv_inner.get("verification_reason", ""),
                "identity_verified": pv_inner.get("identity_verified", is_verified),
                "employment_verified": pv_inner.get("employment_verified", is_verified),
                "role_verified": pv_inner.get("role_verified", is_verified),
                "decision_maker_verified": is_verified,
                "evidence_urls": pv_inner.get("evidence_urls", []) or ([matched_p.get("source_url", "")] if matched_p and matched_p.get("source_url") else []),
            }

            lead_dossier = {
                "company_name": context_dossier.get("company_name", company),
                "domain": context_dossier.get("domain", ""),
                "website": context_dossier.get("website", ""),
                "industry": context_dossier.get("industry", industry or "UNKNOWN / UNVERIFIED"),
                "company_overview": context_dossier.get("company_overview", ""),
                "data_source": context_dossier.get("data_source", "LIVE_SEARCH"),
                "search_status": context_dossier.get("search_status", "OK"),
                "search_warning": context_dossier.get("search_warning"),
                "facts": facts or [
                    {
                        "fact": f"{prospect_name} serves as {designation} at {company}.",
                        "source_url": context_dossier.get("prospects", [{}])[0].get("source_url", "") if context_dossier.get("prospects") else "",
                        "source_title": f"{company} Leadership",
                        "is_verified_fact": bool(matched_p),
                    }
                ],
                "verified_facts": [f for f in facts if f.get("is_verified_fact")],
                "recent_events": [f["fact"] for f in facts if f.get("is_verified_fact")],
                "role_priorities": [f"Verified leadership role: {designation} at {company}"] if matched_p else ["UNKNOWN / UNVERIFIED"],
                "potential_pain_points": context_dossier.get("potential_business_needs", []),
                "tailored_hooks": [],
                "person_verification": person_v,
                "email_validation": email_check,
                "news_verification": context_dossier.get("news_verification", {}),
                "confidence_score": context_dossier.get("confidence_score", 0.8),
                "source_provenance": context_dossier.get("source_provenance", {}),
                "sources": context_dossier.get("sources_retrieved") or [
                    {"id": idx + 1, "title": ann.get("title", ""), "url": ann.get("url", "")}
                    for idx, ann in enumerate(context_dossier.get("recent_announcements", []))
                ],
            }
            if context_dossier.get("feature_fit"):
                lead_dossier["feature_fit"] = context_dossier["feature_fit"]
                hook = context_dossier["feature_fit"].get("tailored_pitch_hook")
                if hook and "..." not in hook:
                    lead_dossier["tailored_hooks"].insert(0, hook)
            self.db.save_research_dossier(lead_id, lead_dossier)
            dossier = lead_dossier
        else:
            dossier = self.researcher.research_lead(lead_id)

        plan = self.planner.plan_sequence(lead_id)
        touch1 = self.drafter.draft_touch(lead_id, touch_number=1)
        self.db.update_lead_status(lead_id, status="AWAITING_APPROVAL", current_touch=0)

        self.db.log_decision(
            lead_id=lead_id,
            stage="PROSPECT_SELECTED",
            decision="TOUCH_1_READY_FOR_APPROVAL",
            reasoning=f"Selected prospect '{prospect_name}' ({designation} at {company}) from Company Discovery. Email status={email_check['status']}. Touch #1 held for human review.",
            metadata={"lead_id": lead_id, "touch_id": touch1["touch_id"], "subject": touch1.get("subject", ""), "email_status": email_check["status"]}
        )

        return {
            "lead_id": lead_id,
            "dossier": dossier,
            "plan": plan,
            "first_touch": touch1,
            "email_validation": email_check,
        }

    def onboard_and_launch_lead(
        self,
        name: str,
        company: str,
        role: str = "",
        email: str = "",
        linkedin_url: str = "",
        industry: str = ""
    ) -> Dict[str, Any]:
        """Runs universal research, verification, sequence planning, and drafts Touch 1 awaiting human approval."""
        email_check = validate_email_address(email)
        clean_email = email_check["email"]

        lead_id = self.db.create_lead(
            name=name,
            company=company,
            role=role,
            email=clean_email,
            linkedin_url=linkedin_url,
            industry=industry
        )

        dossier = self.researcher.research_lead(lead_id)
        plan = self.planner.plan_sequence(lead_id)
        touch1 = self.drafter.draft_touch(lead_id, touch_number=1)
        self.db.update_lead_status(lead_id, status="AWAITING_APPROVAL", current_touch=0)

        self.db.log_decision(
            lead_id=lead_id,
            stage="DRAFT_REVIEW",
            decision="TOUCH_1_READY_FOR_APPROVAL",
            reasoning=(
                f"Drafted Touch #1 ({touch1.get('channel', 'email').upper()}) for {name} at {company}. "
                f"Email status={email_check['status']}. Awaiting human review & approval."
            ),
            metadata={"touch_id": touch1["touch_id"], "subject": touch1.get("subject", ""), "email_status": email_check["status"]}
        )

        return {
            "lead_id": lead_id,
            "dossier": dossier,
            "plan": plan,
            "first_touch": touch1,
            "email_validation": email_check,
        }

    def validate_touch_approval(self, touch_id: int) -> Dict[str, Any]:
        """Validate all pre-approval safety checks without mutating state."""
        return self.db.validate_touch_approval(touch_id)

    def update_lead_email(self, lead_id: int, email: str) -> Dict[str, Any]:
        """Update lead email cleanly without inventing or auto-correcting."""
        return self.db.update_lead_email(lead_id, email)

    def load_demo_lead(self, demo_type: str = "founder") -> Dict[str, Any]:
        """Loads a realistic pre-configured demo lead (founder, hr, cto) with real public facts."""
        lead_id = self.db.create_demo_lead(demo_type)
        lead = self.db.get_lead(lead_id)
        plan = self.planner.plan_sequence(lead_id)
        touch1 = self.drafter.draft_touch(lead_id, touch_number=1)
        self.db.update_lead_status(lead_id, status="AWAITING_APPROVAL", current_touch=0)

        self.db.log_decision(
            lead_id=lead_id,
            stage="DEMO_SEED",
            decision="DEMO_LEAD_LOADED",
            reasoning=f"Loaded realistic offline demo lead '{lead['name']}' ({lead.get('role')} at {lead['company']}) with verified facts and drafted Touch #1.",
            metadata={"demo_type": demo_type, "lead_id": lead_id}
        )

        return {
            "lead_id": lead_id,
            "lead": lead,
            "dossier": lead.get("research_dossier", {}),
            "plan": plan,
            "first_touch": touch1
        }

    def approve_and_send(self, touch_id: int) -> Dict[str, Any]:
        """Explicit human approval action: approves touch and simulates dispatch."""
        return self.db.approve_and_send_touch(touch_id)

    def handle_inbound_reply(self, lead_id: int, reply_text: str) -> Dict[str, Any]:
        """Processes an incoming reply from a lead and triggers the adaptive decision agent."""
        lead = self.db.get_lead(lead_id)
        if not lead:
            raise ValueError(f"Lead {lead_id} not found.")

        current_touch = max(1, lead.get("current_touch", 1))

        # 1. Classify the reply
        classification = self.classifier.classify_reply(
            lead_id=lead_id,
            reply_text=reply_text,
            in_response_to_touch=current_touch
        )

        # 2. Make adaptive decision
        decision = self.decision_engine.evaluate_next_step(lead_id, latest_classification=classification)

        next_touch_draft = None
        # 3. If decision is CONTINUE_SEQUENCE, draft next touch only if not already pending
        if decision["decision"] == "CONTINUE_SEQUENCE":
            existing_touches = self.db.get_touches_for_lead(lead_id)
            pending = next((t for t in existing_touches if t.get("status") == "AWAITING_APPROVAL"), None)
            if pending:
                next_touch_draft = pending
            else:
                next_touch_num = max(1, current_touch + 1 if lead.get("current_touch", 0) > 0 else 1)
                if not any(t.get("touch_number") == next_touch_num for t in existing_touches):
                    next_touch_draft = self.drafter.draft_touch(lead_id, touch_number=next_touch_num)

        return {
            "classification": classification,
            "decision": decision,
            "next_touch_draft": next_touch_draft
        }

    def advance_cadence_no_reply(self, lead_id: int) -> Dict[str, Any]:
        """Simulates a cadence timeout where the lead did not respond to the last touch."""
        lead = self.db.get_lead(lead_id)
        if not lead:
            raise ValueError(f"Lead {lead_id} not found.")

        status = lead.get("status", "NEW")
        if status in ["ESCALATED", "STOPPED", "COMPLETED"]:
            return {
                "decision": {
                    "decision": "SEQUENCE_CLOSED",
                    "status": status,
                    "reasoning": f"Sequence is already {status}; no further automated touches will be generated."
                },
                "next_touch_draft": None
            }

        existing_touches = self.db.get_touches_for_lead(lead_id)
        pending = next((t for t in existing_touches if t.get("status") == "AWAITING_APPROVAL"), None)
        if pending:
            return {
                "decision": {
                    "decision": "TOUCH_PENDING_APPROVAL",
                    "status": status,
                    "reasoning": f"Touch #{pending['touch_number']} is still awaiting approval. Approve or send it before advancing to the next touch."
                },
                "next_touch_draft": pending
            }

        current_touch = lead.get("current_touch", 0)

        no_reply_classification = {
            "classification": "NO_REPLY",
            "confidence": 1.0,
            "sentiment": "NEUTRAL",
            "extracted_intent": f"No response received after scheduled delay for Touch #{current_touch}.",
            "return_date": None
        }

        decision = self.decision_engine.evaluate_next_step(lead_id, latest_classification=no_reply_classification)

        next_touch_draft = None
        if decision["decision"] == "CONTINUE_SEQUENCE":
            next_touch_num = current_touch + 1
            if not any(t.get("touch_number") == next_touch_num for t in existing_touches):
                next_touch_draft = self.drafter.draft_touch(lead_id, touch_number=next_touch_num)

        return {
            "decision": decision,
            "next_touch_draft": next_touch_draft
        }

    def _build_dossier_from_discovery(
        self,
        comp_disc: Dict[str, Any],
        prospect: Dict[str, Any],
        email_check: Dict[str, Any],
        fit: Dict[str, Any],
        run_id: str,
    ) -> Dict[str, Any]:
        """Construct an evidence-grounded lead research dossier from company + prospect verification."""
        comp_name = comp_disc.get("company_name", prospect.get("company", ""))
        p_name = prospect.get("name", "")
        p_role = prospect.get("designation", prospect.get("role", ""))

        verified_facts_raw = comp_disc.get("verified_facts") or []
        verified_facts = []
        for vf in verified_facts_raw:
            if not isinstance(vf, dict):
                continue
            verified_facts.append({
                "fact": vf.get("fact", ""),
                "source_url": vf.get("source_url", ""),
                "source_title": vf.get("source_title", ""),
                "published_date": vf.get("published_date", "Unknown"),
                "evidence_type": vf.get("evidence_type", "fetched_webpage"),
                "verification_tier": vf.get("verification_tier", "VERIFIED_ARTICLE"),
                "is_verified_fact": True,
            })

        snippet_facts = []
        for ann in comp_disc.get("recent_announcements", []) or []:
            if not isinstance(ann, dict):
                continue
            is_ver = bool(ann.get("is_verified_fact", False))
            tier = ann.get("verification_tier", "VERIFIED_ARTICLE" if is_ver else "SNIPPET_ONLY_UNVERIFIED")
            if tier in ("FUTURE_DATED", "CONFLICTING", "STALE", "UNRELATED_ENTITY"):
                continue
            fact_entry = {
                "fact": f"{ann.get('title', '')}: {ann.get('snippet', '')}".strip(": "),
                "source_url": ann.get("url", ""),
                "source_title": ann.get("title", ""),
                "published_date": ann.get("published_date", "Unknown"),
                "verification_tier": tier,
                "is_verified_fact": is_ver,
            }
            if is_ver and not any(v.get("source_url") == fact_entry["source_url"] and fact_entry["source_url"] for v in verified_facts):
                verified_facts.append(fact_entry)
            snippet_facts.append(fact_entry)

        pv_inner = prospect.get("person_verification") or {}
        pv_status = str(pv_inner.get("status") or "").upper()
        # Identity, employment and role must all agree before a decision-maker is verified;
        # a stale VERIFIED label never overrides an unverified person-verification outcome.
        is_verified = bool(
            prospect.get("verification_status") == "VERIFIED"
            and pv_status in ("", "VERIFIED")
            and pv_inner.get("decision_maker_verified") is not False
        )
        person_v = {
            "status": pv_status or ("VERIFIED" if is_verified else prospect.get("verification_status", "UNVERIFIED")),
            "person_verified": bool(is_verified and pv_inner.get("person_verified", is_verified) is True),
            "company_match": bool(pv_inner.get("company_match", is_verified)),
            "employment_status": pv_inner.get("employment_status", "CURRENT" if is_verified else "UNKNOWN"),
            "verified_role": p_role if is_verified else (pv_inner.get("verified_role") or "UNKNOWN / UNVERIFIED"),
            "claimed_role": p_role or "NOT_PROVIDED",
            "role_match": bool(pv_inner.get("role_match", is_verified)),
            "found_company": comp_name if is_verified else (pv_inner.get("found_company") or "UNKNOWN"),
            "best_source_url": prospect.get("source_url", "") or pv_inner.get("best_source_url", ""),
            "best_source_title": prospect.get("source_title", "") or pv_inner.get("best_source_title", ""),
            "warnings": pv_inner.get("warnings", []) or prospect.get("warnings", []),
            "verification_reason": pv_inner.get("verification_reason", ""),
            "identity_verified": pv_inner.get("identity_verified", is_verified),
            "employment_verified": pv_inner.get("employment_verified", is_verified),
            "role_verified": pv_inner.get("role_verified", is_verified),
            "decision_maker_verified": is_verified,
        }

        all_facts = verified_facts or snippet_facts or [
            {
                "fact": f"{p_name} is verified as {p_role} at {comp_name}." if is_verified else f"{p_name} at {comp_name} (unverified)",
                "source_url": prospect.get("source_url", ""),
                "source_title": prospect.get("source_title", f"{comp_name} Profile"),
                "verification_tier": "VERIFIED_ARTICLE" if is_verified else "SNIPPET_ONLY_UNVERIFIED",
                "is_verified_fact": is_verified,
            }
        ]

        dossier = {
            "company_name": comp_name,
            "domain": comp_disc.get("domain", ""),
            "website": comp_disc.get("website", ""),
            "industry": comp_disc.get("industry", "Unknown / Unverified"),
            "company_overview": comp_disc.get("company_overview", ""),
            "products_services": comp_disc.get("products_services", []),
            "relevant_departments": comp_disc.get("relevant_departments", []),
            "data_source": comp_disc.get("data_source", "LIVE_SEARCH"),
            "search_status": comp_disc.get("search_status", "OK"),
            "search_warning": comp_disc.get("search_warning"),
            "facts": all_facts,
            "verified_facts": verified_facts,
            "unverified_claims": comp_disc.get("unverified_claims", []),
            "recent_events": [v["fact"] for v in verified_facts],
            "role_priorities": [f"Verified buyer role: {p_role} at {comp_name}"] if is_verified else ["UNKNOWN / UNVERIFIED"],
            "potential_pain_points": comp_disc.get("potential_business_needs", []),
            "tailored_hooks": [],
            "person_verification": person_v,
            "email_validation": email_check,
            "news_verification": comp_disc.get("news_verification", {}),
            "feature_fit": fit,
            "confidence_score": fit.get("confidence", comp_disc.get("confidence_score", 0.5)),
            "source_provenance": comp_disc.get("source_provenance", {}),
            "sources": comp_disc.get("sources_retrieved") or [],
            "discovery_run_id": run_id,
        }
        hook = fit.get("recommended_hook") or ""
        if hook and "..." not in hook and verified_facts:
            dossier["tailored_hooks"].append(hook)
        return dossier

    @staticmethod
    def _discovery_sigterm_handler(signum, frame):
        """Raise into the running discovery call so its normal cleanup path runs."""
        raise KeyboardInterrupt("Discovery run terminated by SIGTERM")

    def run_autonomous_discovery(
        self,
        limit: Optional[int] = None,
        category: Optional[str] = None,
        custom_companies: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Single-flight entry point for autonomous product-driven B2B prospect discovery.

        At most one run executes per orchestrator instance (= per application process). A
        concurrent call is rejected immediately with ``error_code == "DISCOVERY_ALREADY_RUNNING"``
        instead of starting a second run; the lock is released on success, on failure and
        on exception. Unrelated endpoints never take this lock.

        Pipeline:
          1. Loads latest saved product & ICP settings dynamically.
          2. Generates product-targeted live search queries (industry, problem, roles, geo, size).
          3. Discovers relevant companies and safely fetches public webpages.
          4. Runs role-based decision-maker searches and person/company/news verification.
          5. Computes explainable 0-100 buyer-fit scores.
          6. Filters exclusions and duplicates without touching existing lead history.
          7. Adds ONLY qualified verified prospects above minimum fit threshold to Leads
             and drafts Touch #1 strictly as AWAITING_APPROVAL (never auto-sent).
          8. Records uncertain prospects in MANUAL_REVIEW and low-fit/mismatched in REJECTED.
        """
        if not self._discovery_run_lock.acquire(blocking=False):
            return {
                "status": "error",
                "error_code": "DISCOVERY_ALREADY_RUNNING",
                "error": (
                    "An autonomous discovery run is already in progress in this process. "
                    "Wait for it to finish (or use 'Review Runs') before starting another."
                ),
                "run_id": None,
                "summary": {},
            }
        sigterm_handler_installed = False
        previous_sigterm_handler = None
        try:
            # SIGTERM is handled only in the main thread. The handler raises rather than
            # performing SQLite writes, so the normal KeyboardInterrupt cleanup path marks
            # the active run INTERRUPTED with partial counters/diagnostics.
            if threading.current_thread() is threading.main_thread():
                try:
                    previous_sigterm_handler = signal.getsignal(signal.SIGTERM)
                    signal.signal(signal.SIGTERM, self._discovery_sigterm_handler)
                    sigterm_handler_installed = True
                except (ValueError, OSError, RuntimeError):
                    sigterm_handler_installed = False
            return self._run_autonomous_discovery_impl(
                limit=limit,
                category=category,
                custom_companies=custom_companies,
            )
        finally:
            if sigterm_handler_installed:
                try:
                    signal.signal(signal.SIGTERM, previous_sigterm_handler)
                except (ValueError, OSError, RuntimeError):
                    pass
            self._discovery_run_lock.release()

    def _run_autonomous_discovery_impl(
        self,
        limit: Optional[int] = None,
        category: Optional[str] = None,
        custom_companies: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Executes one discovery run. Callers must hold ``_discovery_run_lock``."""
        try:
            # `limit` is an optional USER-REQUESTED cap. When omitted, no arbitrary cap is imposed:
            # every company the configured sources return is a candidate.
            max_prospects: Optional[int] = None if limit is None else max(1, int(limit))
            run_id = f"run_{uuid.uuid4().hex[:10]}"

            settings = self.db.get_product_settings()
            profile = extract_product_profile(settings, category_override=category)
            min_fit_score = profile.get("min_fit_score", 60)

            # Redact API keys from persisted snapshot
            settings_snapshot = {
                k: v for k, v in settings.items()
                if "api_key" not in k.lower() and "secret" not in k.lower() and "token" not in k.lower()
            }
            # No default query cap: every configured industry is represented.
            queries = generate_product_discovery_queries(profile, max_queries=None)
            self.db.create_discovery_run(run_id, profile["product_name"], settings_snapshot, queries)
            self._last_discovery_queries = list(queries)

            if custom_companies:
                seen_custom = set()
                company_candidates = []
                for c in custom_companies:
                    c_clean = str(c).strip()
                    c_norm = c_clean.lower()
                    if c_clean and c_norm not in seen_custom:
                        seen_custom.add(c_norm)
                        company_candidates.append({
                            "name": c_clean,
                            "company_name": c_clean,
                            "category": profile["product_category"],
                            "industry": profile["product_category"],
                            "source_urls": [],
                            "supporting_evidence": [],
                        })
                if max_prospects is not None:
                    company_candidates = company_candidates[:max_prospects]
                diag: Dict[str, Any] = {}
            else:
                company_candidates = self.discovery_engine._generate_dynamic_candidates_for_product(
                    my_product_settings=settings,
                    category=category,
                    allow_offline_fallback=False,
                    max_candidates=max_prospects,
                )
                diag = dict(getattr(self.discovery_engine, "last_match_diagnostics", {}) or {})

            # Provider-level failure/detail accounting must reach the run, not only engine diagnostics (M2).
            structured_diag: Dict[str, Any] = dict(diag.get("structured_discovery") or {})
            structured_status = str(structured_diag.get("status") or diag.get("structured_status") or "")
            structured_failed_details = int(
                structured_diag.get("failed_detail_titles_count")
                or diag.get("structured_failed_detail_titles_count")
                or 0
            )
            structured_provider_warnings: List[str] = list(
                structured_diag.get("provider_warnings") or diag.get("structured_provider_warnings") or []
            )
            rejected_identities = list(diag.get("identity_ownership_unverified") or [])

            run_warnings: List[str] = list(diag.get("errors", []))
            for warning in structured_provider_warnings:
                if warning not in run_warnings:
                    run_warnings.append(warning)
            if structured_status == "PARTIAL_FAILURE":
                partial_warning = "Structured company sources returned partial data"
                if structured_failed_details:
                    partial_warning += f" ({structured_failed_details} Wikipedia detail title(s) failed)"
                partial_warning += "; discovered companies were preserved."
                if partial_warning not in run_warnings:
                    run_warnings.append(partial_warning)
            if diag.get("used_offline_fallback"):
                run_warnings.append("Offline catalog skipped for autonomous live discovery.")
            if self.ollama and getattr(self.ollama, "last_fallback_reason", ""):
                fb_msg = f"LLM fallback active ({self.ollama.last_fallback_reason})"
                if fb_msg not in run_warnings:
                    run_warnings.append(fb_msg)

            run_diagnostics: Dict[str, Any] = {
                "structured_status": structured_status,
                "structured_provider_statuses": dict(structured_diag.get("provider_statuses") or {}),
                "structured_provider_warnings": structured_provider_warnings,
                "failed_detail_titles_count": structured_failed_details,
                "provider_limitations": list(diag.get("provider_limitations") or []),
                "identity_ownership_unverified": rejected_identities,
                "partial_failure": structured_status in ("PARTIAL_FAILURE", "FAILED"),
            }

            qualified_list: List[Dict[str, Any]] = []
            manual_review_list: List[Dict[str, Any]] = []
            rejected_list: List[Dict[str, Any]] = []
            duplicates_list: List[Dict[str, Any]] = []

            excluded_upfront = list(diag.get("excluded_candidates") or [])
            if max_prospects is None:
                selected_companies = list(company_candidates or [])
            else:
                excluded_upfront = excluded_upfront[:max_prospects]
                remaining_budget = max(0, max_prospects - len(excluded_upfront))
                selected_companies = list(company_candidates or [])[:remaining_budget]

            # Persist every selected company before the sequential research loop. This is
            # intentionally separate from discovery_candidates: a work item is not a
            # qualification decision and can never be launched.
            work_items = self.db.create_discovery_work_items(run_id, selected_companies)
            work_items_by_name = {}
            for work_item in work_items:
                work_key = " ".join(str(work_item.get("company_name") or "").strip().lower().split())
                work_items_by_name.setdefault(work_key, work_item)

            def _update_work_item(entry: Dict[str, Any], status: str, **kwargs: Any) -> None:
                work_key = " ".join(str(entry.get("company_name") or entry.get("name") or "").strip().lower().split())
                work_item = work_items_by_name.get(work_key)
                if work_item:
                    self.db.update_discovery_work_item(work_item["id"], status, **kwargs)

            search_results_retrieved = int(diag.get("evidence_items_count", 0) or 0)
            unique_companies_discovered = len(excluded_upfront) + len(selected_companies)
            companies_researched = 0
            decision_makers_identified = 0
            drafts_created = 0

            # Record any companies dropped up-front by excluded_entities settings within limit budget
            for excl in excluded_upfront:
                cand_rec = {
                    "run_id": run_id,
                    "company_name": excl.get("company_name", "Unknown"),
                    "qualification_status": "REJECTED",
                    "decision_reason": excl.get("reason", "Matched configured exclusion rule."),
                    "fit_score": 0,
                    "company_fit_score": 0,
                    "decision_maker_fit_score": 0,
                    "overall_qualification_score": 0,
                    "prospect_name": "",
                    "prospect_role": "",
                    "email": "NOT_PROVIDED",
                    "email_status": "NOT_PROVIDED",
                }
                cand_rec["id"] = self.db.add_discovery_candidate(cand_rec)
                rejected_list.append(cand_rec)

            # Research EVERY selected company candidate up to limit (zero unaccounted/dropped candidates)
            for comp_entry in selected_companies:
                comp_name = comp_entry.get("name", "").strip()
                if not comp_name:
                    continue
                companies_researched += 1
                _update_work_item(comp_entry, "RESEARCHING")

                comp_disc = self.discovery_engine.discover(
                    comp_name,
                    my_product_settings=settings,
                    mode="live",
                    deep_search=True,
                    allow_reference_fallback=False,
                )
                # Source-provided employee metadata (e.g. Wikidata P1128) must reach ICP scoring
                # before qualification; it is evidence, never inferred from vocabulary (Batch 2B.1).
                if comp_entry.get("employee_count") and not comp_disc.get("employee_count"):
                    comp_disc["employee_count"] = comp_entry.get("employee_count")
                    comp_disc["employee_count_source"] = comp_entry.get("employee_count_source", "")
                    comp_disc["employee_count_url"] = (comp_entry.get("source_urls") or [""])[0]

                comp_status = comp_disc.get("status", "NOT_FOUND")
                comp_fit_prelim = comp_disc.get("feature_fit") or {}
                comp_urls = list(dict.fromkeys((comp_entry.get("source_urls") or []) + (comp_disc.get("source_urls") or [])))
                comp_prov = comp_disc.get("source_provenance") or {}
                if comp_prov.get("llm_fallback_reason"):
                    w_txt = f"LLM fallback during {comp_name}: {comp_prov['llm_fallback_reason']}"
                    if w_txt not in run_warnings:
                        run_warnings.append(w_txt)

                # Reject excluded, irrelevant service providers, unreachable, or completely unfound companies
                if comp_status in ("NOT_FOUND", "SEARCH_FAILED") or comp_fit_prelim.get("excluded"):
                    reason = (
                        comp_fit_prelim.get("exclusion_reason")
                        or comp_disc.get("search_warning")
                        or comp_disc.get("search_error")
                        or f"Insufficient verified evidence for '{comp_name}'."
                    )
                    rej_rec = {
                        "run_id": run_id,
                        "company_name": comp_disc.get("company_name", comp_name),
                        "domain": comp_disc.get("domain", ""),
                        "website": comp_disc.get("website", ""),
                        "industry": comp_disc.get("industry", "Unknown / Unverified"),
                        "prospect_name": "",
                        "prospect_role": "",
                        "email": "NOT_PROVIDED",
                        "email_status": "NOT_PROVIDED",
                        "qualification_status": "REJECTED",
                        "decision_reason": reason,
                        "fit_score": 0,
                        "company_fit_score": int(comp_fit_prelim.get("company_fit_score", 0) or 0),
                        "decision_maker_fit_score": 0,
                        "overall_qualification_score": 0,
                        "score_breakdown": comp_fit_prelim.get("score_breakdown", {}),
                        "evidence": {"company_overview": comp_disc.get("company_overview", ""), "verified_facts": []},
                        "source_urls": comp_urls,
                        "provenance": comp_prov,
                    }
                    rej_rec["id"] = self.db.add_discovery_candidate(rej_rec)
                    rejected_list.append(rej_rec)
                    _update_work_item(
                        comp_entry,
                        "FAILED",
                        failure_reason=reason,
                        candidate_id=rej_rec["id"],
                        qualification_status="REJECTED",
                    )
                    continue

                # Gather strictly verified decision-makers (never count ROLE_NOT_VERIFIED or job-board hits)
                verified_people = [
                    p for p in (comp_disc.get("prospects") or [])
                    if p.get("verification_status") == "VERIFIED" and (p.get("name") or "").strip()
                ]
                unverified_people = [
                    p for p in (comp_disc.get("candidate_prospects_all") or [])
                    if p not in verified_people
                ]

                if not verified_people:
                    no_dm_fit = score_company_fit(
                        comp_disc,
                        profile.get("main_features") or [],
                        product_profile=profile,
                        target_prospect={"verification_status": "UNVERIFIED"},
                    )
                    c_fit = int(no_dm_fit.get("company_fit_score", 0) or 0)
                    overall_no_dm = int(no_dm_fit.get("overall_qualification_score", 0) or 0)
                    no_dm_bd = dict(no_dm_fit.get("score_breakdown") or {})
                    from sales_agent.search.product_intelligence import (
                        geography_qualification_gate,
                        industry_qualification_gate,
                        size_qualification_gate,
                    )
                    size_gate_nodm, size_gate_nodm_reason = size_qualification_gate(
                        no_dm_fit.get("size_evaluation") or {}
                    )
                    geo_gate_nodm, geo_gate_nodm_reason = geography_qualification_gate(
                        no_dm_fit.get("geography_evaluation") or {}
                    )
                    ind_gate_nodm, ind_gate_nodm_reason = industry_qualification_gate(
                        no_dm_fit.get("industry_evaluation") or {}
                    )

                    # Shared qualification policy (Phase 2B.5): no verified decision-maker.
                    policy = evaluate_qualification(
                        company_fit_score=c_fit,
                        decision_maker_fit_score=0,
                        overall_qualification_score=overall_no_dm,
                        min_fit_score=min_fit_score,
                        excluded=bool(no_dm_fit.get("excluded")),
                        exclusion_reason=str(no_dm_fit.get("exclusion_reason") or ""),
                        company_evidence_verified=bool(no_dm_fit.get("company_identity_verified")),
                        company_verified=bool(
                            comp_disc.get("company_identity_verified") or comp_disc.get("domain")
                        ),
                        decision_maker_state=(
                            UNVERIFIED_DECISION_MAKER if unverified_people else MISSING_DECISION_MAKER
                        ),
                        buyer_verified=False,
                        confidence_label=str(no_dm_fit.get("confidence_label") or ""),
                        confidence=float(no_dm_fit.get("confidence") or 0.0),
                        size_gate=size_gate_nodm,
                        size_gate_reason=size_gate_nodm_reason,
                        geography_gate=geo_gate_nodm,
                        geography_gate_reason=geo_gate_nodm_reason,
                        industry_gate=ind_gate_nodm,
                        industry_gate_reason=ind_gate_nodm_reason,
                        explicit_buyer_roles=bool(profile.get("target_buyer_roles")),
                        role_alignment_level=str(
                            (no_dm_fit.get("role_alignment_evaluation") or {}).get("level") or ""
                        ),
                        role_alignment_reason=str(
                            (no_dm_fit.get("role_alignment_evaluation") or {}).get("reason") or ""
                        ),
                        evidence_pages=int(comp_prov.get("fetched_webpages", 0) or 0),
                        verified_facts=len(comp_disc.get("verified_facts") or []),
                        buyer_function_status=str(
                            (no_dm_fit.get("buyer_function_evaluation") or {}).get("status") or ""
                        ),
                    )
                    q_stat = policy["status"]
                    reason = policy["reason"]
                    no_dm_bd = {**no_dm_bd, "qualification_policy": summarize_policy(policy)}

                    rec = {
                        "run_id": run_id,
                        "company_name": comp_disc.get("company_name", comp_name),
                        "domain": comp_disc.get("domain", ""),
                        "website": comp_disc.get("website", ""),
                        "industry": comp_disc.get("industry", "Unknown / Unverified"),
                        "prospect_name": "",
                        "prospect_role": "",
                        "email": "NOT_PROVIDED",
                        "email_status": "NOT_PROVIDED",
                        "qualification_status": q_stat,
                        "decision_reason": reason,
                        "fit_score": overall_no_dm,
                        "company_fit_score": c_fit,
                        "decision_maker_fit_score": 0,
                        "overall_qualification_score": overall_no_dm,
                        "score_breakdown": no_dm_bd,
                        "verification": {"status": "NO_DECISION_MAKER_VERIFIED"},
                        "evidence": {
                            "company_overview": comp_disc.get("company_overview", ""),
                            "explanation": no_dm_fit.get("explanation", ""),
                            "discovery_source": {
                                "provider": comp_entry.get("source_provider", ""),
                                "source_type": comp_entry.get("source_type", ""),
                                "source_url": (comp_entry.get("source_urls") or [""])[0],
                                "industry_evidence": comp_entry.get("industry_evidence", ""),
                                "employee_count": comp_entry.get("employee_count"),
                                "research_signals": comp_entry.get("research_signals", []),
                            },
                            "verified_facts": comp_disc.get("verified_facts", []),
                            "supporting_evidence": no_dm_fit.get("supporting_evidence", []),
                            "unverified_candidates": [
                                {"name": up.get("name", ""), "designation": up.get("designation", ""), "status": up.get("verification_status", "")}
                                for up in unverified_people[:3]
                            ],
                        },
                        "source_urls": comp_urls,
                        "provenance": comp_prov,
                    }
                    rec["id"] = self.db.add_discovery_candidate(rec)
                    _update_work_item(
                        comp_entry,
                        "RESEARCHED",
                        candidate_id=rec["id"],
                        qualification_status=q_stat,
                    )
                    if q_stat == "REJECTED":
                        rejected_list.append(rec)
                    else:
                        manual_review_list.append(rec)
                    continue

                # Select best verified non-duplicate decision-maker (falling back to first if all are duplicates)
                decision_makers_identified += len(verified_people)
                comp_display = comp_disc.get("company_name", comp_name)
                domain = comp_disc.get("domain") or comp_entry.get("domain") or ""

                selected_p = verified_people[0]
                selected_dup = None
                for cand_p in verified_people:
                    cand_email_check = validate_email_address(
                        "" if str(cand_p.get("email", "")).strip().upper() == "NOT_PROVIDED" else cand_p.get("email", "")
                    )
                    dup_hit = self.db.find_duplicate_lead(
                        (cand_p.get("name") or "").strip(), comp_display,
                        email=cand_email_check["email"], domain=domain,
                    )
                    if not dup_hit:
                        selected_p = cand_p
                        selected_dup = None
                        break
                    elif selected_dup is None:
                        selected_p = cand_p
                        selected_dup = dup_hit

                p = selected_p
                p_name = (p.get("name") or "").strip()
                p_role = (p.get("designation") or "").strip()
                raw_email = p.get("email", "")
                if str(raw_email).strip().upper() == "NOT_PROVIDED":
                    raw_email = ""
                email_check = validate_email_address(raw_email)
                stored_email = email_check["email"] if email_check["is_valid"] else "NOT_PROVIDED"
                p_linkedin = p.get("linkedin_url", "")

                # Compute separated company + buyer + overall qualification scores
                fit = score_company_fit(
                    comp_disc,
                    profile.get("main_features") or [],
                    product_profile=profile,
                    target_prospect=p,
                )
                company_fit_score = int(fit.get("company_fit_score", 0) or 0)
                dm_fit_score = int(fit.get("decision_maker_fit_score", 0) or 0)
                overall_score = int(fit.get("overall_qualification_score", fit.get("fit_score", 0)) or 0)
                fit_score = overall_score
                breakdown = fit.get("score_breakdown", {})
                v_stat = p.get("verification_status", "UNVERIFIED")
                pv_meta = p.get("person_verification") or {}

                dup = selected_dup
                if dup:
                    dup_rec = {
                        "run_id": run_id,
                        "company_name": comp_display,
                        "domain": domain,
                        "website": comp_disc.get("website", ""),
                        "industry": comp_disc.get("industry", ""),
                        "prospect_name": p_name,
                        "prospect_role": p_role,
                        "email": stored_email,
                        "email_status": email_check["status"],
                        "linkedin_url": p_linkedin,
                        "qualification_status": "DUPLICATE_SKIPPED",
                        "decision_reason": f"Duplicate skipped: matches existing Lead #{dup['id']} ({dup['name']} @ {dup['company']}).",
                        "fit_score": fit_score,
                        "company_fit_score": company_fit_score,
                        "decision_maker_fit_score": dm_fit_score,
                        "overall_qualification_score": overall_score,
                        "score_breakdown": breakdown,
                        "verification": {"status": v_stat, **pv_meta},
                        "evidence": {"explanation": fit.get("explanation", "")},
                        "source_urls": comp_urls,
                        "provenance": comp_prov,
                        "lead_id": dup["id"],
                    }
                    dup_rec["id"] = self.db.add_discovery_candidate(dup_rec)
                    duplicates_list.append(dup_rec)
                    _update_work_item(
                        comp_entry,
                        "RESEARCHED",
                        candidate_id=dup_rec["id"],
                        qualification_status="DUPLICATE_SKIPPED",
                    )
                    continue

                # Shared qualification policy (Phase 2B.5): identical rules to the interactive
                # product matcher, so the same company/profile/evidence yields one decision.
                hard_mismatch = v_stat in ("COMPANY_MISMATCH", "OUTDATED_EMPLOYMENT") or pv_meta.get("status") in ("COMPANY_MISMATCH", "OUTDATED_EMPLOYMENT")
                role_eval = fit.get("role_alignment_evaluation") or {}
                role_level = role_eval.get("level", (breakdown.get("decision_maker_relevance") or {}).get("level", ""))
                explicit_roles = bool(profile.get("target_buyer_roles"))
                fetched_pages = int(comp_prov.get("fetched_webpages", 0) or 0)
                from sales_agent.search.product_intelligence import (
                    geography_qualification_gate,
                    industry_qualification_gate,
                    size_qualification_gate,
                )
                size_gate, size_gate_reason = size_qualification_gate(fit.get("size_evaluation") or {})
                geo_gate, geo_gate_reason = geography_qualification_gate(
                    fit.get("geography_evaluation") or {}
                )
                ind_gate, ind_gate_reason = industry_qualification_gate(
                    fit.get("industry_evaluation") or {}
                )
                policy = evaluate_qualification(
                    company_fit_score=company_fit_score,
                    decision_maker_fit_score=dm_fit_score,
                    overall_qualification_score=overall_score,
                    min_fit_score=min_fit_score,
                    excluded=bool(fit.get("excluded")),
                    exclusion_reason=str(fit.get("exclusion_reason") or ""),
                    person_hard_mismatch=hard_mismatch,
                    person_hard_mismatch_reasons=(
                        pv_meta.get("warnings") or p.get("warnings")
                        or [f"Person verification failed ({v_stat})."]
                    ),
                    company_evidence_verified=bool(fit.get("company_identity_verified")),
                    company_verified=bool(comp_disc.get("company_identity_verified") or domain),
                    decision_maker_state=(
                        VERIFIED_DECISION_MAKER if v_stat == "VERIFIED" else UNVERIFIED_DECISION_MAKER
                    ),
                    decision_maker_role=p_role,
                    buyer_verified=bool(v_stat == "VERIFIED" and dm_fit_score > 0),
                    confidence_label=str(fit.get("confidence_label") or ""),
                    confidence=float(fit.get("confidence") or 0.0),
                    size_gate=size_gate,
                    size_gate_reason=size_gate_reason,
                    geography_gate=geo_gate,
                    geography_gate_reason=geo_gate_reason,
                    industry_gate=ind_gate,
                    industry_gate_reason=ind_gate_reason,
                    explicit_buyer_roles=explicit_roles,
                    role_alignment_level=role_level,
                    role_alignment_reason=str(role_eval.get("reason") or ""),
                    evidence_pages=fetched_pages,
                    verified_facts=len(comp_disc.get("verified_facts") or []),
                    buyer_function_status=str(
                        (fit.get("buyer_function_evaluation") or {}).get("status") or ""
                    ),
                )
                q_status = policy["status"]
                reason = policy["reason"]
                breakdown = {**breakdown, "qualification_policy": summarize_policy(policy)}

                p_urls = list(dict.fromkeys(([p.get("source_url")] if p.get("source_url") else []) + comp_urls))
                ev_payload = {
                    "company_overview": comp_disc.get("company_overview", ""),
                    "explanation": fit.get("explanation", ""),
                    "discovery_source": {
                        "provider": comp_entry.get("source_provider", ""),
                        "source_type": comp_entry.get("source_type", ""),
                        "source_url": (comp_entry.get("source_urls") or [""])[0],
                        "industry_evidence": comp_entry.get("industry_evidence", ""),
                        "employee_count": comp_entry.get("employee_count"),
                        "research_signals": comp_entry.get("research_signals", []),
                    },
                    "supporting_evidence": fit.get("supporting_evidence", []),
                    "verified_facts": comp_disc.get("verified_facts", []),
                    "source_title": p.get("source_title", ""),
                    "source_url": p.get("source_url", ""),
                }

                if q_status == "QUALIFIED":
                    lead_id = self.db.create_lead(
                        name=p_name,
                        company=comp_display,
                        role=p_role,
                        email=email_check["email"],
                        linkedin_url=p_linkedin,
                        industry=comp_disc.get("industry", profile["product_category"]),
                        email_status=email_check["status"],
                        discovery_run_id=run_id,
                        fit_score=overall_score,
                        qualification_status="QUALIFIED",
                        product_settings_snapshot=settings_snapshot,
                        discovery_source_urls=p_urls,
                    )
                    lead_dossier = self._build_dossier_from_discovery(comp_disc, p, email_check, fit, run_id)
                    self.db.save_research_dossier(lead_id, lead_dossier)
                    self.planner.plan_sequence(lead_id)
                    touch1 = self.drafter.draft_touch(lead_id, touch_number=1)
                    drafts_created += 1
                    self.db.update_lead_status(lead_id, status="AWAITING_APPROVAL", current_touch=0)
                    self.db.log_decision(
                        lead_id=lead_id,
                        stage="AUTONOMOUS_DISCOVERY",
                        decision="QUALIFIED_PROSPECT_ADDED",
                        reasoning=f"[{run_id}] Auto-discovered & qualified {p_name} ({p_role} at {comp_display}), company={company_fit_score}, buyer={dm_fit_score}, overall={overall_score}/100, email_status={email_check['status']}. Draft #{touch1['touch_id']} held in AWAITING_APPROVAL.",
                        metadata={"run_id": run_id, "fit_score": overall_score, "company_fit_score": company_fit_score, "decision_maker_fit_score": dm_fit_score, "touch_id": touch1["touch_id"], "email_status": email_check["status"]},
                    )
                    cand_rec = {
                        "run_id": run_id,
                        "company_name": comp_display,
                        "domain": domain,
                        "website": comp_disc.get("website", ""),
                        "industry": comp_disc.get("industry", ""),
                        "geography": profile.get("target_geography_raw", ""),
                        "company_size": comp_disc.get("company_size", ""),
                        "prospect_name": p_name,
                        "prospect_role": p_role,
                        "email": stored_email,
                        "email_status": email_check["status"],
                        "linkedin_url": p_linkedin,
                        "qualification_status": "QUALIFIED",
                        "decision_reason": reason,
                        "fit_score": overall_score,
                        "company_fit_score": company_fit_score,
                        "decision_maker_fit_score": dm_fit_score,
                        "overall_qualification_score": overall_score,
                        "score_breakdown": breakdown,
                        "verification": {"status": v_stat, **pv_meta},
                        "evidence": ev_payload,
                        "source_urls": p_urls,
                        "provenance": comp_prov,
                        "lead_id": lead_id,
                        "touch_id": touch1["touch_id"],
                    }
                    cand_rec["id"] = self.db.add_discovery_candidate(cand_rec)
                    qualified_list.append(cand_rec)
                    _update_work_item(
                        comp_entry,
                        "RESEARCHED",
                        candidate_id=cand_rec["id"],
                        qualification_status="QUALIFIED",
                    )
                else:
                    cand_rec = {
                        "run_id": run_id,
                        "company_name": comp_display,
                        "domain": domain,
                        "website": comp_disc.get("website", ""),
                        "industry": comp_disc.get("industry", ""),
                        "geography": profile.get("target_geography_raw", ""),
                        "company_size": comp_disc.get("company_size", ""),
                        "prospect_name": p_name,
                        "prospect_role": p_role,
                        "email": stored_email,
                        "email_status": email_check["status"],
                        "linkedin_url": p_linkedin,
                        "qualification_status": q_status,
                        "decision_reason": reason,
                        "fit_score": overall_score,
                        "company_fit_score": company_fit_score,
                        "decision_maker_fit_score": dm_fit_score,
                        "overall_qualification_score": overall_score,
                        "score_breakdown": breakdown,
                        "verification": {"status": v_stat, **pv_meta},
                        "evidence": ev_payload,
                        "source_urls": p_urls,
                        "provenance": comp_prov,
                    }
                    cand_rec["id"] = self.db.add_discovery_candidate(cand_rec)
                    _update_work_item(
                        comp_entry,
                        "RESEARCHED",
                        candidate_id=cand_rec["id"],
                        qualification_status=q_status,
                    )
                    if q_status == "REJECTED":
                        rejected_list.append(cand_rec)
                    else:
                        manual_review_list.append(cand_rec)

            llm_status_str = ""
            if self.ollama:
                if getattr(self.ollama, "last_fallback_reason", ""):
                    llm_status_str = f"Fallback ({self.ollama.last_fallback_reason})"
                elif getattr(self.ollama, "last_provider_used", ""):
                    llm_status_str = self.ollama.last_provider_used

            counts = {
                "search_results_retrieved": search_results_retrieved,
                "unique_companies_discovered": unique_companies_discovered,
                "companies_researched": companies_researched,
                "companies_discovered": unique_companies_discovered,
                "decision_makers_identified": decision_makers_identified,
                "qualified_added": len(qualified_list),
                "manual_review_count": len(manual_review_list),
                "rejected_count": len(rejected_list),
                "duplicates_skipped": len(duplicates_list),
                "drafts_created": drafts_created,
                "llm_status": llm_status_str,
            }
            run_status = "COMPLETED" if unique_companies_discovered > 0 else ("SEARCH_FAILED" if diag.get("status") == "SEARCH_FAILED" else "NO_RESULTS")
            self.db.complete_discovery_run(run_id, run_status, counts, warnings=run_warnings)
            self.db.log_decision(
                lead_id=0,
                stage="AUTONOMOUS_DISCOVERY",
                decision=f"DISCOVERY_RUN_{run_status}",
                reasoning=(
                    f"Run {run_id} for '{profile['product_name']}': search_results={search_results_retrieved}, "
                    f"unique_companies={unique_companies_discovered}, researched={companies_researched}, "
                    f"decision_makers={decision_makers_identified}, qualified={len(qualified_list)}, "
                    f"manual_review={len(manual_review_list)}, rejected={len(rejected_list)}, "
                    f"duplicates_skipped={len(duplicates_list)}, drafts={drafts_created}."
                ),
                metadata={
                    "run_id": run_id,
                    "counts": counts,
                    "queries": queries,
                    "diagnostics": run_diagnostics,
                },
            )

            return {
                "run_id": run_id,
                "status": run_status,
                "product_profile": profile,
                "settings_snapshot": settings_snapshot,
                "queries_executed": queries,
                "summary": counts,
                "qualified": qualified_list,
                "manual_review": manual_review_list,
                "rejected": rejected_list,
                "duplicates": duplicates_list,
                "warnings": run_warnings,
                "diagnostics": run_diagnostics,
            }

        except KeyboardInterrupt as exc:
            _exc_run_id = locals().get("run_id")
            _exc_counts_raw = locals().get("counts")
            if isinstance(_exc_counts_raw, dict) and _exc_counts_raw:
                _exc_counts = dict(_exc_counts_raw)
            else:
                _qualified = locals().get("qualified_list") or []
                _manual = locals().get("manual_review_list") or []
                _rejected = locals().get("rejected_list") or []
                _duplicates = locals().get("duplicates_list") or []
                _exc_counts = {
                    "search_results_retrieved": int(locals().get("search_results_retrieved", 0) or 0),
                    "unique_companies_discovered": int(locals().get("unique_companies_discovered", 0) or 0),
                    "companies_researched": int(locals().get("companies_researched", 0) or 0),
                    "companies_discovered": int(locals().get("unique_companies_discovered", 0) or 0),
                    "decision_makers_identified": int(locals().get("decision_makers_identified", 0) or 0),
                    "qualified_added": len(_qualified),
                    "manual_review_count": len(_manual),
                    "rejected_count": len(_rejected),
                    "duplicates_skipped": len(_duplicates),
                    "drafts_created": int(locals().get("drafts_created", 0) or 0),
                    "llm_status": str(locals().get("llm_status_str", "") or ""),
                }
            _exc_warnings = locals().get("run_warnings", []) or []
            _exc_diag = locals().get("run_diagnostics", {}) or {}
            if _exc_run_id:
                try:
                    self.db.mark_discovery_work_items_interrupted(
                        _exc_run_id,
                        reason=f"Discovery run interrupted: {exc}",
                    )
                except Exception:
                    pass
                try:
                    self.db.complete_discovery_run(_exc_run_id, "INTERRUPTED", _exc_counts, warnings=_exc_warnings)
                except Exception:
                    pass
                try:
                    self.db.log_decision(
                        lead_id=0,
                        stage="AUTONOMOUS_DISCOVERY",
                        decision="DISCOVERY_RUN_INTERRUPTED",
                        reasoning=f"Run {_exc_run_id} interrupted: {exc}",
                        metadata={"run_id": _exc_run_id, "counts": _exc_counts, "diagnostics": _exc_diag, "error": str(exc)},
                    )
                except Exception:
                    pass
            return {
                "run_id": _exc_run_id,
                "status": "INTERRUPTED",
                "error": str(exc),
                "error_code": "DISCOVERY_INTERRUPTED",
                "summary": _exc_counts,
                "warnings": _exc_warnings,
                "diagnostics": _exc_diag,
            }
        except Exception as exc:
            _exc_run_id = locals().get("run_id")
            _exc_counts_raw = locals().get("counts")
            if isinstance(_exc_counts_raw, dict) and _exc_counts_raw:
                _exc_counts = dict(_exc_counts_raw)
            else:
                _qualified = locals().get("qualified_list") or []
                _manual = locals().get("manual_review_list") or []
                _rejected = locals().get("rejected_list") or []
                _duplicates = locals().get("duplicates_list") or []
                _exc_counts = {
                    "search_results_retrieved": int(locals().get("search_results_retrieved", 0) or 0),
                    "unique_companies_discovered": int(locals().get("unique_companies_discovered", 0) or 0),
                    "companies_researched": int(locals().get("companies_researched", 0) or 0),
                    "companies_discovered": int(locals().get("unique_companies_discovered", 0) or 0),
                    "decision_makers_identified": int(locals().get("decision_makers_identified", 0) or 0),
                    "qualified_added": len(_qualified),
                    "manual_review_count": len(_manual),
                    "rejected_count": len(_rejected),
                    "duplicates_skipped": len(_duplicates),
                    "drafts_created": int(locals().get("drafts_created", 0) or 0),
                    "llm_status": str(locals().get("llm_status_str", "") or ""),
                }
            _exc_warnings = locals().get("run_warnings", []) or []
            _exc_diag = locals().get("run_diagnostics", {}) or {}
            if _exc_run_id:
                try:
                    self.db.mark_discovery_work_items_failed(
                        _exc_run_id,
                        reason=f"Discovery run failed: {exc}",
                    )
                except Exception:
                    pass
                try:
                    self.db.complete_discovery_run(_exc_run_id, "FAILED", _exc_counts, warnings=_exc_warnings)
                except Exception:
                    pass
                try:
                    self.db.log_decision(
                        lead_id=0,
                        stage="AUTONOMOUS_DISCOVERY",
                        decision="DISCOVERY_RUN_FAILED",
                        reasoning=f"Run {_exc_run_id} failed: {exc}",
                        metadata={"run_id": _exc_run_id, "counts": _exc_counts, "diagnostics": _exc_diag, "error": str(exc)},
                    )
                except Exception:
                    pass
            return {
                "run_id": _exc_run_id,
                "status": "FAILED",
                "error_code": "DISCOVERY_RUN_FAILED",
                "error": str(exc),
                "summary": _exc_counts,
                "warnings": _exc_warnings,
                "diagnostics": _exc_diag,
            }
    def get_discovery_review(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Retrieve the most recently completed discovery run (or the exact requested run_id)
        with candidate records and summary counts strictly scoped to that single run.
        """
        explicit_run_id = (run_id or "").strip() or None
        if explicit_run_id is not None:
            run = self.db.get_discovery_run(explicit_run_id)
        else:
            run = self.db.get_latest_discovery_run(completed_only=True)
            if not run:
                runs = self.db.list_discovery_runs(limit=1)
                run = runs[0] if runs else None

        if not run:
            return {
                "run": None,
                "requested_run_id": explicit_run_id,
                "runs": self.db.list_discovery_runs(limit=10),
                "summary": {},
                "qualified": [],
                "manual_review": [],
                "rejected": [],
                "duplicates": [],
                "diagnostics": {},
            }

        selected_run_id = run["run_id"]
        # Structured-provider diagnostics are persisted with the run's decision log; surface
        # them here so review/retrieval reports partial provider failures (D4).
        run_diagnostics = self.db.get_discovery_run_diagnostics(selected_run_id)
        cands = [
            c for c in self.db.get_discovery_candidates(run_id=selected_run_id, limit=500)
            if c.get("run_id") == selected_run_id
        ]
        qualified = [c for c in cands if c.get("qualification_status") == "QUALIFIED"]
        manual_review = [c for c in cands if c.get("qualification_status") == "MANUAL_REVIEW"]
        rejected = [c for c in cands if c.get("qualification_status") == "REJECTED"]
        duplicates = [c for c in cands if c.get("qualification_status") == "DUPLICATE_SKIPPED"]
        work_items = self.db.get_discovery_work_items(selected_run_id)
        work_item_summary = {
            stage: sum(1 for item in work_items if item.get("stage_status") == stage)
            for stage in ("DISCOVERED", "RESEARCHING", "RESEARCHED", "FAILED", "INTERRUPTED")
        }

        summary = {
            "search_results_retrieved": int(run.get("search_results_retrieved", 0) or 0),
            "unique_companies_discovered": int(run.get("unique_companies_discovered", run.get("companies_discovered", 0)) or 0),
            "companies_researched": int(run.get("companies_researched", run.get("companies_discovered", 0)) or 0),
            "companies_discovered": int(run.get("companies_discovered", 0) or 0),
            "decision_makers_identified": int(run.get("decision_makers_identified", 0) or 0),
            "qualified_added": int(run.get("qualified_added", len(qualified)) or 0),
            "manual_review_count": int(run.get("manual_review_count", len(manual_review)) or 0),
            "rejected_count": int(run.get("rejected_count", len(rejected)) or 0),
            "duplicates_skipped": int(run.get("duplicates_skipped", len(duplicates)) or 0),
            "drafts_created": int(run.get("drafts_created", 0) or 0),
            "llm_status": run.get("llm_status", ""),
        }
        return {
            "run": run,
            "requested_run_id": explicit_run_id,
            "runs": self.db.list_discovery_runs(limit=10),
            "summary": summary,
            "qualified": qualified,
            "manual_review": manual_review,
            "rejected": rejected,
            "duplicates": duplicates,
            "work_items": work_items,
            "work_item_summary": work_item_summary,
            "diagnostics": run_diagnostics,
        }

    def promote_manual_review_candidate(self, candidate_id: int) -> Dict[str, Any]:
        """Allow human reviewer to promote a MANUAL_REVIEW candidate after inspecting evidence."""
        cand = self.db.get_discovery_candidate(candidate_id)
        if not cand:
            raise ValueError(f"Discovery candidate #{candidate_id} not found.")
        p_name = (cand.get("prospect_name") or "").strip()
        comp_name = (cand.get("company_name") or "").strip()
        if not p_name:
            raise ValueError("Candidate has no verified decision-maker name; add a specific prospect before promoting.")

        cand_status = str(cand.get("qualification_status") or "").strip().upper()
        if cand_status != "MANUAL_REVIEW":
            raise ValueError(
                f"Candidate #{candidate_id} cannot be promoted from status '{cand_status or 'MISSING'}'; only MANUAL_REVIEW candidates may be promoted."
            )

        run_id = cand.get("run_id")
        run = self.db.get_discovery_run(str(run_id)) if run_id else None
        if not run:
            raise ValueError(f"Discovery candidate #{candidate_id} has no valid source run.")
        run_status = str(run.get("status") or "").strip().upper()
        if run_status not in {"COMPLETED", "MANUAL_QUEUE"}:
            raise ValueError(
                f"Discovery candidate #{candidate_id} source run status '{run.get('status')}' is not promotion-eligible."
            )

        latest_for_identity = self.db.get_discovery_candidate_by_identity(
            cand.get("company_name"), cand.get("prospect_name")
        )
        if latest_for_identity is not None and int(latest_for_identity.get("id")) != int(cand.get("id")):
            raise ValueError(
                f"Discovery candidate #{candidate_id} is not the latest authoritative decision for this identity."
            )

        raw_email = "" if cand.get("email") in (None, "", "NOT_PROVIDED") else cand["email"]
        email_check = validate_email_address(raw_email)
        dup = self.db.find_duplicate_lead(p_name, comp_name, email=email_check["email"], domain=cand.get("domain", ""))
        if dup:
            raise ValueError(f"Duplicate prospect already exists as Lead #{dup['id']} ({dup['name']} @ {dup['company']}).")

        ev_data = cand.get("evidence") or {}
        comp_disc_stub = {
            "company_name": comp_name,
            "domain": cand.get("domain", ""),
            "website": cand.get("website", ""),
            "industry": cand.get("industry", "Unknown / Unverified"),
            "company_overview": ev_data.get("company_overview", ""),
            "verified_facts": ev_data.get("verified_facts", []),
            "sources_retrieved": [{"url": u, "title": ev_data.get("source_title", "")} for u in (cand.get("source_urls") or [])],
            "source_provenance": cand.get("provenance") or {},
        }
        p_stub = {
            "name": p_name,
            "designation": cand.get("prospect_role", ""),
            "verification_status": (cand.get("verification") or {}).get("status", "MANUAL_PROMOTED"),
            "person_verification": cand.get("verification") or {},
            "source_url": ev_data.get("source_url", ""),
            "source_title": ev_data.get("source_title", ""),
        }
        fit_stub = {
            "fit_score": cand.get("fit_score", 0),
            "score_breakdown": cand.get("score_breakdown") or {},
            "explanation": ev_data.get("explanation", ""),
            "confidence": 0.55,
        }

        lead_id = self.db.create_lead(
            name=p_name,
            company=comp_name,
            role=cand.get("prospect_role", ""),
            email=email_check["email"],
            linkedin_url=cand.get("linkedin_url", ""),
            industry=cand.get("industry", ""),
            email_status=email_check["status"],
            discovery_run_id=cand.get("run_id"),
            fit_score=cand.get("fit_score", 0),
            qualification_status="MANUAL_PROMOTED",
            discovery_source_urls=cand.get("source_urls") or [],
        )
        dossier = self._build_dossier_from_discovery(comp_disc_stub, p_stub, email_check, fit_stub, cand.get("run_id", ""))
        self.db.save_research_dossier(lead_id, dossier)
        self.planner.plan_sequence(lead_id)
        touch1 = self.drafter.draft_touch(lead_id, touch_number=1)
        self.db.update_lead_status(lead_id, status="AWAITING_APPROVAL", current_touch=0)
        self.db.mark_candidate_promoted(candidate_id, lead_id, touch_id=touch1["touch_id"])
        self.db.log_decision(
            lead_id=lead_id,
            stage="MANUAL_REVIEW",
            decision="CANDIDATE_PROMOTED",
            reasoning=f"Human reviewer promoted candidate #{candidate_id} ({p_name} at {comp_name}). Draft #{touch1['touch_id']} awaiting approval.",
            metadata={"candidate_id": candidate_id, "touch_id": touch1["touch_id"]},
        )
        return {"lead_id": lead_id, "touch": touch1, "email_validation": email_check}
