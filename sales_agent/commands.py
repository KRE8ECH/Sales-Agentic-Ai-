import re
from typing import Dict, Any, Optional, Tuple
from sales_agent.verification import parse_prospect_identity

_LIMIT_ERROR = (
    "Invalid discovery limit {value}: expected a positive whole number "
    "(for example 25), or leave it blank for no candidate limit."
)


def validate_discovery_limit(raw_value: Any) -> Tuple[Optional[int], Optional[str]]:
    """
    Validate a user-supplied discovery candidate limit.

    Returns ``(limit, error)``:
      * ``(None, None)``  - blank/omitted input: no candidate-count limit.
      * ``(n, None)``     - a valid positive integer, accepted unchanged.
      * ``(None, msg)``   - malformed input (``2.5``, ``abc``, ``0``, negative, boolean).

    Malformed input must never be silently converted into an unlimited run, so every
    caller is expected to surface ``msg`` instead of running discovery.
    """
    if raw_value is None:
        return None, None
    # bool is a subclass of int; True/False are not meaningful limits.
    if isinstance(raw_value, bool):
        return None, _LIMIT_ERROR.format(value=repr(raw_value))
    if isinstance(raw_value, int):
        if raw_value >= 1:
            return raw_value, None
        return None, _LIMIT_ERROR.format(value=raw_value)
    if isinstance(raw_value, float):
        if raw_value.is_integer() and raw_value >= 1:
            return int(raw_value), None
        return None, _LIMIT_ERROR.format(value=raw_value)
    text = str(raw_value).strip()
    if text == "":
        return None, None
    if re.fullmatch(r"\d+", text):
        value = int(text)
        if value >= 1:
            return value, None
    return None, _LIMIT_ERROR.format(value=repr(text))


_GREETING_OR_QUESTION_STARTS = (
    "hello", "hi", "hey", "thanks", "thank you", "what ", "why ", "how ",
    "when ", "where ", "who ", "can you", "could you", "would you", "explain ", "help",
)


def parse_user_command(raw_input: str) -> Dict[str, Any]:
    """
    Parses user inputs from web chat or CLI into structured commands:
    1. Named lead outreach:
       - 'Research [Name] at [Company], [Role]'
       - '[Name], [Company], [Role]' / '[Name] | [Company] | [Role] | [Email] | [Industry]'
       - 'Name: ..., Company: ..., Role: ..., Email: ..., Industry: ...'
    2. Company discovery:
       - 'Research [Company]' (e.g. 'Research NVIDIA', 'Research Google')
       - 'Discover [Company]'
       - 'Explore [Company]'
       - 'Find leads in [Company]'
       - 'Company: [Company]'
    3. Conversational query:
       - General assistant queries
    """
    if not raw_input:
        return {"type": "empty"}

    text = raw_input.strip().rstrip(".!?;:")
    cleaned = re.sub(r'[\'"`\*]', '', text).strip()
    is_question = raw_input.strip().endswith("?")

    # Pattern 0: Autonomous product-driven lead discovery commands
    # e.g. "discover", "discover --limit 5", "discover --review", "discover --review run_xxx", "discover --review --run run_xxx"
    low_clean = cleaned.lower()
    if (
        low_clean in ("discover", "discover --review", "review discovery", "auto discover", "autonomous discover", "find prospects", "find leads")
        or low_clean.startswith("discover --")
    ):
        is_review = "--review" in low_clean or low_clean == "review discovery"
        lim_m = re.search(r"--limit(?:=|\s+)(\S+)", low_clean)
        # A malformed or value-less --limit is reported as an error; it must never become
        # a silent "unlimited" run.
        if "--limit" in low_clean and lim_m is None:
            limit_val, limit_err = None, _LIMIT_ERROR.format(value="(missing)")
        else:
            limit_val, limit_err = validate_discovery_limit(lim_m.group(1) if lim_m else None)
        run_m = re.search(r"--run(?:_id|-id)?(?:=|\s+)(?!-)([A-Za-z0-9_\-]+)", cleaned, re.IGNORECASE)
        if not run_m and is_review:
            run_m = re.search(r"--review(?:=|\s+)(?!-)([A-Za-z0-9_\-]+)", cleaned, re.IGNORECASE)
        # No default cap: an omitted --limit means "process every discovered company".
        return {
            "type": "autonomous_discovery",
            "review": is_review,
            "limit": limit_val,
            "error": limit_err,
            "run_id": run_m.group(1) if run_m else None,
            "original": raw_input,
        }

    # Pattern 1: Structured Named Lead Outreach (labeled, 'at', or comma/pipe delimited)
    has_lead_command = bool(re.match(r"^(?:please\s+|can\s+you\s+)?(?:research|prospect|add\s+lead|lookup|find)\b", cleaned, re.IGNORECASE))
    has_kv_labels = bool(re.search(r"\b(?:name|company|role|title|email)\s*:", cleaned, re.IGNORECASE))
    has_at_clause = " at " in cleaned.lower()
    has_delim = any(d in cleaned for d in (",", "|", ";"))
    starts_with_question_word = any(cleaned.lower().startswith(g) for g in _GREETING_OR_QUESTION_STARTS)

    if not (is_question and not has_lead_command and not has_kv_labels):
        if has_kv_labels or has_at_clause or (has_delim and not starts_with_question_word):
            ident = parse_prospect_identity(raw_input)
            if ident.get("parsed_ok"):
                name = ident["name"]
                company = ident["company"]
                name_words = name.split()
                if 1 <= len(name_words) <= 5 and len(name) >= 2 and len(company) >= 2:
                    if has_kv_labels or has_at_clause or has_lead_command or ident.get("role") or ident.get("email"):
                        return {
                            "type": "named_lead",
                            "name": name,
                            "company": company,
                            "role": ident.get("role") or "Executive",
                            "explicit_role": ident.get("role", ""),
                            "email": ident.get("email", ""),
                            "email_status": ident.get("email_status", "NOT_PROVIDED"),
                            "industry": ident.get("industry", ""),
                            "original": raw_input,
                        }

    # Pattern 2: Explicit Demo Company: "Demo NVIDIA", "Demo Google", "Demo company Infosys"
    demo_match = re.search(
        r"^(?:demo|offline)\s+(?:company\s+)?([A-Za-z0-9\s\.\&\-]+)$",
        cleaned,
        re.IGNORECASE
    )
    if demo_match:
        comp = demo_match.group(1).strip()
        if comp.lower() not in ["lead", "leads", "founder", "hr", "cto"]:
            return {
                "type": "company_discovery",
                "company": comp,
                "mode": "demo",
                "original": raw_input
            }

    # Pattern 3: Company-Only Discovery: "Research NVIDIA", "Discover Google", "Explore Infosys"
    comp_match = re.search(
        r"^(?:please\s+|can\s+you\s+)?(?:research|discover|explore|find\s+leads\s+in|lookup|search|company[:\s]+)\s+([A-Za-z0-9\s\.\&\-\(\)]+)$",
        cleaned,
        re.IGNORECASE
    )
    if comp_match:
        raw_comp = comp_match.group(1).strip()
        is_demo = "(demo)" in raw_comp.lower() or " demo" in raw_comp.lower()
        company = re.sub(r"\(demo\)|demo", "", raw_comp, flags=re.IGNORECASE).strip()
        if company.lower() not in ["help", "hello", "hi", "hey", "demo", "status", "settings", "leads", "touches", "logs"]:
            return {
                "type": "company_discovery",
                "company": company,
                "mode": "demo" if is_demo else "live",
                "original": raw_input
            }

    return {
        "type": "conversational",
        "query": text,
        "original": raw_input
    }
