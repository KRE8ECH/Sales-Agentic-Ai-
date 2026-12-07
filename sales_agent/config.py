import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict


def _load_local_env(force: bool = False) -> None:
    """Load key=value entries from project .env without overwriting existing environment variables."""
    if not force and "unittest" in sys.modules:
        return
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
                val = val[1:-1]
            os.environ.setdefault(key, val)
    except Exception:
        # Never crash module import if a local .env is unreadable
        pass


_load_local_env()

@dataclass
class SenderProfile:
    name: str = "My Name"
    role: str = "Founder"
    company: str = "My Company"
    product_name: str = "My Product"
    what_it_does: str = "Automates B2B sales research and crafts personalized multi-touch outreach."
    calendly_link: str = ""

@dataclass
class SequenceTouchRule:
    touch_number: int
    channel: str  # "email" or "linkedin"
    delay_days: int
    intent: str
    description: str

DEFAULT_SEQUENCE: List[SequenceTouchRule] = [
    SequenceTouchRule(
        touch_number=1,
        channel="email",
        delay_days=0,
        intent="Researched Observation & Relevance Hook",
        description="Reference a specific public event, product launch, hiring initiative, or company milestone to demonstrate genuine research and relevance."
    ),
    SequenceTouchRule(
        touch_number=2,
        channel="linkedin",
        delay_days=3,
        intent="Insight & Light Engagement",
        description="Share a tailored, high-value insight or observation relevant to their specific role and business challenges without being overly pushy."
    ),
    SequenceTouchRule(
        touch_number=3,
        channel="email",
        delay_days=7,
        intent="Social Proof & Case Study",
        description="Present a concrete case study or data point showing how a similar company achieved tangible ROI or overcame a common industry hurdle."
    ),
    SequenceTouchRule(
        touch_number=4,
        channel="email",
        delay_days=12,
        intent="Polite Breakup & Open Door",
        description="Respectfully acknowledge their busy schedule, leave value on the table, and offer a no-friction invitation to connect whenever timing is better."
    )
]

def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except Exception:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.5, float(os.getenv(name, str(default))))
    except Exception:
        return default


@dataclass
class AppConfig:
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "llama3")
    db_path: str = os.getenv("DB_PATH", "outreach_pipeline.db")
    max_search_results: int = field(default_factory=lambda: _env_int("MAX_SEARCH_RESULTS", 5))
    max_discovery_queries: int = field(default_factory=lambda: _env_int("MAX_DISCOVERY_QUERIES", 5))
    search_connect_timeout: float = field(default_factory=lambda: _env_float("SEARCH_CONNECT_TIMEOUT", 3.5))
    search_read_timeout: float = field(default_factory=lambda: _env_float("SEARCH_READ_TIMEOUT", 6.0))
    search_cache_ttl_seconds: int = field(default_factory=lambda: _env_int("SEARCH_CACHE_TTL_SECONDS", 300))
    page_fetch_connect_timeout: float = field(default_factory=lambda: _env_float("PAGE_FETCH_CONNECT_TIMEOUT", 3.5))
    page_fetch_read_timeout: float = field(default_factory=lambda: _env_float("PAGE_FETCH_READ_TIMEOUT", 6.0))
    page_fetch_max_bytes: int = field(default_factory=lambda: _env_int("PAGE_FETCH_MAX_BYTES", 250000))
    page_fetch_max_redirects: int = field(default_factory=lambda: _env_int("PAGE_FETCH_MAX_REDIRECTS", 3))
    ollama_request_timeout: float = field(default_factory=lambda: _env_float("OLLAMA_REQUEST_TIMEOUT", 18.0))
    ollama_cooldown_seconds: int = field(default_factory=lambda: _env_int("OLLAMA_COOLDOWN_SECONDS", 120))
    llm_provider: str = field(default_factory=lambda: (os.getenv("LLM_PROVIDER", "auto").strip().lower() or "auto"))
    freellmapi_base_url: str = field(default_factory=lambda: os.getenv("FREELLMAPI_BASE_URL", "http://127.0.0.1:31415/v1").strip().rstrip("/"))
    freellmapi_model: str = field(default_factory=lambda: os.getenv("FREELLMAPI_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free").strip())
    freellmapi_timeout: float = field(default_factory=lambda: _env_float("FREELLMAPI_TIMEOUT_SECONDS", 45.0))
    freellmapi_cooldown_seconds: int = field(default_factory=lambda: _env_int("FREELLMAPI_COOLDOWN_SECONDS", 60))
    sender: SenderProfile = field(default_factory=SenderProfile)
    sequence_rules: List[SequenceTouchRule] = field(default_factory=lambda: DEFAULT_SEQUENCE)

config = AppConfig()
