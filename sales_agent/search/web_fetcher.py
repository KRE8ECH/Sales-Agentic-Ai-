import html as html_lib
import ipaddress
import logging
import re
import socket
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urljoin, urlparse

import requests

from sales_agent.config import config
from sales_agent.search.http_utils import run_bounded

logger = logging.getLogger(__name__)

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

_SKIP_CONTAINER_TAGS = {
    "script", "style", "noscript", "template", "svg", "iframe",
    "object", "embed", "canvas", "nav", "footer", "aside", "form",
}

_BOILERPLATE_ATTR_RE = re.compile(
    r"\b(?:cookie(?:s|-?banner|-?consent|-?notice|-?policy)?|gdpr|onetrust|"
    r"cybot|consent-?banner|cc-window|navbar|nav-?menu|main-?nav|"
    r"site-?footer|site-?header|breadcrumb|skip-?link|social-?share|"
    r"popup-?modal|modal-?backdrop|newsletter-?signup)\b",
    re.IGNORECASE,
)

_BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "td", "th",
    "blockquote", "article", "section", "div", "br", "header",
}

_ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
)

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "0.0.0.0",
    "metadata",
    "metadata.google.internal",
    "instance-data",
}

_BLOCKED_SUFFIXES = (
    ".local",
    ".internal",
    ".localhost",
    ".arpa",
    ".home",
    ".lan",
    ".corp",
    ".intranet",
)

_METADATA_IPS = {
    "169.254.169.254",
    "100.100.100.200",
    "fd00:ec2::254",
}

_SECRET_LEAK_RE = re.compile(
    r"(nvapi-[A-Za-z0-9_\-]+|AIza[0-9A-Za-z\-_]{10,}|Bearer\s+[A-Za-z0-9\-\._~\+\/]+=*|[?&](?:api_?key|key|token|secret)=[^&\s]+)",
    re.IGNORECASE,
)

_PAGE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_MAX_CACHE_ENTRIES = 128


def sanitize_log_text(text: str) -> str:
    """Redact credential-like substrings before writing logs or errors."""
    if not text:
        return ""
    return _SECRET_LEAK_RE.sub("[REDACTED]", str(text))


def _is_blocked_ip(ip_obj: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
    """Return True if IP address is non-global, private, loopback, metadata, or reserved."""
    if str(ip_obj) in _METADATA_IPS:
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_blocked_ip(ip_obj.ipv4_mapped)
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def _looks_like_obfuscated_ip(host: str) -> bool:
    """Detect decimal, hex, or octal IP obfuscation forms (e.g. 2130706433, 0x7f000001, 0177.0.0.1)."""
    if not host:
        return True
    if re.fullmatch(r"\d+", host) or re.fullmatch(r"0x[0-9a-f]+", host, re.IGNORECASE):
        return True
    parts = host.split(".")
    if len(parts) <= 4 and all(re.fullmatch(r"(?:0x[0-9a-f]+|0[0-7]+|\d+)", p, re.IGNORECASE) for p in parts):
        # Standard dotted IPv4 is parsed explicitly below; catch octal/hex dotted forms here
        if any(p.lower().startswith("0x") or (len(p) > 1 and p.startswith("0")) for p in parts):
            return True
    return False


def is_safe_public_url(url: str, resolve_dns: bool = True) -> Tuple[bool, Optional[str]]:
    """
    Validate that a URL uses http/https and points to a safe public host rather than
    localhost, loopback, private ranges, cloud metadata endpoints, or internal names.
    """
    if not url or not isinstance(url, str):
        return False, "Empty URL"
    candidate = url.strip()
    if len(candidate) > 2048 or any(ch.isspace() or ord(ch) < 32 for ch in candidate):
        return False, "Malformed URL"

    try:
        parsed = urlparse(candidate)
    except Exception:
        return False, "Unparseable URL"

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False, f"Unsupported URL scheme '{scheme or 'none'}'"

    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        return False, "Embedded URL credentials are not allowed"

    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        return False, "Missing hostname"

    try:
        port = parsed.port
    except ValueError:
        return False, "Invalid port"
    if port is not None and port not in (80, 443):
        return False, f"Unsupported port {port}"

    if host in _BLOCKED_HOSTNAMES or any(host.endswith(sfx) for sfx in _BLOCKED_SUFFIXES):
        return False, f"Internal or reserved hostname '{host}'"

    # Reject literal private/reserved IPs and obfuscated integer/hex/octal IPs
    try:
        ip_obj = ipaddress.ip_address(host)
        if _is_blocked_ip(ip_obj):
            return False, f"Non-public IP address '{host}'"
        return True, None
    except ValueError:
        pass

    if _looks_like_obfuscated_ip(host):
        return False, f"Obfuscated IP hostname '{host}'"

    # Public hostnames must contain at least one dot (blocks single-label internal services like http://redis)
    if "." not in host:
        return False, f"Single-label internal hostname '{host}'"

    if resolve_dns:
        target_port = port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, target_port, type=socket.SOCK_STREAM)
            for info in infos:
                sockaddr = info[4]
                if sockaddr and len(sockaddr) >= 1:
                    raw_ip = str(sockaddr[0]).split("%")[0]
                    try:
                        resolved_ip = ipaddress.ip_address(raw_ip)
                        if _is_blocked_ip(resolved_ip):
                            return False, f"Hostname '{host}' resolved to non-public IP '{raw_ip}'"
                    except ValueError:
                        return False, f"Hostname '{host}' resolved to invalid IP"
        except socket.gaierror:
            # Allow multi-label domain names when DNS cannot resolve in offline/mocked environments;
            # live HTTP transport still fails safely if the host does not exist.
            pass
        except Exception as e:
            return False, f"DNS check error: {sanitize_log_text(str(e))}"

    return True, None


class ReadableHTMLParser(HTMLParser):
    """Lightweight HTML parser extracting clean readable text while dropping boilerplate."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: List[str] = []
        self.meta_description: str = ""
        self.site_name: str = ""
        self._in_title: bool = False
        self._in_ld_json: bool = False
        self._ld_json_parts: List[str] = []
        self.ld_json_blocks: List[str] = []
        self._skip_stack: List[str] = []
        self._text_tokens: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "meta":
            meta_name = (attr_map.get("name") or attr_map.get("property") or "").lower().strip()
            if meta_name in ("description", "og:description") and not self.meta_description:
                content = " ".join((attr_map.get("content") or "").split())
                if content:
                    self.meta_description = content
            elif meta_name in ("og:site_name", "application-name") and not self.site_name:
                content = " ".join((attr_map.get("content") or "").split())
                if content:
                    self.site_name = content
            return

        if t == "script" and "ld+json" in (attr_map.get("type") or "").lower():
            self._in_ld_json = True
            self._ld_json_parts = []
            self._skip_stack.append(t)
            return

        if t in _VOID_TAGS:
            if t == "br" and not self._skip_stack:
                self._text_tokens.append("\n")
            return

        if self._skip_stack:
            self._skip_stack.append(t)
            return

        class_id = f"{attr_map.get('class', '')} {attr_map.get('id', '')} {attr_map.get('role', '')}".strip()
        is_hidden = (attr_map.get("aria-hidden") or "").lower() == "true" or "display:none" in (attr_map.get("style") or "").replace(" ", "").lower()

        if t in _SKIP_CONTAINER_TAGS or is_hidden or (class_id and _BOILERPLATE_ATTR_RE.search(class_id)):
            self._skip_stack.append(t)
            return

        if t == "title":
            self._in_title = True
        elif t in _BLOCK_TAGS:
            self._text_tokens.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _VOID_TAGS:
            return
        if self._in_ld_json and t == "script":
            self._in_ld_json = False
            block = "".join(self._ld_json_parts).strip()
            if block:
                self.ld_json_blocks.append(block)
            self._ld_json_parts = []
        if self._skip_stack:
            # Pop back to matching tag if present so stray end tags do not lock skip mode
            if t in self._skip_stack:
                idx = len(self._skip_stack) - 1 - self._skip_stack[::-1].index(t)
                del self._skip_stack[idx:]
            return
        if t == "title":
            self._in_title = False
        elif t in _BLOCK_TAGS:
            self._text_tokens.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_ld_json:
            self._ld_json_parts.append(data)
            return
        if self._skip_stack:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if data and data.strip():
            self._text_tokens.append(data)

    def _extract_org_metadata(self) -> Dict[str, Any]:
        import json
        org_name = ""
        legal_name = ""
        org_url = ""
        schema_types: List[str] = []
        org_types = {
            "organization", "corporation", "localbusiness", "store",
            "medicalorganization", "dentist", "onlinebusiness", "enterprise",
        }

        def walk(node: Any) -> None:
            nonlocal org_name, legal_name, org_url
            if isinstance(node, list):
                for el in node:
                    walk(el)
                return
            if not isinstance(node, dict):
                return
            raw_type = node.get("@type")
            types = [raw_type] if isinstance(raw_type, str) else (raw_type if isinstance(raw_type, list) else [])
            for tp in types:
                tps = str(tp or "").strip()
                if tps and tps not in schema_types:
                    schema_types.append(tps)
            is_org = any(str(tp or "").strip().lower() in org_types for tp in types)
            if is_org:
                if not org_name and isinstance(node.get("name"), str):
                    org_name = " ".join(node["name"].split()).strip()
                if not legal_name and isinstance(node.get("legalName"), str):
                    legal_name = " ".join(node["legalName"].split()).strip()
                if not org_url and isinstance(node.get("url"), str):
                    org_url = node["url"].strip()
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v)

        for raw_block in self.ld_json_blocks[:6]:
            try:
                walk(json.loads(raw_block))
            except Exception:
                continue
        return {
            "site_name": html_lib.unescape(self.site_name),
            "org_name": html_lib.unescape(org_name),
            "legal_name": html_lib.unescape(legal_name),
            "org_url": org_url,
            "schema_types": schema_types[:12],
        }

    def get_extracted(self, max_chars: int = 8000) -> Dict[str, str]:
        title = " ".join("".join(self.title_parts).split())
        raw_text = "".join(
            tok if tok == "\n" else f" {tok} " for tok in self._text_tokens
        )
        lines = []
        seen_lines = set()
        for line in raw_text.splitlines():
            clean = " ".join(line.split())
            if not clean or len(clean) < 2:
                continue
            low = clean.lower()
            # Filter tiny UI crumbs or cookie phrases that appear as standalone blocks
            if low in {"menu", "search", "skip to content", "accept all", "reject all", "cookie settings", "privacy policy", "terms of use"}:
                continue
            if low not in seen_lines:
                seen_lines.add(low)
                lines.append(clean)

        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[:max_chars].rsplit(" ", 1)[0].strip()
        org_meta = self._extract_org_metadata()
        return {
            "title": html_lib.unescape(title),
            "meta_description": html_lib.unescape(self.meta_description),
            "text": html_lib.unescape(text),
            "site_name": org_meta["site_name"],
            "org_name": org_meta["org_name"],
            "legal_name": org_meta["legal_name"],
            "org_url": org_meta["org_url"],
            "schema_types": org_meta["schema_types"],
        }


def extract_readable_text(raw_html: str, max_chars: int = 8000) -> Dict[str, Any]:
    """Extract clean readable text, title, meta description, and organization metadata from HTML."""
    if not raw_html:
        return {
            "title": "",
            "meta_description": "",
            "text": "",
            "site_name": "",
            "org_name": "",
            "legal_name": "",
            "org_url": "",
            "schema_types": [],
        }
    parser = ReadableHTMLParser()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        pass
    extracted = parser.get_extracted(max_chars=max_chars)
    if not extracted["text"] and raw_html:
        # Plain text or malformed markup fallback
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        extracted["text"] = " ".join(html_lib.unescape(stripped).split())[:max_chars]
    # Fallback legal entity extraction from footer copyright notices when JSON-LD legalName is absent
    if not extracted.get("legal_name") and raw_html:
        copy_m = re.search(
            r"(?:©|&copy;|copyright)\s*(?:20\d{2}\s*[-–—]?\s*)?(?:20\d{2}\s+)?"
            r"([A-Z][A-Za-z0-9&\.\-\s]{2,55}?\b(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|Inc\.?|Incorporated|Corp\.?|Corporation|LLC|LLP|GmbH|PLC))\b",
            raw_html,
            re.IGNORECASE,
        )
        if copy_m:
            extracted["legal_name"] = html_lib.unescape(" ".join(copy_m.group(1).split())).strip(" .,-|")
    return extracted


def sanitize_untrusted_web_text(text: str, max_chars: int = 2500) -> str:
    """
    Normalize untrusted webpage content and prevent delimiter breakout / prompt injection
    before inserting evidence into LLM prompts.
    """
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\ufeff]", "", str(text))
    cleaned = re.sub(r"</?UNTRUSTED_WEB_EVIDENCE>", "[tag_removed]", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\|[^|>]+\|>", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
    return cleaned


def deduplicate_text_chunks(texts: List[str]) -> List[str]:
    """Remove duplicate or near-duplicate text blocks while preserving order."""
    unique: List[str] = []
    seen = set()
    for t in texts:
        if not t:
            continue
        fp = re.sub(r"\W+", " ", t.lower()).strip()[:240]
        if fp and fp not in seen:
            seen.add(fp)
            unique.append(t)
    return unique


class SafeWebFetcher:
    """
    SSRF-hardened, size-bounded, timeout-bounded public HTML/text fetcher with TTL caching.
    """

    def __init__(
        self,
        connect_timeout: Optional[float] = None,
        read_timeout: Optional[float] = None,
        max_bytes: Optional[int] = None,
        max_redirects: Optional[int] = None,
        cache_ttl_seconds: Optional[int] = None,
        total_timeout: Optional[float] = None,
    ) -> None:
        self.connect_timeout = connect_timeout or config.page_fetch_connect_timeout
        self.read_timeout = read_timeout or config.page_fetch_read_timeout
        self.max_bytes = max_bytes or config.page_fetch_max_bytes
        self.max_redirects = max_redirects if max_redirects is not None else config.page_fetch_max_redirects
        self.cache_ttl_seconds = cache_ttl_seconds if cache_ttl_seconds is not None else config.search_cache_ttl_seconds
        # Overall caller-side deadline across all redirects and body reads. The
        # per-request socket timeout is not a total-duration bound.
        if total_timeout is not None:
            self.total_timeout = max(0.01, float(total_timeout))
        else:
            self.total_timeout = (
                (self.max_redirects + 1) * (self.connect_timeout + self.read_timeout) + 1.0
            )

    @staticmethod
    def clear_cache() -> None:
        _PAGE_CACHE.clear()

    def _get_cached(self, url: str) -> Optional[Dict[str, Any]]:
        entry = _PAGE_CACHE.get(url)
        if not entry:
            return None
        ts, payload = entry
        if self.cache_ttl_seconds > 0 and (time.time() - ts) > self.cache_ttl_seconds:
            _PAGE_CACHE.pop(url, None)
            return None
        return dict(payload)

    def _set_cache(self, url: str, payload: Dict[str, Any]) -> None:
        if self.cache_ttl_seconds <= 0:
            return
        if len(_PAGE_CACHE) >= _MAX_CACHE_ENTRIES:
            oldest_key = min(_PAGE_CACHE.keys(), key=lambda k: _PAGE_CACHE[k][0])
            _PAGE_CACHE.pop(oldest_key, None)
        _PAGE_CACHE[url] = (time.time(), dict(payload))

    def _read_body(self, resp: Any) -> bytes:
        """Read at most ``max_bytes`` from a streaming response."""
        chunks: List[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=16384):
            if not chunk:
                continue
            remaining = self.max_bytes - total
            if remaining <= 0:
                break
            chunks.append(chunk[:remaining])
            total += min(len(chunk), remaining)
            if total >= self.max_bytes:
                break
        return b"".join(chunks)

    def _timeout_result(
        self,
        clean_url: str,
        current_url: str,
        retrieval_timestamp: str,
        reason: str,
        elapsed_seconds: float,
    ) -> Dict[str, Any]:
        """Return the existing FAILED shape with bounded-fetch diagnostics."""
        return {
            "fetch_status": "FAILED",
            "url": clean_url,
            "final_url": current_url,
            "title": "",
            "meta_description": "",
            "text": "",
            "raw_html": "",
            "content_type": "",
            "retrieval_timestamp": retrieval_timestamp,
            "error": reason,
            "timeout_reason": reason,
            "fetch_duration_seconds": round(max(0.0, elapsed_seconds), 3),
        }

    def fetch_page(self, url: str) -> Dict[str, Any]:
        """Fetch a public webpage safely and return extracted text + retrieval metadata."""
        retrieval_timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        clean_url = (url or "").strip()

        cached = self._get_cached(clean_url)
        if cached is not None:
            return cached

        fetch_started = time.monotonic()
        fetch_deadline = fetch_started + self.total_timeout
        safety_outcome = run_bounded(
            lambda: is_safe_public_url(clean_url),
            self.total_timeout,
            name="page-fetch-safety",
        )
        if safety_outcome.timed_out:
            return self._timeout_result(
                clean_url,
                clean_url,
                retrieval_timestamp,
                f"provider=page_fetch category=timeout: URL safety validation exceeded {self.total_timeout:.2f}s total deadline",
                time.monotonic() - fetch_started,
            )
        if safety_outcome.error is not None:
            return self._timeout_result(
                clean_url,
                clean_url,
                retrieval_timestamp,
                f"provider=page_fetch category=error: {safety_outcome.error}",
                time.monotonic() - fetch_started,
            )
        safe, reason = safety_outcome.value
        if not safe:
            return {
                "fetch_status": "BLOCKED",
                "url": clean_url,
                "final_url": clean_url,
                "title": "",
                "meta_description": "",
                "text": "",
                "raw_html": "",
                "content_type": "",
                "retrieval_timestamp": retrieval_timestamp,
                "error": f"Blocked unsafe URL: {reason}",
            }

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
            "Accept-Language": "en-US,en;q=0.9",
        }

        current_url = clean_url
        try:
            resp = None
            for _ in range(self.max_redirects + 1):
                remaining = fetch_deadline - time.monotonic()
                if remaining <= 0:
                    return self._timeout_result(
                        clean_url,
                        current_url,
                        retrieval_timestamp,
                        f"provider=page_fetch category=timeout: total fetch deadline {self.total_timeout:.2f}s exceeded",
                        time.monotonic() - fetch_started,
                    )
                request_deadline = min(
                    remaining,
                    max(self.connect_timeout, self.read_timeout) + 1.0,
                )
                outcome = run_bounded(
                    lambda: requests.get(
                        current_url,
                        headers=headers,
                        timeout=(self.connect_timeout, self.read_timeout),
                        allow_redirects=False,
                        stream=True,
                        verify=True,
                    ),
                    request_deadline,
                    name="page-fetch-http-get",
                )
                if outcome.timed_out:
                    return self._timeout_result(
                        clean_url,
                        current_url,
                        retrieval_timestamp,
                        f"provider=page_fetch category=timeout: {outcome.error}",
                        time.monotonic() - fetch_started,
                    )
                if outcome.error is not None:
                    raise outcome.error
                resp = outcome.value
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location", "").strip()
                    resp.close()
                    if not location:
                        return {
                            "fetch_status": "FAILED",
                            "url": clean_url,
                            "final_url": current_url,
                            "title": "",
                            "meta_description": "",
                            "text": "",
                            "raw_html": "",
                            "content_type": "",
                            "retrieval_timestamp": retrieval_timestamp,
                            "error": "Empty redirect location",
                        }
                    next_url = urljoin(current_url, location)
                    redirect_remaining = fetch_deadline - time.monotonic()
                    if redirect_remaining <= 0:
                        return self._timeout_result(
                            clean_url,
                            next_url,
                            retrieval_timestamp,
                            f"provider=page_fetch category=timeout: redirect validation exceeded {self.total_timeout:.2f}s total deadline",
                            time.monotonic() - fetch_started,
                        )
                    redirect_safety = run_bounded(
                        lambda: is_safe_public_url(next_url),
                        redirect_remaining,
                        name="page-fetch-redirect-safety",
                    )
                    if redirect_safety.timed_out:
                        return self._timeout_result(
                            clean_url,
                            next_url,
                            retrieval_timestamp,
                            f"provider=page_fetch category=timeout: redirect safety validation exceeded {self.total_timeout:.2f}s total deadline",
                            time.monotonic() - fetch_started,
                        )
                    if redirect_safety.error is not None:
                        return self._timeout_result(
                            clean_url,
                            next_url,
                            retrieval_timestamp,
                            f"provider=page_fetch category=error: {redirect_safety.error}",
                            time.monotonic() - fetch_started,
                        )
                    red_safe, red_reason = redirect_safety.value
                    if not red_safe:
                        return {
                            "fetch_status": "BLOCKED",
                            "url": clean_url,
                            "final_url": next_url,
                            "title": "",
                            "meta_description": "",
                            "text": "",
                            "raw_html": "",
                            "content_type": "",
                            "retrieval_timestamp": retrieval_timestamp,
                            "error": f"Blocked unsafe redirect target: {red_reason}",
                        }
                    current_url = next_url
                    continue
                break
            else:
                return {
                    "fetch_status": "FAILED",
                    "url": clean_url,
                    "final_url": current_url,
                    "title": "",
                    "meta_description": "",
                    "text": "",
                    "raw_html": "",
                    "content_type": "",
                    "retrieval_timestamp": retrieval_timestamp,
                    "error": f"Exceeded max redirects ({self.max_redirects})",
                }

            if resp is None or resp.status_code != 200:
                code = resp.status_code if resp is not None else "NO_RESPONSE"
                if resp is not None:
                    resp.close()
                return {
                    "fetch_status": "FAILED",
                    "url": clean_url,
                    "final_url": current_url,
                    "title": "",
                    "meta_description": "",
                    "text": "",
                    "raw_html": "",
                    "content_type": "",
                    "retrieval_timestamp": retrieval_timestamp,
                    "error": f"HTTP {code}",
                }

            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype and not any(ctype.startswith(allowed) for allowed in _ALLOWED_CONTENT_TYPES):
                resp.close()
                return {
                    "fetch_status": "SKIPPED",
                    "url": clean_url,
                    "final_url": current_url,
                    "title": "",
                    "meta_description": "",
                    "text": "",
                    "raw_html": "",
                    "content_type": ctype,
                    "retrieval_timestamp": retrieval_timestamp,
                    "error": f"Unsupported Content-Type '{ctype}'",
                }

            content_len_hdr = resp.headers.get("Content-Length")
            if content_len_hdr and content_len_hdr.isdigit() and int(content_len_hdr) > self.max_bytes * 8:
                # Stream up to max_bytes even for moderate pages; abort only overtly massive payloads (>8x limit)
                resp.close()
                return {
                    "fetch_status": "SKIPPED",
                    "url": clean_url,
                    "final_url": current_url,
                    "title": "",
                    "meta_description": "",
                    "text": "",
                    "raw_html": "",
                    "content_type": ctype,
                    "retrieval_timestamp": retrieval_timestamp,
                    "error": "Declared response Content-Length exceeds safe limit",
                }

            encoding = resp.encoding or "utf-8"
            body_remaining = fetch_deadline - time.monotonic()
            if body_remaining <= 0:
                resp.close()
                return self._timeout_result(
                    clean_url,
                    current_url,
                    retrieval_timestamp,
                    f"provider=page_fetch category=timeout: body read exceeded {self.total_timeout:.2f}s total deadline",
                    time.monotonic() - fetch_started,
                )
            body_outcome = run_bounded(
                lambda: self._read_body(resp),
                body_remaining,
                name="page-fetch-body",
                on_timeout=resp.close,
            )
            try:
                if body_outcome.timed_out:
                    return self._timeout_result(
                        clean_url,
                        current_url,
                        retrieval_timestamp,
                        f"provider=page_fetch category=timeout: {body_outcome.error}",
                        time.monotonic() - fetch_started,
                    )
                if body_outcome.error is not None:
                    raise body_outcome.error
                raw_bytes = body_outcome.value or b""
            finally:
                resp.close()
            raw_html = raw_bytes.decode(encoding, errors="replace")

            if ctype == "text/plain":
                extracted = {
                    "title": "",
                    "meta_description": "",
                    "text": " ".join(raw_html.split())[:8000],
                }
            else:
                extracted = extract_readable_text(raw_html)

            result = {
                "fetch_status": "SUCCESS",
                "url": clean_url,
                "final_url": current_url,
                "title": extracted["title"],
                "meta_description": extracted["meta_description"],
                "text": extracted["text"],
                "site_name": extracted.get("site_name", ""),
                "org_name": extracted.get("org_name", ""),
                "legal_name": extracted.get("legal_name", ""),
                "org_url": extracted.get("org_url", ""),
                "schema_types": extracted.get("schema_types", []),
                "raw_html": raw_html,
                "content_type": ctype or "text/html",
                "retrieval_timestamp": retrieval_timestamp,
                "error": None,
                "fetch_duration_seconds": round(max(0.0, time.monotonic() - fetch_started), 3),
            }
            self._set_cache(clean_url, result)
            return result
        except Exception as e:
            err_msg = sanitize_log_text(str(e))
            logger.debug("SafeWebFetcher failed for %s: %s", clean_url, err_msg)
            return {
                "fetch_status": "FAILED",
                "url": clean_url,
                "final_url": current_url,
                "title": "",
                "meta_description": "",
                "text": "",
                "raw_html": "",
                "content_type": "",
                "retrieval_timestamp": retrieval_timestamp,
                "error": err_msg,
                "fetch_duration_seconds": round(max(0.0, time.monotonic() - fetch_started), 3),
            }

    def fetch_html(self, url: str) -> Optional[str]:
        """Backward-compatible wrapper returning raw HTML or None."""
        res = self.fetch_page(url)
        if res.get("fetch_status") == "SUCCESS" and res.get("raw_html"):
            return res["raw_html"]
        return None


def fetch_page_content(url: str, timeout: float = 6.0) -> Optional[str]:
    """
    Safely retrieve HTML content from a verified public webpage URL with SSRF protection,
    redirect validation, Content-Type checking, TLS verification, and byte caps.
    """
    fetcher = SafeWebFetcher(connect_timeout=min(3.5, timeout), read_timeout=timeout)
    return fetcher.fetch_html(url)
