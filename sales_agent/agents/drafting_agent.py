import json
from typing import Any, Dict, List, Optional
from sales_agent.llm.ollama_client import OllamaClient
from sales_agent.config import config
from sales_agent.db import Database
from sales_agent.verification import (
    clean_complete_sentence,
    format_capability_clause,
    validate_outreach_draft,
)


class DraftingAgent:
    """
    Universal personalized message-drafting agent:
    Uses ONLY verified prospect/company evidence, verified product-to-company fit,
    and user-configured product/sender settings.
    Never inserts truncated snippets, invented news, unsupported problems,
    wrong company names, or broken sentences. Falls back cleanly to a polite
    neutral introduction when reliable personalization evidence is unavailable.
    """

    def __init__(self, ollama: OllamaClient, db: Database):
        self.ollama = ollama
        self.db = db

    @staticmethod
    def _extract_usable_facts(dossier: Dict[str, Any]) -> List[Dict[str, str]]:
        """Return only facts verified by fetched article content or verified demo/reference datasets."""
        if not isinstance(dossier, dict):
            return []

        pv = dossier.get("person_verification") or {}
        pv_status = pv.get("status", "")
        # If prospect association or employment is broken/outdated, do not attach potentially mismatched company claims
        if pv_status in ("COMPANY_MISMATCH", "OUTDATED_EMPLOYMENT"):
            return []

        nv = dossier.get("news_verification") or {}
        blocked_titles = {
            (u.get("title") or "").strip().lower()
            for u in (nv.get("unverified_items") or [])
            if any(flag in (u.get("issues") or []) for flag in ("FUTURE_DATED", "CONFLICTING", "STALE", "UNRELATED_ENTITY"))
            and u.get("title")
        }

        is_reference_or_demo = dossier.get("search_status") == "DEMO_REALISTIC_CONTEXT" or dossier.get("data_source") == "VERIFIED_RESEARCH"
        candidate_list = dossier.get("verified_facts") or dossier.get("facts") or []

        usable: List[Dict[str, str]] = []
        for f in candidate_list:
            if isinstance(f, dict):
                raw_txt = str(f.get("fact") or "").strip()
                s_title = str(f.get("source_title") or "").strip()
                is_ver_flag = f.get("is_verified_fact")
                tier = str(f.get("verification_tier") or "")
            else:
                raw_txt = str(f).strip()
                s_title = ""
                is_ver_flag = None
                tier = ""

            if not raw_txt or "NOT FOUND" in raw_txt.upper() or "UNKNOWN / UNVERIFIED" in raw_txt.upper():
                continue
            if raw_txt.lower() in blocked_titles or (s_title and s_title.lower() in blocked_titles):
                continue
            if tier in ("SNIPPET_ONLY_UNVERIFIED", "FUTURE_DATED", "CONFLICTING", "STALE", "NOT_FOUND"):
                continue
            # Never treat an unverified snippet as verified fact unless dossier is an explicit verified demo/reference dataset
            if is_ver_flag is False and not is_reference_or_demo:
                continue

            usable.append({
                "fact": clean_complete_sentence(raw_txt, max_len=160),
                "source_title": s_title,
            })
        return usable

    def draft_touch(self, lead_id: int, touch_number: int) -> Dict[str, Any]:
        lead = self.db.get_lead(lead_id)
        if not lead:
            raise ValueError(f"Lead {lead_id} not found.")

        dossier = lead.get("research_dossier") if isinstance(lead.get("research_dossier"), dict) else {}
        settings = self.db.get_product_settings()

        sender_name = (settings.get("sender_name") or "Our Team").strip()
        company_name = (settings.get("company_name") or "Our Company").strip()
        product_name = (settings.get("product_name") or "Our Product").strip()
        what_it_does = (settings.get("what_it_does") or settings.get("product_description") or "helps teams streamline operations").strip()
        problems_solved = (settings.get("problems_solved") or "").strip()
        calendly_link = (settings.get("calendly_link") or "").strip()

        touch_rule = next((r for r in config.sequence_rules if r.touch_number == touch_number), None)
        channel = touch_rule.channel if touch_rule else "email"
        intent = touch_rule.intent if touch_rule else f"Touch {touch_number}"
        touch_desc = touch_rule.description if touch_rule else ""

        usable_facts = self._extract_usable_facts(dossier)
        formatted_facts = [
            f"{f['fact']} (Source: {f['source_title']})" if f["source_title"] else f["fact"]
            for f in usable_facts
        ]
        has_real_facts = len(formatted_facts) > 0

        lead_name = (lead.get("name") or "").strip()
        lead_comp = (lead.get("company") or "").strip()
        pv = dossier.get("person_verification") or {}
        raw_role = (lead.get("role") or "").strip()
        if pv.get("status") in ("VERIFIED", "ROLE_CONFLICT") and pv.get("verified_role") and pv.get("verified_role") != "UNKNOWN / UNVERIFIED":
            display_role = pv["verified_role"]
        elif pv.get("status") in ("UNVERIFIED", "UNKNOWN", "ROLE_NOT_VERIFIED", "COMPANY_MISMATCH", "OUTDATED_EMPLOYMENT") and pv:
            display_role = ""
        else:
            display_role = "" if raw_role.upper() in ("", "UNKNOWN", "UNKNOWN / UNVERIFIED", "EXECUTIVE") else raw_role

        system_prompt = (
            "You are a professional, transparent B2B sales copywriter. "
            "STRICT INTEGRITY RULES: "
            "1. Use ONLY the configured sender and product details: "
            f"Sender: {sender_name}, Company: {company_name}, Product: {product_name}. "
            "2. ABSOLUTELY FORBIDDEN: Do NOT invent statistics, metrics, percentages, announcements, or operational problems. "
            "3. Only cite facts listed in VERIFIED RESEARCH FACTS. Do NOT copy truncated fragments or '...' ellipses. "
            "4. If VERIFIED RESEARCH FACTS is empty, write a concise, neutral, polite professional introduction referencing only verified company/role context. "
            "5. Ensure every sentence is grammatically complete and well-formed, under 110 words."
        )

        user_prompt = f"""
Draft Touch #{touch_number} for this lead:

LEAD:
- Name: {lead_name}
- Verified Role: {display_role or 'Not verified'}
- Company: {lead_comp}
- Industry: {lead.get('industry', 'Business')}

VERIFIED RESEARCH FACTS:
{json.dumps(formatted_facts if has_real_facts else ['NONE — WRITE NEUTRAL INTRODUCTION'], indent=2)}

MY PRODUCT & SENDER DETAILS (Use ONLY these):
- Sender Name: {sender_name}
- Company: {company_name}
- Product Name: {product_name}
- What It Does: {what_it_does}
{f'- Problems Solved: {problems_solved}' if problems_solved else ''}
{f'- Calendar Link: {calendly_link}' if calendly_link else ''}
- CRITICAL: NEVER say "I noticed your recent growth" or claim company expansion/problems unless listed in VERIFIED RESEARCH FACTS above.

TOUCH REQUIREMENTS:
- Channel: {channel.upper()}
- Sequence Intent: {intent}
- Goal: {touch_desc}

Provide your response as a valid JSON object with these exact keys:
{{
  "subject": "Concise subject line under 7 words (empty string if LinkedIn)",
  "content": "Complete, grammatical message text",
  "researched_evidence_used": "Exact verified fact/capability used, or 'Neutral professional introduction (no verified external news)'",
  "call_to_action": "Specific low-friction question or CTA"
}}
"""

        feature_fit = dossier.get("feature_fit") or {}
        mf = feature_fit.get("matched_feature") if isinstance(feature_fit.get("matched_feature"), dict) else {}
        feature_name = feature_fit.get("feature") or feature_fit.get("name") or mf.get("name") or ""
        tailored_hook = clean_complete_sentence(feature_fit.get("tailored_pitch_hook") or "", max_len=160)
        cap_clause = format_capability_clause(what_it_does)

        if usable_facts:
            fact_sentence = usable_facts[0]["fact"]
            opening = f"I noticed {lead_comp}'s recent update: {fact_sentence}."
            if tailored_hook and "NOT FOUND" not in tailored_hook.upper() and "..." not in tailored_hook and has_real_facts:
                opening = f"{tailored_hook}."
            evidence_used = f"Referenced verified fact: {fact_sentence}"
        elif dossier.get("company_overview") and dossier.get("company_overview") not in ("NOT FOUND", "Search Failed", "UNKNOWN / UNVERIFIED") and not str(dossier.get("company_overview")).lower().startswith("overview for"):
            ov_clean = clean_complete_sentence(dossier["company_overview"], max_len=140)
            role_phrase = f" in your role as {display_role}" if display_role else ""
            if ov_clean:
                opening = f"Given {lead_comp}'s focus ({ov_clean}), I wanted to connect{role_phrase}."
            else:
                opening = f"I am reaching out to introduce our work{role_phrase} at {lead_comp}."
            evidence_used = "Verified company overview & role alignment"
        else:
            if display_role:
                opening = f"I am reaching out to introduce our work as you lead initiatives as {display_role} at {lead_comp}."
            else:
                opening = f"I am reaching out with a brief professional introduction regarding {lead_comp}."
            evidence_used = "Neutral professional introduction (no verified external announcements)"

        if feature_name:
            pitch_intro = f"At {company_name}, we built {product_name} ({feature_name}) to {cap_clause}."
        else:
            pitch_intro = f"At {company_name}, we built {product_name} to {cap_clause}."

        safe_cal = calendly_link if calendly_link.startswith(("http://", "https://")) else ""
        cal_line = f" You can also grab a time here: {safe_cal}" if safe_cal else ""

        if touch_number == 2 and channel == "linkedin":
            fallback_subject = ""
            fallback_body = (
                f"Hi {lead_name}, {opening} "
                f"At {company_name}, {product_name} helps teams {cap_clause}. "
                f"Happy to share a short note if relevant to your work at {lead_comp}.\n\n"
                f"— {sender_name}, {company_name}"
            )
            fallback_cta = "Open to connecting on LinkedIn"
        elif touch_number == 3:
            fallback_subject = f"How {product_name} supports {lead_comp}" if channel == "email" else ""
            fallback_body = (
                f"Hi {lead_name},\n\n"
                f"Following up on my earlier note. {pitch_intro}\n\n"
                f"{f'Teams typically focus on solving {problems_solved}. ' if problems_solved else ''}"
                f"I'd be glad to walk through how this could apply to {lead_comp}'s workflow in 10 minutes.{cal_line}\n\n"
                f"Best regards,\n{sender_name}\n{company_name}"
            )
            fallback_cta = "10-minute workflow walkthrough"
        elif touch_number >= 4:
            fallback_subject = f"Closing the loop — {product_name}" if channel == "email" else ""
            fallback_body = (
                f"Hi {lead_name},\n\n"
                f"I'll keep this brief and close the loop for now. If {product_name} from {company_name} "
                f"becomes relevant to {lead_comp} down the road, feel free to reply anytime.{cal_line}\n\n"
                f"Wishing you and the {lead_comp} team all the best,\n{sender_name}\n{company_name}"
            )
            fallback_cta = "Open door whenever timing fits"
        else:
            fallback_subject = f"Introduction regarding {lead_comp}" if channel == "email" else ""
            fallback_body = (
                f"Hi {lead_name},\n\n"
                f"{opening}\n\n"
                f"{pitch_intro}\n\n"
                f"Would you be open to a brief 10-minute introductory conversation this week?{cal_line}\n\n"
                f"Best regards,\n{sender_name}\n{company_name}"
            )
            fallback_cta = "10-minute introductory conversation this week"

        fallback_draft = {
            "subject": fallback_subject,
            "content": fallback_body,
            "researched_evidence_used": evidence_used,
            "call_to_action": fallback_cta,
        }

        try:
            draft_res = self.ollama.generate_json(user_prompt, system_prompt=system_prompt, fallback_dict=fallback_draft)
            content = (draft_res.get("content") or "").strip()
            subj = (draft_res.get("subject") or "").strip() or (fallback_draft["subject"] if channel == "email" else "")
            if sender_name and sender_name not in content:
                content = f"{content.rstrip()}\n\nBest regards,\n{sender_name}\n{company_name}"
            elif company_name and company_name not in content:
                content = f"{content.rstrip()}\n{company_name}"
            draft_res["content"] = content
            draft_res["subject"] = subj if channel == "email" else ""
            # Validate quality, completeness, and evidence compliance; replace with verified fallback if flawed
            check = validate_outreach_draft(draft_res["subject"], draft_res["content"], lead, dossier, settings)
            missing_product = bool(product_name and product_name.lower() not in draft_res["content"].lower())
            if (
                not check["is_valid"]
                or missing_product
                or (sender_name and sender_name not in draft_res["content"])
                or (company_name and company_name not in draft_res["content"])
            ):
                draft_res = fallback_draft
                check = validate_outreach_draft(draft_res["subject"], draft_res["content"], lead, dossier, settings)
        except Exception:
            draft_res = fallback_draft
            check = validate_outreach_draft(draft_res["subject"], draft_res["content"], lead, dossier, settings)

        touch_id = self.db.save_touch(
            lead_id=lead_id,
            touch_number=touch_number,
            channel=channel,
            subject=draft_res.get("subject", ""),
            content=draft_res.get("content", ""),
            evidence=draft_res.get("researched_evidence_used", ""),
        )

        self.db.log_decision(
            lead_id=lead_id,
            stage="DRAFTING",
            decision=f"DRAFTED_TOUCH_{touch_number}_AWAITING_APPROVAL",
            reasoning=f"Generated {channel.upper()} draft for Touch #{touch_number}. Grounded in: {draft_res.get('researched_evidence_used', '')}. Status set to Awaiting Human Approval.",
            metadata={"touch_id": touch_id, "channel": channel, "touch_number": touch_number, "draft_quality_valid": check["is_valid"]},
        )

        draft_res["touch_id"] = touch_id
        draft_res["status"] = "AWAITING_APPROVAL"
        draft_res["validation"] = check
        return draft_res
