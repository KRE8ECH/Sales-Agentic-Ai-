import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)

_LEGAL_ENTITY_SUFFIX_ONLY_RE = re.compile(
    r"^(?:inc\.?|incorporated|corp\.?|corporation|llc|ltd\.?|limited|plc|gmbh|llp|co\.?|s\.a\.|pvt\.?\s*ltd\.?|ag|nv)$",
    re.IGNORECASE,
)

_ROLE_KEYWORDS_RE = re.compile(
    r"\b(?:ceo|cto|cfo|coo|ciso|cio|cmo|cro|cpo|vp|svp|evp|avp|"
    r"vice\s+president|chief\s+[a-z]+\s+officer|president|"
    r"founder|co-?founder|managing\s+director|executive\s+director|director|"
    r"head\s+of|general\s+manager|manager|partner|principal|chair(?:man|woman|person)?|"
    r"architect|engineer|scientist|officer|controller|administrator|supervisor|"
    r"lead|advisor|adviser|executive)\b",
    re.IGNORECASE,
)

_KNOWN_INDUSTRIES = {
    "technology", "tech", "software", "saas", "enterprise software", "ai",
    "artificial intelligence", "fintech", "finance", "financial services",
    "banking", "payments", "healthcare", "healthtech", "biotech", "pharma",
    "medical", "manufacturing", "industrial", "automotive", "aerospace",
    "logistics", "supply chain", "retail", "e-commerce", "ecommerce",
    "energy", "telecom", "telecommunications", "cybersecurity", "security",
    "education", "edtech", "real estate", "media", "consulting", "cloud",
    "developer tools", "insurance", "insurtech",
}

_PAST_EMPLOYMENT_RE = re.compile(
    r"\b(?:former|formerly|previously|previous|ex-[a-z]+|retired|stepped\s+down|"
    r"left\s+(?:the\s+)?(?:role|company|firm|position)|departed|"
    r"used\s+to\s+(?:work|serve|lead)|worked\s+(?:at|for)|no\s+longer\s+(?:at|with)|"
    r"until\s+20\d{2}|from\s+20\d{2}\s+to\s+20\d{2}|20\d{2}\s*[-–—]\s*20\d{2})\b",
    re.IGNORECASE,
)

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_CONTRADICTION_PAIRS: List[Tuple[Tuple[str, ...], Tuple[str, ...], str]] = [
    (
        ("acquired", "acquisition completed", "merger closed", "bought", "deal closed"),
        ("called off", "cancelled", "canceled", "terminated deal", "terminated acquisition", "rejected takeover", "failed to acquire"),
        "Acquisition / deal completion vs cancellation conflict",
    ),
    (
        ("profitable", "record revenue", "expansion", "hiring surge", "opened new"),
        ("bankruptcy", "insolvency", "chapter 11", "shutting down", "ceased operations", "liquidating"),
        "Growth/expansion vs insolvency/shutdown conflict",
    ),
    (
        ("raised series", "closed funding", "secured funding"),
        ("funding collapsed", "failed to raise", "shut down", "ceased operations"),
        "Funding success vs failure/closure conflict",
    ),
    (
        ("appointed ceo", "named ceo", "new ceo", "serves as ceo"),
        ("resigned as ceo", "stepped down as ceo", "fired ceo", "replaced as ceo", "ousted as ceo"),
        "Executive appointment vs departure conflict",
    ),
]


def validate_email_address(email: Optional[str]) -> Dict[str, Any]:
    """
    Validate an email address strictly without inventing or autocorrecting domains.
    Distinguishes strictly between VALID, INVALID, and NOT_PROVIDED.
    """
    if email is None or not str(email).strip():
        return {
            "email": "",
            "status": "NOT_PROVIDED",
            "is_valid": False,
            "reason": "Email address not provided.",
        }

    raw = str(email).strip()
    if raw.lower() in {"n/a", "na", "none", "null", "unknown", "not provided", "not_provided", "-", "--", "unavailable"}:
        return {
            "email": "",
            "status": "NOT_PROVIDED",
            "is_valid": False,
            "reason": "Email address not provided.",
        }
    if len(raw) > 254 or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": "Email contains spaces, control characters, or exceeds maximum length.",
        }

    if raw.count("@") != 1:
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": "Email must contain exactly one '@' symbol.",
        }

    local_part, domain_part = raw.split("@", 1)
    if not (1 <= len(local_part) <= 64) or local_part.startswith(".") or local_part.endswith(".") or ".." in local_part:
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": "Email local part is malformed.",
        }

    if not domain_part or ".." in domain_part or "." not in domain_part or domain_part.startswith(".") or domain_part.endswith("."):
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": "Email domain is malformed.",
        }

    labels = domain_part.split(".")
    for lbl in labels:
        if not (1 <= len(lbl) <= 63) or lbl.startswith("-") or lbl.endswith("-") or not re.fullmatch(r"[A-Za-z0-9\-]+", lbl):
            return {
                "email": raw,
                "status": "INVALID",
                "is_valid": False,
                "reason": "Email domain contains invalid label characters.",
            }

    tld = labels[-1].lower()
    if not re.fullmatch(r"[a-z]{2,24}", tld) or tld in {"invalid", "local", "localhost", "arpa", "test"}:
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": f"Email top-level domain '.{tld}' is invalid or reserved.",
        }

    if not _EMAIL_RE.fullmatch(raw):
        return {
            "email": raw,
            "status": "INVALID",
            "is_valid": False,
            "reason": "Email syntax failed RFC validation.",
        }

    return {
        "email": raw,
        "status": "VALID",
        "is_valid": True,
        "reason": "Valid email syntax.",
    }


def _merge_legal_suffix_tokens(parts: List[str]) -> List[str]:
    """Re-attach comma-split legal entity suffixes (e.g. ['Acme', 'Inc.'] -> ['Acme, Inc.'])."""
    merged: List[str] = []
    for p in parts:
        tok = p.strip()
        if not tok:
            continue
        if merged and _LEGAL_ENTITY_SUFFIX_ONLY_RE.fullmatch(tok):
            merged[-1] = f"{merged[-1]}, {tok}"
        else:
            merged.append(tok)
    return merged


def _strip_command_prefix(text: str) -> str:
    return re.sub(
        r"^(?:please\s+|can\s+you\s+)?(?:research|prospect|add\s+lead|add|lookup|find)\s+",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip()


_EXPLICIT_ROLE_STARTER_RE = re.compile(
    r"^(?:ceo|cto|cfo|coo|ciso|cio|cmo|cro|cpo|vp|svp|evp|avp|"
    r"vice\s+president|chief\b|president\b|founder\b|co-?founder\b|"
    r"managing\s+director|executive\s+director|director\b|head\s+of\b|"
    r"general\s+manager|manager\b|senior\s+manager|chair(?:man|woman)?\b)",
    re.IGNORECASE,
)

_COMPANY_CORP_SUFFIX_RE = re.compile(
    r"\b(?:inc\.?|incorporated|corp\.?|corporation|llc|ltd\.?|limited|plc|gmbh|llp|"
    r"group|bank|holdings|enterprises|motors|robotics|industries|semiconductors|mfg|manufacturing)$",
    re.IGNORECASE,
)


def _looks_like_job_title(tok: str) -> bool:
    clean = (tok or "").strip()
    if not clean:
        return False
    if _EXPLICIT_ROLE_STARTER_RE.match(clean):
        return True
    if _COMPANY_CORP_SUFFIX_RE.search(clean):
        return False
    return bool(_ROLE_KEYWORDS_RE.search(clean))


def _looks_like_industry(tok: str) -> bool:
    low = re.sub(r"\s+", " ", (tok or "").strip().lower())
    if low in _KNOWN_INDUSTRIES:
        return True
    return any(f"{ind} industry" == low or f"{ind} sector" == low for ind in _KNOWN_INDUSTRIES)


def parse_prospect_identity(raw_input: str) -> Dict[str, Any]:
    """
    Universally parse a prospect specification into clean separated identity fields:
      - name
      - company
      - role
      - email (+ email_validation status)
      - industry
    Supports comma/pipe/semicolon lists, 'Name at Company, Role', and labeled key-value input,
    while never merging company name and job title.
    """
    if not raw_input or not str(raw_input).strip():
        return {
            "name": "", "company": "", "role": "", "email": "",
            "email_status": "NOT_PROVIDED", "industry": "", "parsed_ok": False,
        }

    text = str(raw_input).strip().rstrip(".!?;:")
    # Preserve email punctuation while cleaning wrapping markdown quotes
    cleaned = re.sub(r'[\'"`\*]', "", text).strip()

    # 1. Key-value labeled form (Name: X, Company: Y, Role: Z, Email: E, Industry: I)
    kv_pattern = re.compile(
        r"\b(name|full\s+name|prospect|company|organization|org|role|title|job\s+title|designation|email|e-mail|industry|sector)\s*:\s*",
        re.IGNORECASE,
    )
    kv_matches = list(kv_pattern.finditer(cleaned))
    if len(kv_matches) >= 2:
        fields = {"name": "", "company": "", "role": "", "email": "", "industry": ""}
        for idx, m in enumerate(kv_matches):
            raw_key = m.group(1).lower().strip()
            start = m.end()
            end = kv_matches[idx + 1].start() if idx + 1 < len(kv_matches) else len(cleaned)
            val = cleaned[start:end].strip(" ,|;\n\t")
            if raw_key in ("name", "full name", "prospect"):
                fields["name"] = val
            elif raw_key in ("company", "organization", "org"):
                fields["company"] = val
            elif raw_key in ("role", "title", "job title", "designation"):
                fields["role"] = val
            elif raw_key in ("email", "e-mail"):
                fields["email"] = val
            elif raw_key in ("industry", "sector"):
                fields["industry"] = val
        ev = validate_email_address(fields["email"])
        return {
            "name": fields["name"],
            "company": fields["company"],
            "role": fields["role"],
            "email": ev["email"],
            "email_status": ev["status"],
            "industry": fields["industry"],
            "parsed_ok": bool(fields["name"] and fields["company"]),
        }

    body = _strip_command_prefix(cleaned)

    # 2. "Name at Company, Role, Email, Industry" form
    at_split = re.split(r"\s+at\s+", body, maxsplit=1, flags=re.IGNORECASE)
    if len(at_split) == 2 and at_split[0].strip() and at_split[1].strip():
        name_part = at_split[0].strip(" ,|;")
        rhs = at_split[1].strip()
        # Support "Company as Role" or delimited RHS
        rhs = re.sub(r"\s+as\s+", ", ", rhs, count=1, flags=re.IGNORECASE)
        rhs_tokens = _merge_legal_suffix_tokens(re.split(r"\s*[,|;]\s*", rhs))

        email_val = ""
        industry_val = ""
        role_parts: List[str] = []
        company_parts: List[str] = []

        for tok in rhs_tokens:
            if not tok:
                continue
            if "@" in tok and not email_val:
                email_val = tok.strip("<>() ")
                continue
            if not company_parts and not _looks_like_job_title(tok):
                company_parts.append(tok)
            elif _looks_like_industry(tok) and (role_parts or company_parts):
                industry_val = tok
            elif _looks_like_job_title(tok):
                role_parts.append(tok)
            elif not role_parts and company_parts:
                role_parts.append(tok)
            else:
                industry_val = industry_val or tok

        comp_val = company_parts[0] if company_parts else (rhs_tokens[0] if rhs_tokens else "")
        role_val = ", ".join(role_parts).strip()
        ev = validate_email_address(email_val)
        return {
            "name": name_part,
            "company": comp_val,
            "role": role_val,
            "email": ev["email"],
            "email_status": ev["status"],
            "industry": industry_val,
            "parsed_ok": bool(name_part and comp_val),
        }

    # 3. Delimited identity: "Alex Morgan, Example Corp, CEO" / "Name | Company | Role | Email | Industry"
    if any(sep in body for sep in (",", "|", ";")):
        raw_parts = re.split(r"\s*[,|;]\s*", body)
        parts = _merge_legal_suffix_tokens(raw_parts)
        if len(parts) >= 2:
            email_val = ""
            non_email: List[str] = []
            for p in parts:
                # Extract email token cleanly if inline (contains '@')
                if "@" in p:
                    # Extract if email is standalone or trailing word like "CEO jane@acme.com"
                    sub_m = re.search(r"([^\s,;<>]+@[^\s,;<>]*)", p)
                    if sub_m:
                        email_cand = sub_m.group(1)
                        if not email_val:
                            email_val = email_cand
                        rem = (p[:sub_m.start()] + p[sub_m.end():]).strip(" ,;<>()")
                        if rem:
                            non_email.append(rem)
                        continue
                non_email.append(p)

            name_val = non_email[0] if len(non_email) >= 1 else ""
            comp_val = ""
            role_val = ""
            industry_val = ""

            rem_parts = non_email[1:]
            for tok in rem_parts:
                # Never merge company and role
                if "@" in tok and not email_val:
                    email_val = tok
                elif not role_val and _looks_like_job_title(tok):
                    role_val = tok
                elif _looks_like_industry(tok) and comp_val and not industry_val:
                    industry_val = tok
                elif not comp_val:
                    comp_val = tok
                elif not role_val:
                    role_val = tok
                elif not industry_val:
                    industry_val = tok

            ev = validate_email_address(email_val)
            return {
                "name": name_val.strip(),
                "company": comp_val.strip(),
                "role": role_val.strip(),
                "email": ev["email"],
                "email_status": ev["status"],
                "industry": industry_val.strip(),
                "parsed_ok": bool(name_val.strip() and comp_val.strip()),
            }

    return {
        "name": "", "company": "", "role": "", "email": "",
        "email_status": "NOT_PROVIDED", "industry": "", "parsed_ok": False,
    }


def extract_publication_date(item: Dict[str, Any]) -> Optional[date]:
    """
    Extract publication date from HTML meta/time tags, JSON-LD, item['published_date'],
    URL path segments, or snippet text.
    """
    explicit = item.get("published_date")
    if explicit:
        parsed = _parse_date_string(str(explicit))
        if parsed:
            return parsed

    raw_html = item.get("raw_html") or ""
    if raw_html:
        meta_patterns = [
            r'<meta\b[^>]*(?:property|name)=["\'](?:article:published_time|og:published_time|publish_date|pubdate|date|dc\.date\.issued|datePublished)["\'][^>]*content=["\']([^"\']+)["\']',
            r'<meta\b[^>]*content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:article:published_time|og:published_time|publish_date|pubdate|date)["\']',
            r'"datePublished"\s*:\s*"([^"]+)"',
            r'<time\b[^>]*datetime=["\']([^"\']+)["\']',
        ]
        for pat in meta_patterns:
            m = re.search(pat, raw_html[:50000], re.IGNORECASE)
            if m:
                parsed = _parse_date_string(m.group(1))
                if parsed:
                    return parsed

    url = item.get("url") or ""
    url_date = re.search(r"/(20\d{2})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?:/|$)", url)
    if url_date:
        try:
            y = int(url_date.group(1))
            mo = int(url_date.group(2))
            d = int(url_date.group(3) or 1)
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return date(y, mo, min(d, 28 if mo == 2 else d))
        except ValueError:
            pass

    text = f"{item.get('title', '')} {item.get('snippet', '')} {item.get('fetched_text', '')[:1200]}"
    return _parse_date_string(text)


def _parse_date_string(text: str) -> Optional[date]:
    if not text:
        return None
    # ISO YYYY-MM-DD
    iso_m = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", text)
    if iso_m:
        try:
            return date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
        except ValueError:
            pass

    # Month DD, YYYY
    mdy_m = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"\.?\s+(\d{1,2}),?\s+(20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if mdy_m:
        mo = _MONTH_MAP.get(mdy_m.group(1).lower().rstrip("."))
        if mo:
            try:
                return date(int(mdy_m.group(3)), mo, int(mdy_m.group(2)))
            except ValueError:
                pass

    # DD Month YYYY
    dmy_m = re.search(
        r"\b(\d{1,2})\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"\.?,?\s+(20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if dmy_m:
        mo = _MONTH_MAP.get(dmy_m.group(2).lower().rstrip("."))
        if mo:
            try:
                return date(int(dmy_m.group(3)), mo, int(dmy_m.group(1)))
            except ValueError:
                pass

    # Month YYYY
    my_m = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"\.?\s+(20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if my_m:
        mo = _MONTH_MAP.get(my_m.group(1).lower().rstrip("."))
        if mo:
            return date(int(my_m.group(2)), mo, 1)

    return None


def verify_news_sources(
    items: List[Dict[str, Any]],
    company: str = "",
    person: str = "",
    reference_date: Optional[date] = None,
    stale_days: int = 730,
) -> Dict[str, Any]:
    """
    Verify news items by checking article fetch status, publication dates,
    contradictions across sources, and multi-source corroboration.
    Never labels a snippet-only result as a verified fact.
    """
    ref_date = reference_date or datetime.now(timezone.utc).date()
    if isinstance(ref_date, datetime):
        ref_date = ref_date.date()
    analyzed_items: List[Dict[str, Any]] = []
    verified_facts: List[Dict[str, Any]] = []
    unverified_items: List[Dict[str, Any]] = []
    warnings: List[str] = []

    comp_low = (company or "").strip().lower()
    person_low = (person or "").strip().lower()

    # First pass: inspect date, content fetch, and entity match
    for it in items:
        title = str(it.get("title") or "").strip()
        snippet = str(it.get("snippet") or "").strip()
        fetch_ok = it.get("fetch_status") == "SUCCESS" or bool(it.get("fetched_ok"))
        fetched_text = str(it.get("fetched_text") or (it.get("text") if fetch_ok else "") or "").strip()
        url = str(it.get("url") or "").strip()
        has_fetched_article = (
            (fetch_ok and len(fetched_text) >= 40)
            or bool(it.get("is_reference_verified"))
        )
        full_body = f"{title}. {snippet} {fetched_text}".strip()
        low_body = full_body.lower()

        mentions_entity = True
        if comp_low or person_low:
            mentions_entity = bool(
                (comp_low and comp_low in low_body)
                or (person_low and person_low in low_body)
            )

        pub_date = extract_publication_date(it)
        pub_iso = pub_date.isoformat() if pub_date else None
        issues: List[str] = []

        if pub_date is not None:
            if pub_date > (ref_date + timedelta(days=1)):
                issues.append("FUTURE_DATED")
                warnings.append(f"Rejected future-dated source ({pub_iso}): '{title or url}'")
            elif (ref_date - pub_date).days > stale_days:
                issues.append("STALE")
                warnings.append(f"Flagged stale news ({pub_iso}): '{title or url}'")

        if not has_fetched_article:
            issues.append("SNIPPET_ONLY")

        if not mentions_entity:
            issues.append("UNRELATED_ENTITY")

        domain = urlparse(url).netloc.lower().lstrip("www.") if url else ""
        analyzed_items.append({
            "title": title,
            "url": url,
            "domain": domain,
            "snippet": snippet,
            "fetched_text": fetched_text[:1500] if fetched_text else "",
            "published_date": pub_iso,
            "has_fetched_article": has_fetched_article,
            "issues": issues,
            "raw_body_lower": low_body,
        })

    # Second pass: cross-source contradiction detection
    for pos_kws, neg_kws, desc in _CONTRADICTION_PAIRS:
        pos_idxs = [
            i for i, a in enumerate(analyzed_items)
            if "UNRELATED_ENTITY" not in a["issues"] and any(k in a["raw_body_lower"] for k in pos_kws)
        ]
        neg_idxs = [
            i for i, a in enumerate(analyzed_items)
            if "UNRELATED_ENTITY" not in a["issues"] and any(k in a["raw_body_lower"] for k in neg_kws)
        ]
        if pos_idxs and neg_idxs:
            warnings.append(f"Contradictory news detected across sources: {desc}")
            for i in set(pos_idxs + neg_idxs):
                if "CONFLICTING" not in analyzed_items[i]["issues"]:
                    analyzed_items[i]["issues"].append("CONFLICTING")

    distinct_article_domains = {
        a["domain"] for a in analyzed_items
        if a["has_fetched_article"] and a["domain"] and "UNRELATED_ENTITY" not in a["issues"]
    }

    for a in analyzed_items:
        issues = a["issues"]
        blocking_news_issues = [x for x in issues if x in ("FUTURE_DATED", "CONFLICTING", "STALE", "UNRELATED_ENTITY")]
        if a["has_fetched_article"] and not blocking_news_issues:
            tier = "VERIFIED_ARTICLE"
            is_verified = True
        elif not a["has_fetched_article"] and not blocking_news_issues:
            tier = "SNIPPET_ONLY_UNVERIFIED"
            is_verified = False
        else:
            tier = blocking_news_issues[0]
            is_verified = False

        record = {
            "title": a["title"],
            "url": a["url"],
            "snippet": a["snippet"] or a["fetched_text"][:240],
            "published_date": a["published_date"] or "Unknown",
            "has_fetched_article": a["has_fetched_article"],
            "verification_tier": tier,
            "is_verified_fact": is_verified,
            "issues": issues,
            "usable_in_outreach": is_verified,
        }
        if is_verified:
            verified_facts.append(record)
        else:
            unverified_items.append(record)

    return {
        "verified_facts": verified_facts,
        "unverified_items": unverified_items,
        "independent_verified_domains": len(distinct_article_domains),
        "has_conflicting_news": any("CONFLICTING" in a["issues"] for a in analyzed_items),
        "has_future_dated_news": any("FUTURE_DATED" in a["issues"] for a in analyzed_items),
        "has_stale_news": any("STALE" in a["issues"] for a in analyzed_items),
        "warnings": list(dict.fromkeys(warnings)),
    }


def _extract_other_company_near_person(text: str, person_tokens: List[str], target_comp_norm: str) -> Optional[str]:
    """Check if text explicitly associates the person with a different company."""
    if not text or not person_tokens:
        return None
    person_pat = r"\s+".join(re.escape(t) for t in person_tokens)
    pat = re.compile(
        r"\b" + person_pat + r"\b.{0,50}?\b(?:at|of|from|joined)\s+([A-Z][A-Za-z0-9&\.\-]+(?:\s+[A-Z][A-Za-z0-9&\.\-]+){0,3})",
        re.IGNORECASE,
    )
    from sales_agent.search.product_intelligence import normalize_company_name
    for m in pat.finditer(text):
        cand = m.group(1).strip(" ,.;:()[]{}")
        cand_norm = normalize_company_name(cand)
        if cand_norm and cand_norm != target_comp_norm and cand_norm not in target_comp_norm and target_comp_norm not in cand_norm:
            if cand.lower() not in {"the company", "their company", "the firm", "enterprise"}:
                return cand
    return None


# ---------------------------------------------------------------------------
# Person-identity and role plausibility (Phase 2B.6)
#
# A candidate is only an individual decision-maker if the extracted string is a
# plausible personal name and the stated role is a plausible complete job title.
# Publication brands, page headings, generic job titles, education headlines and
# truncated role fragments must never be promoted into a verified decision-maker.
# ---------------------------------------------------------------------------

_NON_PERSON_NAME_TOKENS = frozenset(
    """
    ceo cto cfo coo cio cmo cro cpo ciso vp svp evp avp md
    chairman chairwoman chairperson chair emeritus director directors
    chief officer officers president vice head heads leader leaders leadership
    manager managers managing board committee committees team teams staff
    executive executives founder cofounder partner partners owner proprietor
    group company companies corporation corp incorporated inc llc ltd plc pvt
    industries enterprises holdings ventures solutions services consulting
    news times journal review reviews post herald tribune gazette magazine
    dictionary encyclopedia thesaurus wikipedia wiki glossary faq help support
    magazines press media publication publications edition digest today insider
    weekly monthly annual report reports newsletter blog article articles
    headline headlines editor editorial columnist correspondent
    home about contact login sign search menu download profile bio biography
    overview page pages site website read more next previous privacy terms
    world global international national regional
    mba btech bcom bsc msc phd alumnus alumni graduate university college
    school institute academy batch class iit iim spjimr isb
    """.split()
)

_EDUCATION_ROLE_TOKENS = frozenset(
    """
    mba btech bcom bsc msc phd alumnus alumni graduate university college
    school institute academy batch class iit iim spjimr isb semester
    """.split()
)

_ROLE_TRAILING_CONNECTORS = frozenset("of and for the at with in to a an or &".split())


def is_plausible_person_name(raw_name: str, company: str = "") -> bool:
    """Return True only for a string that can plausibly be an individual's name.

    Rejects fragments, page headings, publication/brand names, generic job titles,
    education headlines and anything containing non-name punctuation or digits.
    """
    name = " ".join(str(raw_name or "").split())
    if not name or len(name) > 80:
        return False
    if any(ch.isdigit() for ch in name):
        return False
    if any(ch in name for ch in "|@/&()[]{}:;!?\"'"):
        return False
    tokens = re.findall(r"[A-Za-z][A-Za-z.\-]*", name)
    if not 2 <= len(tokens) <= 4:
        return False
    for tok in tokens:
        core = tok.strip(".-")
        if len(core) < 2:
            return False
        if core.lower() in _NON_PERSON_NAME_TOKENS:
            return False
    comp_norm = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", company or "")]
    if comp_norm and [t.lower() for t in tokens] == comp_norm:
        return False
    return True


def is_plausible_role(raw_role: str) -> bool:
    """Return True only for a complete, plausible job title (never a fragment)."""
    role = " ".join(str(raw_role or "").split())
    if not role or len(role) > 120:
        return False
    low = role.lower()
    if not re.search(r"[A-Za-z]", role):
        return False
    if "|" in role or "@" in role or "http" in low or "www." in low:
        return False
    if "not verified" in low or "unknown" in low or "conflicting" in low:
        return False
    tokens = [t for t in re.findall(r"[a-z][a-z.'\-]*", low) if t]
    if not tokens:
        return False
    if tokens[-1] in _ROLE_TRAILING_CONNECTORS:
        return False
    if any(t.strip(".'") in _EDUCATION_ROLE_TOKENS for t in tokens):
        return False
    return bool(_ROLE_KEYWORDS_RE.search(role))


# Dimension flags implied by each verification status:
# (identity verified, current employment verified, current role verified).
_PERSON_STATUS_DIMENSIONS = {
    "UNKNOWN": (False, False, False),
    "UNVERIFIED": (True, False, False),
    "COMPANY_MISMATCH": (True, False, False),
    "OUTDATED_EMPLOYMENT": (True, False, False),
    "CONFLICTING_SOURCES": (True, True, False),
    "ROLE_CONFLICT": (True, True, False),
    "ROLE_NOT_VERIFIED": (True, True, False),
    "VERIFIED": (True, True, True),
}

# Statuses that must never be softened into a verified decision-maker.
PERSON_HARD_FAILURE_STATUSES = (
    "COMPANY_MISMATCH",
    "OUTDATED_EMPLOYMENT",
    "CONFLICTING_SOURCES",
    "ROLE_CONFLICT",
)


def annotate_person_verification(result: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Attach the separate identity / employment / role dimensions and the reason.

    Every verification outcome keeps its exact status, its supporting evidence URLs and
    the reason it was produced; no missing field is defaulted to a verified state.
    """
    if not isinstance(result, dict):
        return {}
    out = dict(result)
    status = str(out.get("status") or "UNKNOWN").upper()
    identity, employment, role = _PERSON_STATUS_DIMENSIONS.get(status, (False, False, False))
    identity = bool(out.get("identity_verified", identity))
    employment = bool(out.get("employment_verified", employment))
    role = bool(out.get("role_verified", role))
    warnings = [str(w).strip() for w in (out.get("warnings") or []) if str(w).strip()]
    out["status"] = status
    out["identity_verified"] = identity
    out["employment_verified"] = employment
    out["role_verified"] = role
    out["decision_maker_verified"] = bool(
        status == "VERIFIED" and identity and employment and role
    )
    out["warnings"] = warnings
    out["verification_reason"] = str(out.get("verification_reason") or "").strip() or (
        "; ".join(warnings) or f"Person verification result: {status}."
    )
    urls = [str(u) for u in [out.get("best_source_url")] if u]
    out["evidence_urls"] = list(dict.fromkeys(urls))
    return out


def is_verified_decision_maker(person_verification: Optional[Dict[str, Any]]) -> bool:
    """True only when identity, current employment and current role are all verified."""
    pv = person_verification if isinstance(person_verification, dict) else {}
    if str(pv.get("status") or "").upper() != "VERIFIED":
        return False
    for key in ("identity_verified", "employment_verified", "role_verified"):
        if pv.get(key) is not True:
            return False
    return True


def reconcile_person_verification(
    role_check_status: Optional[str],
    person_verification: Optional[Dict[str, Any]],
    role_check_source_url: str = "",
) -> Dict[str, Any]:
    """Combine the role check and the person/employment check into one outcome.

    The final status is the most conservative supported by either check: an unknown or
    failed verification can never be upgraded to ``VERIFIED`` by a missing field or a
    default. Identity, current employment and current role stay separate dimensions.
    """
    pv = person_verification if isinstance(person_verification, dict) else {}
    pv_status = str(pv.get("status") or "").upper()
    role_status = str(role_check_status or "").upper()

    identity = bool(pv.get("identity_verified", pv.get("person_verified") is True))
    employment = bool(
        pv.get("employment_verified", str(pv.get("employment_status") or "").upper() == "CURRENT")
    )
    role_ok = bool(pv.get("role_verified", pv_status == "VERIFIED" and role_status != "ROLE_NOT_VERIFIED"))
    if role_status and role_status != "VERIFIED":
        role_ok = False

    if pv_status in PERSON_HARD_FAILURE_STATUSES:
        final = pv_status
    elif role_status in PERSON_HARD_FAILURE_STATUSES:
        final = role_status
    elif pv_status in ("UNKNOWN", "UNVERIFIED", "") or not identity or not employment:
        final = "UNVERIFIED"
    elif role_status == "ROLE_NOT_VERIFIED" or not role_ok:
        final = "ROLE_NOT_VERIFIED"
    elif role_status == "VERIFIED" or pv_status == "VERIFIED":
        final = "VERIFIED"
    else:
        final = "UNVERIFIED"

    reason_parts = [str(w).strip() for w in (pv.get("warnings") or []) if str(w).strip()]
    if final == "UNVERIFIED" and pv_status not in ("UNKNOWN", "UNVERIFIED"):
        reason_parts.append(
            "Current employment at the candidate company is not supported by public sources."
        )
    if final == "ROLE_NOT_VERIFIED":
        reason_parts.append("Current role could not be verified from public sources.")
    if not reason_parts:
        reason_parts.append(f"Person verification result: {final}.")

    urls = [str(u) for u in (pv.get("evidence_urls") or []) if u]
    if pv.get("best_source_url"):
        urls.append(str(pv["best_source_url"]))
    if role_check_source_url:
        urls.append(str(role_check_source_url))
    return {
        "verification_status": final,
        "person_verification_status": pv_status or "UNKNOWN",
        "role_check_status": role_status or "UNKNOWN",
        "identity_verified": identity,
        "employment_verified": employment,
        "role_verified": bool(role_ok and employment and identity),
        "decision_maker_verified": final == "VERIFIED",
        "reason": "; ".join(reason_parts),
        "warnings": reason_parts,
        "evidence_urls": list(dict.fromkeys(urls)),
    }


def _verify_person_prospect_core(
    name: str,
    company: str,
    claimed_role: str,
    sources: List[Dict[str, Any]],
    extract_role_fn: Any,
    normalize_role_fn: Any,
    are_conflicting_fn: Any,
    score_authority_fn: Any,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Verify person-company association, current job title, outdated tenure,
    and cross-source conflicts for ANY entered prospect and ANY company.
    Marks unverified fields UNKNOWN / UNVERIFIED and never invents roles.
    """
    from sales_agent.search.product_intelligence import normalize_company_name, normalize_domain

    ref_date_norm = reference_date.date() if isinstance(reference_date, datetime) else (reference_date or datetime.now(timezone.utc).date())
    ref_year = ref_date_norm.year
    name_clean = " ".join((name or "").split())
    comp_clean = " ".join((company or "").split())
    comp_norm = normalize_company_name(comp_clean)
    name_low = name_clean.lower()
    name_tokens = [t for t in re.findall(r"[a-z0-9]{2,}", name_low)]

    person_sources: List[Dict[str, Any]] = []
    co_mentioned_sources: List[Dict[str, Any]] = []
    outdated_hits: List[str] = []
    current_hits: List[str] = []
    other_companies_found: List[str] = []

    from sales_agent.search.product_intelligence import is_job_board_or_directory_url

    for s in sources:
        s_url = str(s.get("url") or "")
        title = str(s.get("title") or "")
        snippet = str(s.get("snippet") or "")
        if is_job_board_or_directory_url(s_url, title, snippet):
            continue
        fetched = str(s.get("fetched_text") or s.get("text") or "")
        raw_html = str(s.get("raw_html") or "")
        plain_html = re.sub(r"<[^>]+>", " ", raw_html) if raw_html and not fetched else ""
        full_text = "\n".join(p for p in (title, snippet, fetched[:12000], plain_html[:12000]) if p)
        low_text = full_text.lower()

        has_person = bool(
            (name_low and name_low in low_text)
            or (len(name_tokens) >= 2 and all(re.search(rf"\b{re.escape(tok)}\b", low_text) for tok in name_tokens))
        )
        if not has_person:
            continue

        person_sources.append(s)
        dom = normalize_domain(s.get("url", ""))
        comp_slug = re.sub(r"[^a-z0-9]", "", comp_norm)
        dom_is_company = bool(len(comp_slug) >= 4 and comp_slug in dom)
        has_company = bool(
            (comp_norm and comp_norm in low_text)
            or (comp_clean.lower() in low_text)
            or dom_is_company
        )
        if has_company:
            co_mentioned_sources.append(s)

        # Inspect sentences mentioning the person for current vs outdated employment & other company association
        for sent in re.split(r"(?<=[.!?])\s+|\n+", full_text):
            sent_low = sent.lower()
            if not ((name_low in sent_low) or (len(name_tokens) >= 2 and all(t in sent_low for t in name_tokens))):
                continue
            other_comp = _extract_other_company_near_person(sent, name_tokens, comp_norm)
            if other_comp and other_comp not in other_companies_found:
                other_companies_found.append(other_comp)

            is_past = bool(_PAST_EMPLOYMENT_RE.search(sent_low))
            if is_past:
                # Check if explicit "until YYYY" year is older than ref_year
                yr_m = re.search(r"(?:until|to|[-–—])\s*(20\d{2})\b", sent_low)
                if yr_m and int(yr_m.group(1)) >= ref_year:
                    is_past = False
            if is_past:
                outdated_hits.append(sent.strip()[:200])
            elif has_company and (
                (comp_norm and comp_norm in sent_low)
                or (comp_clean.lower() in sent_low)
                # A page on the company's own domain is current-employment support even
                # when the sentence itself omits the company name.
                or dom_is_company
            ):
                current_hits.append(sent.strip()[:200])

    # 1. Zero evidence mentioning person
    if not person_sources:
        return {
            "status": "UNKNOWN",
            "person_verified": False,
            "company_match": False,
            "employment_status": "UNKNOWN",
            "verified_role": "UNKNOWN / UNVERIFIED",
            "claimed_role": claimed_role or "NOT_PROVIDED",
            "role_match": False,
            "found_company": "UNKNOWN",
            "best_source_url": "",
            "best_source_title": "",
            "warnings": [f"No public sources verified '{name_clean}' at '{comp_clean}'."],
        }

    # 2. Person found ONLY associated with a DIFFERENT company (Company Mismatch)
    if not co_mentioned_sources and other_companies_found:
        best_s = sorted(person_sources, key=lambda x: score_authority_fn(x, other_companies_found[0], name_clean), reverse=True)[0]
        return {
            "status": "COMPANY_MISMATCH",
            "person_verified": False,
            "company_match": False,
            "employment_status": "MISMATCH",
            "verified_role": extract_role_fn(f"{best_s.get('title', '')} {best_s.get('snippet', '')} {best_s.get('fetched_text', '')[:1000]}") or "UNKNOWN / UNVERIFIED",
            "claimed_role": claimed_role or "NOT_PROVIDED",
            "role_match": False,
            "found_company": other_companies_found[0],
            "best_source_url": best_s.get("url", ""),
            "best_source_title": best_s.get("title", ""),
            "warnings": [
                f"Company mismatch: public sources associate '{name_clean}' with '{other_companies_found[0]}', not '{comp_clean}'."
            ],
        }

    # Person mentioned in web results, but NEVER co-occurring with claimed company
    if not co_mentioned_sources:
        best_s = person_sources[0]
        return {
            "status": "UNVERIFIED",
            "person_verified": False,
            "company_match": False,
            "employment_status": "UNVERIFIED",
            "verified_role": "UNKNOWN / UNVERIFIED",
            "claimed_role": claimed_role or "NOT_PROVIDED",
            "role_match": False,
            "found_company": "UNKNOWN",
            "best_source_url": best_s.get("url", ""),
            "best_source_title": best_s.get("title", ""),
            "warnings": [f"Could not verify that '{name_clean}' currently works at '{comp_clean}'."],
        }

    # Sort co-mentioned sources by generic domain authority
    co_mentioned_sources.sort(key=lambda x: score_authority_fn(x, comp_clean, name_clean), reverse=True)
    best_src = co_mentioned_sources[0]

    # 3. Extract current/stated roles from co-mentioned sources (preferring sentences naming the person)
    extracted_roles: List[Tuple[str, Dict[str, Any]]] = []
    for s in co_mentioned_sources:
        body = "\n".join(
            p for p in (s.get("title", ""), s.get("snippet", ""), s.get("fetched_text", "")[:8000])
            if p
        )
        matched_line = False
        sentences = re.split(r"(?<=[.!?])\s+|\n+", body)
        for pos, sent in enumerate(sentences):
            sl = sent.lower()
            if (name_low in sl) or (len(name_tokens) >= 2 and all(t in sl for t in name_tokens)):
                r = extract_role_fn(sent)
                if r and is_plausible_role(r):
                    extracted_roles.append((r, s))
                    matched_line = True
                    continue
                # Leadership cards put the person's title on the line right after the name.
                if pos + 1 < len(sentences):
                    r_next = extract_role_fn(sentences[pos + 1])
                    if r_next and is_plausible_role(r_next):
                        extracted_roles.append((r_next, s))
                        matched_line = True
        if not matched_line:
            r_snip = extract_role_fn(f"{s.get('title', '')} {s.get('snippet', '')}")
            if r_snip and is_plausible_role(r_snip):
                extracted_roles.append((r_snip, s))

    # 4. Outdated employment check (past role evidence without corroborating current tenure)
    only_former_roles = bool(extracted_roles) and all(
        normalize_role_fn(r) == "advisor" and "former" in r.lower()
        for r, _ in extracted_roles
    )
    if (outdated_hits and not current_hits) or only_former_roles:
        return {
            "status": "OUTDATED_EMPLOYMENT",
            "person_verified": False,
            "company_match": False,
            "employment_status": "OUTDATED",
            "verified_role": extracted_roles[0][0] if extracted_roles else "UNKNOWN / UNVERIFIED",
            "claimed_role": claimed_role or "NOT_PROVIDED",
            "role_match": False,
            "found_company": comp_clean,
            "best_source_url": best_src.get("url", ""),
            "best_source_title": best_src.get("title", ""),
            "warnings": [
                f"Outdated employment detected for '{name_clean}' at '{comp_clean}': {outdated_hits[0] if outdated_hits else 'Former role reference only.'}"
            ],
        }

    # 5. Conflicting official roles across sources
    if len(extracted_roles) >= 2:
        first_r = extracted_roles[0][0]
        for other_r, _ in extracted_roles[1:]:
            if are_conflicting_fn(first_r, other_r):
                return {
                    "status": "CONFLICTING_SOURCES",
                    "person_verified": True,
                    "company_match": True,
                    "employment_status": "CURRENT",
                    "verified_role": "Conflicting sources – manual verification required",
                    "claimed_role": claimed_role or "NOT_PROVIDED",
                    "role_match": False,
                    "found_company": comp_clean,
                    "best_source_url": best_src.get("url", ""),
                    "best_source_title": best_src.get("title", ""),
                    "warnings": [
                        f"Conflicting executive roles for '{name_clean}' at '{comp_clean}' ({first_r} vs {other_r})."
                    ],
                }

    # 6. Compare verified source role against claimed_role
    if extracted_roles:
        verified_role, role_src = extracted_roles[0]
        claimed_clean = (claimed_role or "").strip()
        is_generic_claim = claimed_clean.lower() in {"", "executive", "leader", "not_provided", "unknown"}
        if is_generic_claim:
            return {
                "status": "VERIFIED",
                "person_verified": True,
                "company_match": True,
                "employment_status": "CURRENT",
                "verified_role": verified_role,
                "claimed_role": claimed_clean or "NOT_PROVIDED",
                "role_match": True,
                "found_company": comp_clean,
                "best_source_url": role_src.get("url", ""),
                "best_source_title": role_src.get("title", ""),
                "warnings": [],
            }
        # Exact family comparison (including CEO vs CEO Designate, CTO vs CFO, VP vs CEO)
        if are_conflicting_fn(claimed_clean, verified_role) or (
            claimed_clean.lower() == "ceo" and "designate" in verified_role.lower()
        ):
            return {
                "status": "ROLE_CONFLICT",
                "person_verified": True,
                "company_match": True,
                "employment_status": "CURRENT",
                "verified_role": verified_role,
                "claimed_role": claimed_clean,
                "role_match": False,
                "found_company": comp_clean,
                "best_source_url": role_src.get("url", ""),
                "best_source_title": role_src.get("title", ""),
                "warnings": [
                    f"Job title mismatch: claimed '{claimed_clean}' for '{name_clean}', but public sources state '{verified_role}'."
                ],
            }
        return {
            "status": "VERIFIED",
            "person_verified": True,
            "company_match": True,
            "employment_status": "CURRENT",
            "verified_role": verified_role,
            "claimed_role": claimed_clean,
            "role_match": True,
            "found_company": comp_clean,
            "best_source_url": role_src.get("url", ""),
            "best_source_title": role_src.get("title", ""),
            "warnings": [],
        }

    # Person & company co-mentioned, but role could not be verified
    return {
        "status": "ROLE_NOT_VERIFIED",
        "person_verified": True,
        "company_match": True,
        "employment_status": "CURRENT",
        "verified_role": "UNKNOWN / UNVERIFIED",
        "claimed_role": claimed_role or "NOT_PROVIDED",
        "role_match": False,
        "found_company": comp_clean,
        "best_source_url": best_src.get("url", ""),
        "best_source_title": best_src.get("title", ""),
        "warnings": [f"Associated '{name_clean}' with '{comp_clean}', but job title could not be verified from sources."],
    }


def verify_person_prospect(
    name: str,
    company: str,
    claimed_role: str,
    sources: List[Dict[str, Any]],
    extract_role_fn: Any,
    normalize_role_fn: Any,
    are_conflicting_fn: Any,
    score_authority_fn: Any,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Verify a person's identity, current employment and current role (Phase 2B.6).

    The underlying check returns one exact status; this wrapper keeps that status and adds
    the three separate dimensions, the reason, and the supporting evidence URLs so no caller
    has to infer verification from a missing field.
    """
    return annotate_person_verification(
        _verify_person_prospect_core(
            name=name,
            company=company,
            claimed_role=claimed_role,
            sources=sources,
            extract_role_fn=extract_role_fn,
            normalize_role_fn=normalize_role_fn,
            are_conflicting_fn=are_conflicting_fn,
            score_authority_fn=score_authority_fn,
            reference_date=reference_date,
        )
    )


def clean_complete_sentence(text: str, max_len: int = 180) -> str:
    """
    Convert a verified fact/title into a complete, grammatically intact phrase or sentence
    without mid-word slicing or dangling ellipses ('...').
    """
    if not text:
        return ""
    clean = " ".join(str(text).split()).strip()
    if re.search(r"(?:\.\.\.|…)\s*$", clean):
        prefix = re.sub(r"(?:\.\.\.|…)\s*$", "", clean).strip()
        last_complete = max(prefix.rfind(". "), prefix.rfind("! "), prefix.rfind("? "))
        if last_complete >= 20:
            return prefix[: last_complete + 1].strip()
        return ""
    clean = re.sub(r"\s+\|\s+[^|]+$", "", clean).strip()
    if len(clean) <= max_len:
        return clean.rstrip(".")
    # Cut cleanly at sentence boundary if one exists inside budget
    sent_end = max(clean.rfind(". ", 0, max_len), clean.rfind("! ", 0, max_len), clean.rfind("? ", 0, max_len))
    if sent_end >= 40:
        return clean[:sent_end].strip()
    # Otherwise cut at whole word boundary without appending '...'
    return clean[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")


def format_capability_clause(what_it_does: str) -> str:
    """Turn user's product description into a clean, grammatically correct infinitive/noun clause."""
    raw = " ".join((what_it_does or "").split()).strip().rstrip(".")
    if not raw:
        return "support core operational workflows"
    # e.g. "Automates X" -> "automate X", "AI assistant that ..." -> "provide an AI assistant that ..."
    verb_s_map = {
        "automates ": "automate ",
        "helps ": "help ",
        "streamlines ": "streamline ",
        "monitors ": "monitor ",
        "manages ": "manage ",
        "tracks ": "track ",
        "connects ": "connect ",
        "powers ": "power ",
        "secures ": "secure ",
        "simplifies ": "simplify ",
        "accelerates ": "accelerate ",
        "enables ": "enable ",
        "optimizes ": "optimize ",
        "improves ": "improve ",
        "protects ": "protect ",
        "builds ": "build ",
        "provides ": "provide ",
        "delivers ": "deliver ",
        "reduces ": "reduce ",
    }
    low = raw.lower()
    for s_verb, base_verb in verb_s_map.items():
        if low.startswith(s_verb):
            return base_verb + raw[len(s_verb):]
    if low.startswith("ai ") or low.startswith("an ") or low.startswith("a ") or low.startswith("the "):
        return "provide " + raw[0].lower() + raw[1:]
    if low.startswith("to "):
        return raw[3:]
    return raw[0].lower() + raw[1:] if raw[0].isupper() else raw


def validate_outreach_draft(
    subject: str,
    content: str,
    lead: Dict[str, Any],
    dossier: Optional[Dict[str, Any]] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Check draft quality, unsupported claims, placeholders, and person-company match."""
    errors: List[str] = []
    warnings: List[str] = []

    body = (content or "").strip()
    subj = (subject or "").strip()
    lead_comp = (lead.get("company") or "").strip()
    lead_name = (lead.get("name") or "").strip()
    dossier = dossier if isinstance(dossier, dict) else {}

    if not body or len(body) < 35:
        errors.append("Draft email content is empty or too short.")

    # Check unresolved placeholders or leaked sentinel values
    bad_markers = [
        r"\bNOT FOUND\b",
        r"\bUNKNOWN\s*/\s*UNVERIFIED\b",
        r"\[(?:Company|Name|Role|Product|Sender|Insert[^\]]*)\]",
        r"\{\s*(?:company|name|role|product|sender)\s*\}",
    ]
    for pat in bad_markers:
        if re.search(pat, f"{subj}\n{body}"):
            errors.append("Draft contains unresolved template placeholders or 'NOT FOUND' markers.")
            break

    # Check mid-word truncation / broken ellipsis artifacts
    if "..." in body or "…" in body:
        errors.append("Draft contains truncated snippet ellipsis ('...') instead of complete prose.")

    if re.search(r"\bto\s+(?:automates|helps|streamlines|monitors|manages|tracks|powers|secures|builds|provides)\b", body, re.IGNORECASE):
        errors.append("Draft contains broken verb conjugation after 'to'.")

    # Fabricated statistics guard
    allowed_nums_ctx = json.dumps(dossier.get("facts", []), ensure_ascii=False) + " " + json.dumps(settings or {}, ensure_ascii=False)
    for stat_m in re.finditer(r"\b(\d+(?:\.\d+)?x|\d{2,3}%\s+(?:higher|increase|more|faster|lift|boost|roi)|save\s+\d+\s+hours)\b", body, re.IGNORECASE):
        token = stat_m.group(1)
        if token.lower() not in allowed_nums_ctx.lower():
            errors.append(f"Unsupported statistic or claim detected in draft: '{token}'.")

    # Wrong company check against person verification
    pv = dossier.get("person_verification") or {}
    if pv.get("status") == "COMPANY_MISMATCH" and pv.get("found_company"):
        errors.append(
            f"Person-company mismatch: '{lead_name}' is publicly associated with '{pv['found_company']}', not '{lead_comp}'."
        )
    elif pv.get("status") == "OUTDATED_EMPLOYMENT":
        errors.append(
            f"Outdated employment: '{lead_name}' is no longer verified in a current role at '{lead_comp}'."
        )
    elif pv.get("status") == "ROLE_CONFLICT":
        errors.append(
            f"Job title mismatch: claimed '{lead.get('role', '')}' conflicts with verified title '{pv.get('verified_role', '')}'."
        )

    # Reject generic unsupported growth/expansion personalization when no verified evidence supports it
    verified_facts = dossier.get("verified_facts") or []
    verified_corpus = " ".join(
        str(vf.get("fact", "")) + " " + str(vf.get("source_title", ""))
        for vf in verified_facts if isinstance(vf, dict)
    ).lower()
    if not verified_corpus:
        if re.search(
            r"\b(?:noticed|congrats(?:\s+on)?|impressive|saw)\s+your\s+(?:recent\s+)?(?:growth|expansion|funding|milestone|rapid\s+scaling)\b",
            body,
            re.IGNORECASE,
        ):
            errors.append("Draft uses unsupported generic growth/expansion personalization without verified evidence.")

    # Check if blocked (future/conflicting) news was used verbatim in body
    nv = dossier.get("news_verification") or {}
    for bad_news in (nv.get("unverified_items") or []):
        if any(flag in (bad_news.get("issues") or []) for flag in ("FUTURE_DATED", "CONFLICTING", "STALE")):
            bad_title = (bad_news.get("title") or "").strip()
            if len(bad_title) >= 16 and bad_title.lower() in body.lower():
                errors.append(f"Draft references unverified/future/conflicting news: '{bad_title[:60]}'.")

    if lead_comp and lead_comp.lower() not in body.lower():
        warnings.append(f"Draft does not explicitly reference target company '{lead_comp}'.")

    return {
        "is_valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def validate_touch_for_approval(
    lead: Dict[str, Any],
    touch: Dict[str, Any],
    dossier: Optional[Dict[str, Any]] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Pre-approval safety validator gate. Must pass before human-in-the-loop approval completes:
      1. Recipient email validation (for email channel)
      2. Person-company & title consistency
      3. Unsupported factual claims check
      4. Draft quality check
    """
    dossier_obj = dossier if isinstance(dossier, dict) else (lead.get("research_dossier") if isinstance(lead.get("research_dossier"), dict) else {})
    channel = (touch.get("channel") or "email").lower()

    email_check = validate_email_address(lead.get("email"))
    draft_check = validate_outreach_draft(
        subject=touch.get("subject", ""),
        content=touch.get("content", ""),
        lead=lead,
        dossier=dossier_obj,
        settings=settings,
    )

    critical_failures: List[str] = []
    warnings: List[str] = list(draft_check.get("warnings", []))

    if channel == "email":
        if email_check["status"] == "INVALID":
            critical_failures.append(f"Invalid recipient email '{email_check['email']}': {email_check['reason']}")
        elif email_check["status"] == "NOT_PROVIDED":
            critical_failures.append("Recipient email address is NOT PROVIDED; add a valid email before approving email dispatch.")

    if not (lead.get("name") or "").strip() or not (lead.get("company") or "").strip():
        critical_failures.append("Lead is missing required full name or company name.")

    if channel == "email" and not (touch.get("subject") or "").strip():
        critical_failures.append("Email touch is missing a subject line.")

    critical_failures.extend(draft_check.get("errors", []))

    return {
        "approved_to_send": len(critical_failures) == 0,
        "status": "PASS" if len(critical_failures) == 0 else "BLOCKED",
        "critical_failures": critical_failures,
        "warnings": warnings,
        "checks": {
            "email_validation": email_check,
            "person_company_consistency": dossier_obj.get("person_verification", {"status": "UNVERIFIED"}),
            "draft_quality_and_claims": draft_check,
        },
    }
