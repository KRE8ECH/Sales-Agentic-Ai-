"""
Structured corporate company discovery.

Phase 2A: company identities must come from structured corporate sources, not from
news articles. This provider uses, over plain `requests`:

  * Wikidata SPARQL (companies registered in the configured geography, with official
    website P856, employee count P1128 and industry P452 where those statements exist).
  * Wikipedia Search API (article discovery for each configured industry).
  * Wikipedia Category API (category membership such as "Retail companies of India").
  * Wikipedia external links (official-site resolution when Wikidata has no P856).

Hard rules enforced here:
  * Never invent an official domain. A domain is only used when Wikidata supplies P856 or
    a Wikipedia external link's host genuinely matches the company name.
  * Never invent employee counts. Only Wikidata P1128 numeric statements are reported.
  * Wikipedia list/category/directory/media pages are never company candidates.
  * Every provider failure is isolated; partial results are returned with diagnostics.
  * Pagination continues until the provider signals completion or the provider's own
    documented page limits are reached. There is no arbitrary candidate cap; an optional
    caller-supplied `limit` is honoured when explicitly requested.

Everything here is read-only public data. Requests are timeout-bounded, throttled,
retried on 429/5xx, and every request is counted so callers can report real limits.
"""

import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote, urlparse

import requests

from sales_agent.search.product_intelligence import (
    _domain_matches_company,
    canonical_country_names,
    clean_company_display_name,
    is_aggregator_domain,
    is_market_report_or_directory_page,
    is_valid_company_candidate,
    normalize_company_name,
    normalize_domain,
)

logger = logging.getLogger(__name__)

_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
_WIKIDATA_API = "https://www.wikidata.org/w/api.php"
_WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"

_USER_AGENT = "AgenticSalesResearch/2A (https://localhost; structured-company-discovery)"

# Documented technical limits of the upstream APIs we paginate against.
_SPARQL_PAGE_SIZE = 200
_SPARQL_MAX_PAGES = 5                 # OFFSET paging, 200 rows/page
_WIKI_SEARCH_PAGE_SIZE = 50           # srlimit maximum for anonymous clients
_WIKI_SEARCH_MAX_PAGES = 3            # sroffset paging
_WIKI_CATEGORY_PAGE_SIZE = 100        # cmlimit maximum
_WIKI_CATEGORY_MAX_PAGES = 3          # cmcontinue paging
_WIKI_EXTRACT_LIMIT = 20              # MediaWiki exlimit maximum (extracts per request)
# A prop=extracts request returns at most _WIKI_EXTRACT_LIMIT extracts, so requesting more
# titles than that in one batch silently drops the remainder. Batches must not exceed it.
_WIKI_BATCH_TITLES = _WIKI_EXTRACT_LIMIT
_WIKI_BATCH_ENTITIES = 45             # ids per wbgetentities call
_WIKI_MAX_TITLE_SAMPLES = 25          # diagnostics sample size for missing/unmatched titles
_REQUEST_INTERVAL_SECONDS = 0.25
_MAX_RETRIES = 2

_COUNTRY_QIDS: Dict[str, str] = {
    "india": "Q668",
    "united states": "Q30",
    "united states of america": "Q30",
    "usa": "Q30",
    "us": "Q30",
    "united kingdom": "Q145",
    "uk": "Q145",
    "germany": "Q183",
    "united arab emirates": "Q878",
    "uae": "Q878",
    "singapore": "Q334",
    "canada": "Q16",
    "australia": "Q408",
    "france": "Q142",
    "netherlands": "Q55",
    "japan": "Q17",
    "brazil": "Q155",
    "south africa": "Q258",
    "indonesia": "Q252",
    "saudi arabia": "Q851",
}

# Media / publisher hosts that must never be resolved as a company website.
_EXTERNAL_LINK_BLOCKLIST = (
    "economictimes", "forbes", "reuters", "bloomberg", "cnbc", "livemint", "businesstoday",
    "business-standard", "businessstandard", "timesofindia", "indiatimes", "dnaindia",
    "bseindia", "nseindia", "theguardian", "nytimes", "wsj", "ft.com", "rediff", "youtube",
    "businessinsider", "techcrunch", "wired", "zdnet", "bbc", "cnn", "apnews", "washingtonpost",
    "sec.gov", "linkedin", "twitter", "facebook", "instagram", "x.com", "wikipedia",
    "thehindu", "indianexpress", "hindustantimes", "news18", "zeenews", "firstpost",
    "moneycontrol", "financialexpress", "yourstory", "inc42", "entrackr", "government",
    "archive.org", "web.archive.org", "worldcat", "britannica", "crunchbase", "zaubacorp",
)

_LIST_TITLE_RE = re.compile(
    r"^(?:list of|lists of|category:|outline of|index of|timeline of|history of|"
    r"economy of|retail in|logistics in|e-?commerce in|wholesale in)",
    re.IGNORECASE,
)
_LIST_TITLE_CONTAINS_RE = re.compile(
    r"\b(?:list|listicle|directory|companies in|companies of|top \d+)\b",
    re.IGNORECASE,
)

_INDUSTRY_STOPWORDS = {
    "and", "or", "the", "of", "in", "for", "&", "sector", "industry", "industries",
    "companies", "company", "business", "businesses", "services",
}


_PROVIDER_FAILED_STATES = frozenset({"FAILED"})
_PROVIDER_PARTIAL_STATES = frozenset({"PARTIAL_FAILURE", "SKIPPED_DEADLINE"})


def aggregate_structured_status(
    candidates: List[Dict[str, Any]],
    providers: Dict[str, Dict[str, Any]],
) -> str:
    """Combine provider states into one honest aggregate status.

    * candidates + any failed/partial provider -> PARTIAL_FAILURE
    * candidates + all providers healthy       -> SUCCESS
    * no candidates + a failed provider        -> FAILED
    * no candidates + a partial provider       -> PARTIAL_FAILURE
    * no candidates + no provider failure      -> NO_RESULTS

    A partially successful run is never reported as a total failure, and an incomplete
    provider run is never reported as SUCCESS.
    """
    provider_values = [st or {} for st in (providers or {}).values()]
    states = {str(st.get("status") or "").upper() for st in provider_values}
    failed = bool(states & _PROVIDER_FAILED_STATES)
    partial = bool(states & _PROVIDER_PARTIAL_STATES) or any(
        int(st.get("detail_request_failures") or 0) > 0 for st in provider_values
    )
    if candidates:
        return "PARTIAL_FAILURE" if (failed or partial) else "SUCCESS"
    if failed:
        return "FAILED"
    if partial:
        return "PARTIAL_FAILURE"
    return "NO_RESULTS"


def structured_provider_warnings(providers: Dict[str, Dict[str, Any]]) -> List[str]:
    """Human-readable warnings for provider-level failures/partials (never silent)."""
    messages: List[str] = []
    for name, raw in sorted((providers or {}).items()):
        state = raw or {}
        status = str(state.get("status") or "").upper()
        failed_details = int(state.get("failed_detail_titles_count") or 0)
        if status == "PARTIAL_FAILURE":
            detail = f" ({failed_details} title(s) failed)" if failed_details else ""
            messages.append(
                f"Structured provider '{name}' returned partial data{detail}; results may be incomplete."
            )
        elif status == "FAILED":
            messages.append(
                f"Structured provider '{name}' failed; its companies are missing from this run."
            )
        elif status == "SKIPPED_DEADLINE":
            messages.append(f"Structured provider '{name}' was skipped: run deadline reached.")
        if failed_details and status != "PARTIAL_FAILURE":
            messages.append(
                f"Structured provider '{name}' failed to fetch article details for {failed_details} title(s)."
            )
    return list(dict.fromkeys(messages))


def resolve_country_qids(geographies: List[str]) -> List[str]:
    """Map configured geography strings to Wikidata country QIDs (never guesses)."""
    qids: List[str] = []
    for geo in geographies or []:
        low = (geo or "").strip().lower()
        if not low:
            continue
        if low in _COUNTRY_QIDS:
            qids.append(_COUNTRY_QIDS[low])
            continue
        # Alias-aware resolution (Bharat, U.S., UAE, Great Britain, ...) shares one small map.
        for canonical in canonical_country_names(low):
            qid = _COUNTRY_QIDS.get(canonical)
            if qid and qid not in qids:
                qids.append(qid)
        for name, qid in _COUNTRY_QIDS.items():
            if re.search(rf"\b{re.escape(name)}\b", low) and qid not in qids:
                qids.append(qid)
    return list(dict.fromkeys(qids))


def resolve_country_names(geographies: List[str]) -> List[str]:
    """Return display names for the resolved countries, in configured order."""
    names: List[str] = []
    for geo in geographies or []:
        low = (geo or "").strip().lower()
        for canonical in canonical_country_names(low):
            if canonical not in names:
                names.append(canonical)
        for name, _qid in _COUNTRY_QIDS.items():
            if (low == name or re.search(rf"\b{re.escape(name)}\b", low)) and name not in names:
                names.append(name)
    return names


def _industry_terms(industries: List[str]) -> List[str]:
    """Flatten configured industries into meaningful search tokens (keeps every industry)."""
    terms: List[str] = []
    for ind in industries or []:
        clean = " ".join((ind or "").split()).strip()
        if not clean:
            continue
        low = clean.lower()
        if low not in terms:
            terms.append(low)
        for part in re.split(r"[\s/,&-]+", low):
            part = part.strip()
            if len(part) >= 3 and part not in _INDUSTRY_STOPWORDS and part not in terms:
                terms.append(part)
    return terms


def _industry_matches(candidate_labels: List[str], corpus: str, terms: List[str]) -> Optional[str]:
    """Return the configured industry a company's evidence supports, or None."""
    label_corpus = " ".join(candidate_labels).lower()
    corpus_low = (corpus or "").lower()
    for term in terms:
        if not term:
            continue
        # Full-phrase/token matching with boundaries only: never substring matching, so
        # "india" cannot match "IndiaMART" and "stock" cannot match "Stockholm".
        pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
        if re.search(pattern, label_corpus) or re.search(pattern, corpus_low):
            return term
    return None


def _is_list_or_directory_title(title: str) -> bool:
    clean = " ".join((title or "").split()).strip()
    if not clean:
        return True
    if _LIST_TITLE_RE.match(clean):
        return True
    return bool(_LIST_TITLE_CONTAINS_RE.search(clean))


def _excluded_keys(excluded: List[str]) -> Set[str]:
    """Normalized exclusion keys so configured exclusions match case-insensitively."""
    keys: Set[str] = set()
    for rule in excluded or []:
        raw = str(rule or "").strip()
        if not raw:
            continue
        keys.add(raw.lower())
        norm = normalize_company_name(raw)
        if norm:
            keys.add(norm)
    return keys


def _extract_wikidata_id(uri: str) -> str:
    raw = (uri or "").rstrip("/")
    if "/" not in raw:
        return ""
    tail = raw.rsplit("/", 1)[-1]
    return tail if re.fullmatch(r"Q\d+", tail) else ""


class StructuredCompanyDiscoveryProvider:
    """Requests-based, product-driven corporate discovery over Wikidata + Wikipedia."""

    def __init__(
        self,
        session: Optional[Any] = None,
        connect_timeout: float = 4.0,
        read_timeout: float = 12.0,
        request_interval_seconds: float = _REQUEST_INTERVAL_SECONDS,
    ) -> None:
        self.session = session
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.request_interval_seconds = request_interval_seconds
        self._last_request_ts = 0.0
        self._requests_made = 0

    # ------------------------------------------------------------------ transport
    def _http(self) -> Any:
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({"User-Agent": _USER_AGENT, "Accept": "application/json"})
        return self.session

    def _throttle(self) -> None:
        if self.request_interval_seconds <= 0:
            return
        wait = self.request_interval_seconds - (time.monotonic() - self._last_request_ts)
        if wait > 0:
            time.sleep(min(wait, 2.0))
        self._last_request_ts = time.monotonic()

    def _bounded_http_get(
        self,
        url: str,
        params: Dict[str, Any],
        headers: Dict[str, str],
        timeout: Tuple[float, float],
        hard_deadline: float,
    ) -> Tuple[Optional[Any], Optional[BaseException]]:
        """Run one HTTP GET in a daemon thread with a best-effort wall-clock deadline."""
        result: Dict[str, Any] = {"response": None, "error": None}

        def worker() -> None:
            try:
                result["response"] = self._http().get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=timeout,
                )
            except BaseException as exc:  # pragma: no cover - exercised via tests
                result["error"] = exc

        thread = threading.Thread(target=worker, name="structured-http-get", daemon=True)
        thread.start()
        thread.join(hard_deadline)
        if thread.is_alive():
            # Best effort: close the (possibly poisoned) session to unblock the abandoned
            # thread. The caller is not blocked; the daemon thread exits when the socket
            # layer finally times out or the process ends.
            try:
                self._http().close()
            except Exception:
                pass
            self.session = None
            return None, TimeoutError(
                f"request exceeded {hard_deadline:.1f}s wall-clock deadline"
            )
        if result["error"] is not None:
            return None, result["error"]
        return result["response"], None

    def _get_json(
        self,
        url: str,
        params: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
        stats: Optional[Dict[str, Any]] = None,
        read_timeout: Optional[float] = None,
        attempts: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """GET JSON with timeout, throttle, and bounded retries. Returns None on failure."""
        last_error: Optional[str] = None
        effective_read_timeout = read_timeout if read_timeout is not None else self.read_timeout
        active_deadline = getattr(self, "_active_deadline", None)
        socket_timeout = (self.connect_timeout, effective_read_timeout)
        # Best-effort wall-clock guard around the socket timeout. requests' timeout is
        # enforced by the socket layer, but a stalled TLS/proxy read can occasionally
        # outlive it; the GET runs in a daemon thread and is abandoned at this deadline.
        hard_deadline = max(
            self.connect_timeout,
            float(effective_read_timeout or self.connect_timeout),
        ) + 1.0
        for attempt in range((_MAX_RETRIES if attempts is None else attempts) + 1):
            if active_deadline is not None:
                remaining = active_deadline - time.monotonic()
                if remaining <= 0.05:
                    last_error = "run deadline reached"
                    break
                effective_read_timeout = min(effective_read_timeout, max(0.2, remaining - 0.05))
                socket_timeout = (min(self.connect_timeout, max(0.2, remaining - 0.05)), effective_read_timeout)
                hard_deadline = min(hard_deadline, max(0.1, remaining))
            self._throttle()
            if active_deadline is not None and time.monotonic() >= active_deadline:
                last_error = "run deadline reached"
                break
            self._requests_made += 1
            if stats is not None:
                stats["requests"] = int(stats.get("requests", 0)) + 1
            resp = None
            try:
                resp, request_error = self._bounded_http_get(
                    url,
                    params,
                    headers or {},
                    socket_timeout,
                    hard_deadline,
                )
                if request_error is not None:
                    # A wall-clock timeout is not retried: repeating a stalled request would
                    # only extend the run. Socket-level timeouts still follow normal retry policy.
                    if isinstance(request_error, TimeoutError):
                        last_error = f"{type(request_error).__name__}: {request_error}"
                        break
                    raise request_error
                if resp is None:
                    raise RuntimeError("bounded HTTP request returned no response")
                status = getattr(resp, "status_code", 0)
                if status == 429 or (500 <= int(status or 0) < 600):
                    last_error = f"HTTP {status}"
                    time.sleep(min(1.0 * (attempt + 1), 3.0))
                    continue
                if status != 200:
                    last_error = f"HTTP {status}"
                    break
                try:
                    payload = resp.json()
                except Exception as exc:  # malformed JSON
                    last_error = f"Malformed JSON: {exc}"
                    break
                if not isinstance(payload, dict):
                    last_error = "Unexpected JSON payload type"
                    break
                return payload
            except Exception as exc:  # timeouts, DNS, TLS
                last_error = f"{type(exc).__name__}: {exc}"
                time.sleep(min(0.8 * (attempt + 1), 2.0))
            finally:
                if resp is not None:
                    close = getattr(resp, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
        if stats is not None and last_error:
            stats.setdefault("errors", []).append(f"{url}: {last_error}")
        logger.debug("Structured provider request failed (%s): %s", url, last_error)
        return None

    # ------------------------------------------------------------------ Wikidata
    @staticmethod
    def _sparql_query(country_qids: List[str]) -> str:
        values = " ".join(f"wd:{q}" for q in country_qids)
        return (
            "SELECT DISTINCT ?company ?companyLabel ?website ?employees ?industryLabel WHERE {\n"
            "  ?company wdt:P31/wdt:P279* wd:Q4830453 .\n"
            f"  ?company wdt:P17 ?country . VALUES ?country {{ {values} }}\n"
            "  ?company wdt:P452 ?industry .\n"
            "  OPTIONAL { ?company wdt:P856 ?website . }\n"
            "  OPTIONAL { ?company wdt:P1128 ?employees . }\n"
            "  SERVICE wikibase:label { bd:serviceParam wikibase:language \"en\". }\n"
            "}\n"
            f"LIMIT {_SPARQL_PAGE_SIZE} OFFSET "
        )

    def _discover_from_wikidata(
        self,
        country_qids: List[str],
        industry_terms: List[str],
        excluded: List[str],
        stats: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not country_qids:
            stats["status"] = "SKIPPED_NO_GEOGRAPHY"
            return out
        # Pagination status is derived from real page outcomes: a truncated result set must
        # never be reported as SUCCESS, and a later successful page/query must never erase a
        # failure that already lost data (`stats["status"]` may carry an earlier iteration).
        pages_before = int(stats.get("pages", 0) or 0)
        inherited_failure = str(stats.get("status") or "").upper() in ("FAILED", "PARTIAL_FAILURE")
        failed_pages = 0
        query = self._sparql_query(country_qids)
        empty_pages = 0
        for page in range(_SPARQL_MAX_PAGES):
            payload = self._get_json(
                _SPARQL_ENDPOINT,
                {"query": f"{query}{page * _SPARQL_PAGE_SIZE}", "format": "json"},
                headers={"Accept": "application/sparql-results+json", "User-Agent": _USER_AGENT},
                stats=stats,
                read_timeout=max(self.read_timeout, 25.0),
                attempts=1,
            )
            if payload is None:
                # Pagination cannot resume past a hole without silently skipping records, so the
                # loop stops here; the missing page is recorded as a failed page instead.
                failed_pages += 1
                break
            rows = (((payload.get("results") or {}).get("bindings")) or [])
            stats["pages"] = int(stats.get("pages", 0)) + 1
            if not rows:
                empty_pages += 1
                break
            for row in rows:
                name = " ".join(str((row.get("companyLabel") or {}).get("value") or "").split())
                if not name or re.fullmatch(r"Q\d+", name):
                    continue
                if not is_valid_company_candidate(name, exclude_names=_excluded_keys(excluded)):
                    continue
                industry_label = str((row.get("industryLabel") or {}).get("value") or "").strip()
                matched_industry = _industry_matches([industry_label], industry_label, industry_terms)
                if not matched_industry:
                    continue
                website = str((row.get("website") or {}).get("value") or "").strip()
                domain = normalize_domain(website)
                if domain and (is_aggregator_domain(domain) or not _domain_matches_company(name, domain)):
                    domain = ""
                employee_count: Optional[int] = None
                emp_raw = str((row.get("employees") or {}).get("value") or "").strip()
                if emp_raw:
                    try:
                        employee_count = int(float(emp_raw))
                    except Exception:
                        employee_count = None
                entity_id = _extract_wikidata_id(str((row.get("company") or {}).get("value") or ""))
                source_url = f"https://www.wikidata.org/wiki/{entity_id}" if entity_id else _SPARQL_ENDPOINT
                out.append({
                    "name": clean_company_display_name(name),
                    "company_name": clean_company_display_name(name),
                    "domain": domain,
                    "website": f"https://{domain}" if domain else "",
                    "has_official_domain": bool(domain),
                    "domain_verified": bool(domain),
                    "industry": industry_label or matched_industry.title(),
                    "industry_evidence": (
                        f"Wikidata P452 industry = '{industry_label}'" if industry_label
                        else f"Matched configured industry term '{matched_industry}'"
                    ),
                    "employee_count": employee_count,
                    "employee_count_source": "wikidata:P1128" if employee_count else "",
                    "source_url": source_url,
                    "source_provider": "wikidata_sparql",
                    "source_type": "structured_company",
                    "source_urls": [source_url],
                    "supporting_evidence": [{
                        "url": source_url,
                        "title": f"Wikidata entity {entity_id or name}",
                        "snippet": (
                            f"{name} — industry: {industry_label or 'n/a'}"
                            + (f"; employees: {employee_count}" if employee_count else "")
                        ),
                        "evidence_type": "structured_registry",
                    }],
                    "discovery_method": "STRUCTURED_COMPANY_DISCOVERY",
                })
            if len(rows) < _SPARQL_PAGE_SIZE:
                break
        pages_ok = int(stats.get("pages", 0) or 0) - pages_before
        if failed_pages:
            # Some data was returned: partial, not failed. No data at all: failed.
            stats["status"] = "PARTIAL_FAILURE" if pages_ok else "FAILED"
        elif pages_ok:
            stats["status"] = "PARTIAL_FAILURE" if inherited_failure else "SUCCESS"
        elif inherited_failure:
            stats["status"] = "PARTIAL_FAILURE"
        else:
            stats["status"] = "NO_RESULTS"
        stats["candidates"] = len(out)
        return out

    # ------------------------------------------------------------------ Wikipedia
    def _wiki_search_titles(
        self,
        query: str,
        stats: Dict[str, Any],
        seen_titles: Set[str],
    ) -> List[str]:
        titles: List[str] = []
        for page in range(_WIKI_SEARCH_MAX_PAGES):
            payload = self._get_json(
                _WIKIPEDIA_API,
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srnamespace": 0,
                    "srlimit": _WIKI_SEARCH_PAGE_SIZE,
                    "sroffset": page * _WIKI_SEARCH_PAGE_SIZE,
                    "format": "json",
                    "formatversion": 2,
                },
                headers={"User-Agent": _USER_AGENT},
                stats=stats,
            )
            if payload is None:
                # A later page failing means the title set is incomplete. Keeping the earlier
                # SUCCESS would report a truncated page list as a complete provider run (D1).
                stats["status"] = "PARTIAL_FAILURE" if stats.get("pages") else "FAILED"
                break
            # A later successful query (next industry) must not erase an earlier failure: the
            # provider run already lost data, so it stays PARTIAL_FAILURE rather than SUCCESS.
            if stats.get("status") in ("FAILED", "PARTIAL_FAILURE"):
                stats["status"] = "PARTIAL_FAILURE"
            else:
                stats["status"] = "SUCCESS"
            stats["pages"] = int(stats.get("pages", 0)) + 1
            hits = ((payload.get("query") or {}).get("search")) or []
            if not hits:
                break
            for hit in hits:
                title = " ".join(str(hit.get("title") or "").split())
                if not title or title in seen_titles or _is_list_or_directory_title(title):
                    continue
                seen_titles.add(title)
                titles.append(title)
            total = int(((payload.get("query") or {}).get("searchinfo") or {}).get("totalhits") or 0)
            if len(hits) < _WIKI_SEARCH_PAGE_SIZE or (total and (page + 1) * _WIKI_SEARCH_PAGE_SIZE >= total):
                break
        return titles

    def _wiki_category_titles(
        self,
        category: str,
        stats: Dict[str, Any],
        seen_titles: Set[str],
    ) -> List[str]:
        titles: List[str] = []
        cont: Optional[str] = None
        for _page in range(_WIKI_CATEGORY_MAX_PAGES):
            params: Dict[str, Any] = {
                "action": "query",
                "list": "categorymembers",
                "cmtitle": f"Category:{category}",
                "cmtype": "page",
                "cmlimit": _WIKI_CATEGORY_PAGE_SIZE,
                "format": "json",
                "formatversion": 2,
            }
            if cont:
                params["cmcontinue"] = cont
            payload = self._get_json(
                _WIKIPEDIA_API, params, headers={"User-Agent": _USER_AGENT}, stats=stats
            )
            if payload is None:
                break
            stats["pages"] = int(stats.get("pages", 0)) + 1
            members = ((payload.get("query") or {}).get("categorymembers")) or []
            if not members:
                break
            for member in members:
                title = " ".join(str(member.get("title") or "").split())
                if not title or title in seen_titles or _is_list_or_directory_title(title):
                    continue
                seen_titles.add(title)
                titles.append(title)
            cont = (payload.get("continue") or {}).get("cmcontinue")
            if not cont:
                break
        return titles

    @staticmethod
    def _title_key(title: Any) -> str:
        """Canonical comparison key for a MediaWiki title (underscores/spacing collapsed)."""
        return " ".join(str(title or "").replace("_", " ").split())

    def _wiki_page_details(self, titles: List[str], stats: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """
        Resolve pageprops/extracts/extlinks for titles in batches.

        The returned map is keyed by the **requested** title, so callers keep a stable key even
        when MediaWiki normalizes ("dMart" -> "DMart") or redirects ("DMart" -> "Avenue
        Supermarts") an article. The resolved title is preserved in the value for provenance.

        Batch size never exceeds the MediaWiki extract maximum, and every requested title is
        accounted for in the diagnostics (resolved, missing article, or unmatched).
        """
        details: Dict[str, Dict[str, Any]] = {}
        requested = list(dict.fromkeys(t for t in (self._title_key(t) for t in titles) if t))
        stats["titles_requested"] = int(stats.get("titles_requested", 0)) + len(requested)
        stats.setdefault("titles_resolved", 0)
        stats.setdefault("missing_extracts", 0)
        stats.setdefault("unmatched_titles", 0)
        stats.setdefault("redirected_titles", 0)
        stats.setdefault("detail_requests", 0)
        stats.setdefault("detail_request_failures", 0)
        stats.setdefault("failed_detail_titles_count", 0)
        stats.setdefault("detail_partial_failure", False)
        missing_titles: List[str] = stats.setdefault("missing_article_titles", [])
        unmatched_titles: List[str] = stats.setdefault("unmatched_article_titles", [])
        failed_titles: List[str] = stats.setdefault("failed_detail_titles", [])

        for i in range(0, len(requested), _WIKI_BATCH_TITLES):
            batch = requested[i:i + _WIKI_BATCH_TITLES]
            payload = self._get_json(
                _WIKIPEDIA_API,
                {
                    "action": "query",
                    "titles": "|".join(batch),
                    "prop": "pageprops|extracts|extlinks",
                    "exintro": 1,
                    "explaintext": 1,
                    # Never ask for more extracts than one response can carry.
                    "exlimit": min(len(batch), _WIKI_EXTRACT_LIMIT),
                    "ellimit": "max",
                    "redirects": 1,
                    "format": "json",
                    "formatversion": 2,
                },
                headers={"User-Agent": _USER_AGENT},
                stats=stats,
            )
            stats["detail_requests"] = int(stats.get("detail_requests", 0)) + 1
            if payload is None:
                # The whole batch failed: account for every title in it instead of dropping the
                # batch silently. These are FAILED requests, distinct from missing articles.
                stats["detail_request_failures"] = int(stats.get("detail_request_failures", 0)) + 1
                stats["detail_partial_failure"] = True
                for req_title in batch:
                    stats["failed_detail_titles_count"] = (
                        int(stats.get("failed_detail_titles_count", 0)) + 1
                    )
                    if len(failed_titles) < _WIKI_MAX_TITLE_SAMPLES:
                        failed_titles.append(req_title)
                continue
            query = payload.get("query") or {}

            # MediaWiki reports normalization and redirects as separate lists; both must be
            # followed to map a requested title onto the page actually returned.
            alias: Dict[str, str] = {}
            for key in ("normalized", "redirects"):
                for entry in query.get(key) or []:
                    if not isinstance(entry, dict):
                        continue
                    frm = self._title_key(entry.get("from"))
                    to = self._title_key(entry.get("to"))
                    if frm and to:
                        alias[frm] = to

            pages: Dict[str, Dict[str, Any]] = {}
            for page in query.get("pages") or []:
                if not isinstance(page, dict):
                    continue
                page_key = self._title_key(page.get("title"))
                if page_key:
                    pages[page_key] = page

            for req_title in batch:
                resolved = req_title
                hops: Set[str] = set()
                while resolved in alias and resolved not in hops:
                    hops.add(resolved)
                    resolved = alias[resolved]
                page = pages.get(resolved) or pages.get(req_title)
                if page is None:
                    stats["unmatched_titles"] = int(stats.get("unmatched_titles", 0)) + 1
                    if len(unmatched_titles) < _WIKI_MAX_TITLE_SAMPLES:
                        unmatched_titles.append(req_title)
                    continue
                # ``missing`` is True under formatversion=2 and "" under formatversion=1.
                if "missing" in page and page.get("missing") not in (False, None):
                    if len(missing_titles) < _WIKI_MAX_TITLE_SAMPLES:
                        missing_titles.append(req_title)
                    continue
                page_title = self._title_key(page.get("title")) or resolved
                extract = str(page.get("extract") or "")
                if not extract:
                    # Not fatal: pageprops (hence the Wikidata item, hence P17) is returned
                    # even when this response carried no extract for the page.
                    stats["missing_extracts"] = int(stats.get("missing_extracts", 0)) + 1
                if page_title != req_title:
                    stats["redirected_titles"] = int(stats.get("redirected_titles", 0)) + 1
                details[req_title] = {
                    "requested_title": req_title,
                    "resolved_title": page_title,
                    "wikibase_item": ((page.get("pageprops") or {}).get("wikibase_item")) or "",
                    "extract": extract,
                    "extlinks": [
                        str(link.get("*") or link.get("url") or "")
                        for link in (page.get("extlinks") or [])
                        if isinstance(link, dict)
                    ],
                }
                stats["titles_resolved"] = int(stats.get("titles_resolved", 0)) + 1
        if stats.get("detail_partial_failure") and stats.get("status") == "SUCCESS":
            # Partial data was returned; never report an incomplete provider run as SUCCESS.
            stats["status"] = "PARTIAL_FAILURE"
        return details

    def _wikidata_entities(self, ids: List[str], stats: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        entities: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(ids), _WIKI_BATCH_ENTITIES):
            batch = ids[i:i + _WIKI_BATCH_ENTITIES]
            payload = self._get_json(
                _WIKIDATA_API,
                {
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "props": "claims|labels|descriptions",
                    "languages": "en",
                    "format": "json",
                },
                headers={"User-Agent": _USER_AGENT},
                stats=stats,
            )
            if payload is None:
                continue
            for eid, ent in (payload.get("entities") or {}).items():
                if isinstance(ent, dict):
                    entities[eid] = ent
        return entities

    @staticmethod
    def _claim_values(entity: Dict[str, Any], prop: str) -> List[Any]:
        values: List[Any] = []
        for claim in ((entity.get("claims") or {}).get(prop) or []):
            snak = (claim or {}).get("mainsnak") or {}
            value = (snak.get("datavalue") or {}).get("value")
            if value is not None:
                values.append(value)
        return values

    def _resolve_official_domain(
        self,
        name: str,
        claims_domains: List[str],
        extlinks: List[str],
    ) -> str:
        for dom in claims_domains:
            if dom and not is_aggregator_domain(dom) and _domain_matches_company(name, dom):
                return dom
        for link in extlinks or []:
            host = urlparse(link).netloc.lower()
            if not host or any(bad in host for bad in _EXTERNAL_LINK_BLOCKLIST):
                continue
            dom = normalize_domain(link)
            if dom and not is_aggregator_domain(dom) and _domain_matches_company(name, dom):
                return dom
        return ""

    @staticmethod
    def _matches_configured_geography(
        entity: Dict[str, Any],
        extract: str,
        country_qids: List[str],
        country_names: List[str],
    ) -> Tuple[bool, str]:
        """
        Decide whether a company really belongs to the configured geography.

        A Wikidata P17 country statement is authoritative. Without one, the article intro
        must explicitly name the configured country; otherwise the company is dropped rather
        than guessed (a global retailer merely operating in the country is not a local ICP).
        """
        claim_countries = [
            value.get("id")
            for value in StructuredCompanyDiscoveryProvider._claim_values(entity, "P17")
            if isinstance(value, dict) and value.get("id")
        ]
        if claim_countries:
            if country_qids and not (set(claim_countries) & set(country_qids)):
                return False, f"Wikidata P17 country {', '.join(claim_countries)} outside configured geography"
            return True, f"Wikidata P17 country {', '.join(claim_countries)}"
        intro = " ".join((extract or "").split())[:400].lower()
        for name in country_names:
            if name.lower() in intro:
                return True, f"Wikipedia intro states '{(name or '').title()}'"
        return False, "No structured country evidence for the configured geography"

    def _discover_from_wikipedia(
        self,
        industries: List[str],
        country_names: List[str],
        industry_terms: List[str],
        excluded: List[str],
        stats: Dict[str, Any],
        country_qids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        country_label = country_names[0].title() if country_names else ""
        seen_titles: Set[str] = set()
        title_to_industry: Dict[str, str] = {}

        # 1. Search API, one query per configured industry (all industries covered).
        for industry in industries:
            query = " ".join(p for p in (industry, "company", country_label) if p).strip()
            for title in self._wiki_search_titles(query, stats, seen_titles):
                title_to_industry.setdefault(title, industry)

        # 2. Category API, one category per configured industry and country.
        category_stats: Dict[str, Any] = {"pages": 0, "requests": 0}
        if country_label:
            for industry in industries:
                industry_cap = " ".join(w.capitalize() for w in industry.split())
                category = f"{industry_cap} companies of {country_label}"
                for title in self._wiki_category_titles(category, category_stats, seen_titles):
                    title_to_industry.setdefault(title, industry)
        stats["category_requests"] = category_stats.get("requests", 0)
        stats["category_pages"] = category_stats.get("pages", 0)

        if not title_to_industry:
            stats["status"] = stats.get("status") or "NO_RESULTS"
            return out

        # 3. Page details (pageprops, intro extract, external links) in batches.
        ordered_titles = list(title_to_industry.keys())
        details = self._wiki_page_details(ordered_titles, stats)

        # 4. Wikidata claims for every resolved entity (official site, employees, industry).
        entity_ids = list(dict.fromkeys(
            d.get("wikibase_item") for d in details.values() if d.get("wikibase_item")
        ))
        entities = self._wikidata_entities(entity_ids, stats) if entity_ids else {}

        # 5. Resolve industry QID labels collected from P452 claims (batched).
        industry_qids: List[str] = []
        for ent in entities.values():
            for val in self._claim_values(ent, "P452"):
                if isinstance(val, dict) and val.get("id") and val["id"] not in industry_qids:
                    industry_qids.append(val["id"])
        industry_labels: Dict[str, str] = {}
        if industry_qids:
            label_entities = self._wikidata_entities(
                industry_qids[:400], {"requests": 0, "pages": 0, "errors": []}
            )
            for qid, ent in label_entities.items():
                label = (((ent.get("labels") or {}).get("en") or {}).get("value")) or ""
                if label:
                    industry_labels[qid] = label

        seen_resolved_titles: Set[str] = set()
        for title in ordered_titles:
            detail = details.get(title)
            if not detail:
                # A page that could not be resolved is already counted in
                # missing_article_titles / unmatched_article_titles diagnostics.
                continue
            resolved_title = detail.get("resolved_title") or title
            resolved_key = normalize_company_name(resolved_title)
            # Two different search titles can redirect to the same article; keep one candidate.
            if resolved_key and resolved_key in seen_resolved_titles:
                stats["redirect_duplicates"] = int(stats.get("redirect_duplicates", 0)) + 1
                continue
            if resolved_key:
                seen_resolved_titles.add(resolved_key)
            if _is_list_or_directory_title(resolved_title):
                stats["redirect_list_rejected"] = int(stats.get("redirect_list_rejected", 0)) + 1
                continue
            title_name = clean_company_display_name(re.sub(r"\s*\([^)]*\)\s*$", "", resolved_title))
            entity_label = clean_company_display_name(
                ((((entities.get(detail.get("wikibase_item") or "", {}) or {}).get("labels") or {})
                  .get("en") or {}).get("value")) or ""
            )
            name = title_name
            if entity_label and is_valid_company_candidate(entity_label, exclude_names=_excluded_keys(excluded)):
                # Use whichever of article title / Wikidata label is the more specific form.
                norm_title = normalize_company_name(title_name)
                norm_label = normalize_company_name(entity_label)
                if norm_title and norm_label and (norm_title in norm_label or norm_label in norm_title):
                    name = entity_label if len(norm_label) >= len(norm_title) else title_name
                elif not norm_title:
                    name = entity_label
            # Titles were already filtered against list/category/directory patterns. A real
            # company article is a valid identity source; Wikipedia list pages never reach here.
            if not name or not is_valid_company_candidate(name, exclude_names=_excluded_keys(excluded)):
                continue
            if is_market_report_or_directory_page(resolved_title, resolved_title, detail.get("extract", "")):
                continue
            entity = entities.get(detail.get("wikibase_item") or "", {}) or {}

            # Never treat a person article (e.g. a founder biography) as a company.
            instance_of = [
                value.get("id")
                for value in self._claim_values(entity, "P31")
                if isinstance(value, dict) and value.get("id")
            ]
            if "Q5" in instance_of:
                stats["person_rejected"] = int(stats.get("person_rejected", 0)) + 1
                continue

            claim_domains: List[str] = []
            for val in self._claim_values(entity, "P856"):
                if isinstance(val, str):
                    claim_domains.append(normalize_domain(val))
            domain = self._resolve_official_domain(name, claim_domains, detail.get("extlinks") or [])

            employee_count: Optional[int] = None
            for val in self._claim_values(entity, "P1128"):
                amount: Any = None
                if isinstance(val, dict):
                    amount = val.get("amount")
                elif isinstance(val, (int, float)):
                    amount = val
                if amount is not None:
                    try:
                        employee_count = int(float(str(amount)))
                        break
                    except Exception:
                        continue

            claim_industry_labels: List[str] = []
            for val in self._claim_values(entity, "P452"):
                if isinstance(val, dict) and val.get("id"):
                    lbl = industry_labels.get(val["id"])
                    if lbl:
                        claim_industry_labels.append(lbl)

            configured_industry = title_to_industry.get(title, "")
            extract = detail.get("extract") or ""
            # Geography must be structurally evidenced, never inferred.
            in_geo, geo_evidence = self._matches_configured_geography(
                entity, extract, list(country_qids or []), country_names
            )
            if not in_geo:
                # Distinguish "no extract was returned for this page" from a real geography
                # mismatch, so a missing extract is never mistaken for a country mismatch.
                if extract:
                    stats["geography_rejected"] = int(stats.get("geography_rejected", 0)) + 1
                else:
                    stats["geography_rejected_no_extract"] = int(
                        stats.get("geography_rejected_no_extract", 0)
                    ) + 1
                continue
            # Industry evidence must be real: a Wikidata P452 label or an explicit industry
            # term in the article intro. The search query's own industry is NOT evidence.
            matched = _industry_matches(
                claim_industry_labels,
                f"{title} {extract[:220]}",
                industry_terms,
            )
            if not matched:
                stats["industry_rejected"] = int(stats.get("industry_rejected", 0)) + 1
                continue

            article_slug = quote(resolved_title.replace(" ", "_"), safe="(),'_-.:")
            source_url = (
                f"https://en.wikipedia.org/wiki/{article_slug}"
                if not detail.get("wikibase_item")
                else f"https://www.wikidata.org/wiki/{detail['wikibase_item']}"
            )
            industry_evidence = (
                f"Wikidata P452 industry = '{', '.join(claim_industry_labels)}'"
                if claim_industry_labels
                else f"Wikipedia article matched configured industry '{configured_industry}'"
            )
            snippet = " ".join(extract.split())[:260] or f"{name} — Wikipedia article."
            out.append({
                "name": name,
                "company_name": name,
                "domain": domain,
                "website": f"https://{domain}" if domain else "",
                "has_official_domain": bool(domain),
                "domain_verified": bool(domain),
                "industry": (claim_industry_labels[0] if claim_industry_labels else configured_industry),
                "industry_evidence": industry_evidence,
                "location_evidence": geo_evidence,
                "employee_count": employee_count,
                "employee_count_source": "wikidata:P1128" if employee_count else "",
                "source_url": source_url,
                "source_provider": "wikipedia_api",
                "source_type": "structured_company",
                "wikipedia_title": resolved_title,
                "wikipedia_requested_title": title,
                "source_urls": [source_url],
                "supporting_evidence": [{
                    "url": source_url,
                    "title": f"Wikipedia: {resolved_title}",
                    "snippet": snippet,
                    "evidence_type": "encyclopedia_article",
                }],
                "discovery_method": "STRUCTURED_COMPANY_DISCOVERY",
            })
        stats["candidates"] = len(out)
        return out

    # ------------------------------------------------------------------ public API
    def discover(
        self,
        product_profile: Dict[str, Any],
        limit: Optional[int] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Discover companies from structured corporate sources for one product profile.

        Returns {"candidates": [...], "diagnostics": {...}, "limitations": [...]}.
        `limit` is only applied when explicitly supplied by the caller.
        """
        started = time.monotonic()
        profile = product_profile or {}
        industries = list(profile.get("explicit_industries") or []) or list(profile.get("target_industries") or [])
        if not industries:
            industries = [str(profile.get("product_category") or "").strip()] if profile.get("product_category") else []
        industries = [i for i in dict.fromkeys(i.strip() for i in industries) if i]
        geographies = list(profile.get("target_geography") or [])
        excluded = list(profile.get("excluded_entities") or [])
        industry_terms = _industry_terms(industries)

        diagnostics: Dict[str, Any] = {
            "industries_covered": industries,
            "geography_configured": geographies,
            "country_qids": resolve_country_qids(geographies),
            "country_names": resolve_country_names(geographies),
            "providers": {},
            "requests": 0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": 0.0,
        }
        limitations: List[str] = []

        if not industries:
            limitations.append("No target industries configured; structured discovery skipped.")
            diagnostics["status"] = "SKIPPED_NO_INDUSTRIES"
            diagnostics["elapsed_seconds"] = round(time.monotonic() - started, 2)
            return {"candidates": [], "diagnostics": diagnostics, "limitations": limitations}

        country_qids = diagnostics["country_qids"]
        country_names = diagnostics["country_names"]
        if not country_qids:
            limitations.append(
                "Configured geography could not be mapped to a Wikidata country; "
                "Wikidata SPARQL discovery skipped (no fabricated geography filter)."
            )

        collected: Dict[str, Dict[str, Any]] = {}
        previous_deadline = getattr(self, "_active_deadline", None)
        self._active_deadline = deadline
        try:
            return self._discover_with_deadline(
                product_profile, industries, geographies, excluded, industry_terms,
                country_qids, country_names, diagnostics, limitations, collected,
                started, limit, deadline,
            )
        finally:
            self._active_deadline = previous_deadline

    def _discover_with_deadline(
        self,
        product_profile: Dict[str, Any],
        industries: List[str],
        geographies: List[str],
        excluded: List[str],
        industry_terms: List[str],
        country_qids: List[str],
        country_names: List[str],
        diagnostics: Dict[str, Any],
        limitations: List[str],
        collected: Dict[str, Dict[str, Any]],
        started: float,
        limit: Optional[int],
        deadline: Optional[float],
    ) -> Dict[str, Any]:
        for source_name, runner in (
            (
                "wikidata_sparql",
                lambda st: self._discover_from_wikidata(country_qids, industry_terms, excluded, st),
            ),
            (
                "wikipedia_api",
                lambda st: self._discover_from_wikipedia(
                    industries, country_names, industry_terms, excluded, st, country_qids=country_qids
                ) if country_names else [],
            ),
        ):
            provider_stats: Dict[str, Any] = {"status": "NOT_RUN", "pages": 0, "requests": 0, "errors": []}
            if source_name == "wikipedia_api" and not country_names:
                provider_stats["status"] = "SKIPPED_NO_GEOGRAPHY"
                diagnostics["providers"][source_name] = provider_stats
                continue
            if deadline is not None and time.monotonic() >= deadline:
                provider_stats["status"] = "SKIPPED_DEADLINE"
                limitations.append(f"{source_name} skipped: run deadline reached before executing.")
                diagnostics["providers"][source_name] = provider_stats
                continue
            try:
                results = runner(provider_stats)
            except Exception as exc:  # never let one provider break discovery
                provider_stats["status"] = "FAILED"
                provider_stats.setdefault("errors", []).append(f"{type(exc).__name__}: {exc}")
                logger.warning("Structured provider %s failed: %s", source_name, exc)
                results = []
            provider_stats["candidates_returned"] = len(results)
            diagnostics["providers"][source_name] = provider_stats
            if provider_stats.get("errors"):
                limitations.append(
                    f"{source_name} reported {len(provider_stats['errors'])} request error(s); "
                    "results from this provider may be incomplete."
                )
            for cand in results:
                key = normalize_company_name(cand.get("company_name") or cand.get("name") or "")
                if not key:
                    continue
                existing = collected.get(key)
                if existing is None:
                    collected[key] = cand
                    continue
                # Cross-provider dedupe: merge evidence, preferring a verified official domain.
                if not existing.get("domain") and cand.get("domain"):
                    existing["domain"] = cand["domain"]
                    existing["website"] = cand["website"]
                    existing["has_official_domain"] = True
                    existing["domain_verified"] = True
                if not existing.get("employee_count") and cand.get("employee_count"):
                    existing["employee_count"] = cand["employee_count"]
                    existing["employee_count_source"] = cand.get("employee_count_source", "")
                for url in cand.get("source_urls") or []:
                    if url and url not in existing.setdefault("source_urls", []):
                        existing["source_urls"].append(url)
                if cand.get("source_provider") and cand["source_provider"] not in str(existing.get("source_provider", "")):
                    existing["source_provider"] = f"{existing.get('source_provider')}+{cand['source_provider']}"
                for ev in cand.get("supporting_evidence") or []:
                    if ev not in existing.setdefault("supporting_evidence", []):
                        existing["supporting_evidence"].append(ev)

        candidates = list(collected.values())
        candidates.sort(key=lambda c: (1 if c.get("has_official_domain") else 0, c.get("name", "")), reverse=True)
        total_discovered = len(candidates)
        truncated_by: Optional[str] = None
        if limit is not None and limit >= 0 and total_discovered > limit:
            candidates = candidates[:limit]
            truncated_by = "user_requested_limit"

        provider_statuses = {
            name: str((state or {}).get("status") or "")
            for name, state in (diagnostics.get("providers") or {}).items()
        }
        provider_warnings = structured_provider_warnings(diagnostics.get("providers") or {})
        total_failed_details = sum(
            int((state or {}).get("failed_detail_titles_count") or 0)
            for state in (diagnostics.get("providers") or {}).values()
        )
        # An incomplete provider run must never be flattened to plain SUCCESS (or FAILED).
        aggregate_status = aggregate_structured_status(candidates, diagnostics.get("providers") or {})
        for warning in provider_warnings:
            if warning not in limitations:
                limitations.append(warning)
        diagnostics.update({
            "status": aggregate_status,
            "provider_statuses": provider_statuses,
            "provider_warnings": provider_warnings,
            "failed_detail_titles_count": total_failed_details,
            "candidates_discovered": total_discovered,
            "candidates_returned": len(candidates),
            "truncated_by": truncated_by,
            "requests": int(diagnostics.get("requests", 0)) + self._requests_made,
            "elapsed_seconds": round(time.monotonic() - started, 2),
            "documented_limits": {
                "sparql_page_size": _SPARQL_PAGE_SIZE,
                "sparql_max_pages": _SPARQL_MAX_PAGES,
                "wikipedia_search_page_size": _WIKI_SEARCH_PAGE_SIZE,
                "wikipedia_search_max_pages": _WIKI_SEARCH_MAX_PAGES,
                "wikipedia_category_page_size": _WIKI_CATEGORY_PAGE_SIZE,
                "wikipedia_category_max_pages": _WIKI_CATEGORY_MAX_PAGES,
                "wikipedia_extract_batch_size": _WIKI_BATCH_TITLES,
                "wikipedia_extract_limit_per_request": _WIKI_EXTRACT_LIMIT,
            },
        })
        if total_discovered:
            limitations.append(
                "Structured sources cover companies with Wikidata/Wikipedia presence; "
                "this is not exhaustive market coverage."
            )
        return {"candidates": candidates, "diagnostics": diagnostics, "limitations": limitations}
