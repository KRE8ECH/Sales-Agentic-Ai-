import re
import functools
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from sales_agent.search.qualification_policy import combine_fit_scores

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:incorporated|inc|corporation|corp|llc|ltd|limited|plc|gmbh|llp|pvt\.?\s*ltd|s\.a\.|co)\.?$",
    re.IGNORECASE,
)

_STOPWORDS = {
    "that", "this", "with", "from", "your", "their", "about", "which", "where",
    "when", "what", "into", "over", "more", "most", "some", "such", "only",
    "very", "just", "also", "then", "than", "these", "those", "have", "has",
    "been", "being", "will", "would", "could", "should", "make", "helps",
    "help", "teams", "team", "work", "using", "used", "solution", "solutions",
    "platform", "system", "systems", "software", "tool", "tools", "service",
    "services", "company", "companies", "business", "businesses", "enterprise",
    "enterprises", "automated", "automates", "automate", "assistant", "powered",
    # Generic adjectives / filler words that cause false matches against unrelated companies
    "high", "low", "multi", "real", "time", "touch", "product", "products",
    "poor", "loss", "due", "frequent", "excess", "large", "small", "medium",
    "manual", "tracking", "records", "across", "through", "better", "faster",
    "reduce", "reducing", "improve", "improving", "increase", "increasing",
    "management", "operations", "process", "processes", "issue", "issues",
    "lack", "data", "cost", "costs", "ability", "enable", "enables",
}

_AGGREGATOR_DOMAINS = {
    "g2.com", "capterra.com", "getapp.com", "softwareadvice.com", "trustradius.com",
    "wikipedia.org", "en.wikipedia.org", "forbes.com", "linkedin.com", "reddit.com",
    "youtube.com", "medium.com", "quora.com", "builtin.com", "clutch.co", "goodfirms.co",
    "gartner.com", "forrester.com", "idc.com", "statista.com", "ibef.org",
    "mordorintelligence.com", "grandviewresearch.com", "fortunebusinessinsights.com",
    "marketsandmarkets.com", "imarcgroup.com", "precedenceresearch.com", "6wresearch.com",
    "f6s.com", "tracxn.com", "trustpilot.com", "india.gov.in", "censusindia.gov.in",
    "worldometers.info", "ndtv.com", "outlook.com", "salesforce.com/in",
    "google.com", "duckduckgo.com", "bing.com", "yahoo.com", "finance.yahoo.com",
    "bloomberg.com", "reuters.com", "techcrunch.com", "businessinsider.com", "cnbc.com",
    "wsj.com", "ft.com", "venturebeat.com", "zdnet.com", "wired.com", "github.com",
    "glassdoor.com", "indeed.com", "crunchbase.com", "zoominfo.com", "pitchbook.com",
    "prnewswire.com", "businesswire.com", "globenewswire.com",
    "news.google.com", "businessoutreach.in", "inventiva.co.in", "economictimes.indiatimes.com",
    "indiatimes.com", "timesofindia.indiatimes.com", "livemint.com", "business-standard.com",
    "rediff.com", "money.rediff.com", "moneycontrol.com", "financialexpress.com", "inc42.com",
    "yourstory.com", "entrackr.com", "entrepreneur.com", "tradingview.com", "dairybusinessmea.com",
    "propnewstime.com", "energetica-india.net", "analyticsinsight.net", "retail4growth.com",
    "indiaretailing.com", "hindustantimes.com", "freepressjournal.in", "reuters.com",
    # Job boards & recruitment aggregators (including country variants)
    "naukri.com", "monster.com", "foundit.in", "shine.com", "timesjobs.com",
    "internshala.com", "ambitionbox.com", "ziprecruiter.com", "simplyhired.com",
    "wellfound.com", "angel.co", "instahyre.com", "apna.co", "workindia.in",
    "jobsora.com", "jooble.org", "talent.com", "dice.com", "hired.com",
    "careerbuilder.com", "iimjobs.com", "hirist.com", "cutshort.io",
    # News publishers, trade media, content-marketing blogs and market-report portals
    "thehindu.com", "indianexpress.com", "deccanherald.com", "telegraphindia.com",
    "businesstoday.in", "zeebiz.com", "cnbctv18.com", "news18.com", "wionews.com",
    "firstpost.com", "scroll.in", "theprint.in", "theweek.in", "swarajyamag.com",
    "opindia.com", "oneindia.com", "jagranjosh.com", "thewire.in", "deccan-chronicle.com",
    "businessworld.in", "bwbusinessworld.com", "smefutures.com", "yourstory.media",
    "substack.com", "blogspot.com", "wordpress.com", "slideshare.net", "scribd.com",
    "issuu.com", "tumblr.com", "pinterest.com", "instagram.com", "facebook.com",
    "twitter.com", "x.com", "threads.net", "tiktok.com", "vimeo.com", "dailymotion.com",
    # Directories, B2B marketplaces, company-registry scrapers and data aggregators
    "indiamart.com", "tradeindia.com", "exportersindia.com", "justdial.com", "sulekha.com",
    "yellowpages.com", "yellowpages.co.in", "indianyellowpages.com", "owler.com", "lusha.com",
    "apollo.io", "dnb.com", "zaubacorp.com", "tofler.in", "instafinancials.com",
    "screener.in", "tickertape.in", "bseindia.com", "nseindia.com", "money.rediff.com",
    "ambitionbox.com", "comparably.com", "levels.fyi", "similarweb.com", "semrush.com",
    "ahrefs.com", "alexa.com", "builtin.com", "producthunt.com", "saasworthy.com",
    "softwaresuggest.com", "techjockey.com", "slashdot.org", "sourceforge.net",
}

_SOCIAL_HOSTS = (
    "linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
    "youtube.com", "reddit.com", "quora.com", "threads.net", "tiktok.com",
)

# Source types that may never SEED a new company identity. They remain usable as research
# evidence for a company that was identified from an acceptable company/official source.
IDENTITY_BLOCKED_SOURCE_TYPES = frozenset({
    "news", "market_report", "listicle", "directory", "job_board", "social", "aggregator",
    "product_page", "download_page", "reference",
})


_AGENCY_AND_PUBLICATION_TEXT_MARKERS = (
    "custom software development", "software development company", "software development agency",
    "web development agency", "mobile app development company", "dedicated development team",
    "hire dedicated developers", "it outsourcing", "outstaffing", "offshore development",
    "seo agency", "digital marketing agency", "performance marketing agency", "link building agency",
    "breaking news and analysis", "business news channel", "online trade publication",
    "user research platform", "market research platform", "recruit research participants",
    "paid surveys and user interviews",
)

_ARTICLE_URL_MARKERS = (
    "/article/", "/articles/", "/news/", "/blog/", "/insights/", "/guide/", "/guides/",
    "/magazine/", "/story/", "/stories/", "/market/", "/markets/", "/opinion/", "/editorial/",
    "/press-release/", "/updates/", "/tag/", "/tags/", "/topic/", "/topics/", "/viewpoints/",
)

_COUNTRY_CITY_AND_LOCALE_MARKERS: Dict[str, Tuple[str, ...]] = {
    "india": (
        "mumbai", "delhi", "new delhi", "bengaluru", "bangalore", "hyderabad", "chennai",
        "kolkata", "pune", "ahmedabad", "surat", "jaipur", "lucknow", "kanpur", "nagpur",
        "indore", "bhopal", "kochi", "cochin", "coimbatore", "kozhikode", "goa", "gurugram",
        "gurgaon", "noida", "faridabad", "chandigarh", "ludhiana", "vadodara", "nashik",
        "rajkot", "guwahati", "bhubaneswar", "patna", "maharashtra", "karnataka",
        "tamil nadu", "telangana", "gujarat", "rajasthan", "kerala", "uttar pradesh",
        "haryana", "pan-india", "pan india", "crore", "lakh",
    ),
    "united states": ("san francisco", "new york", "chicago", "austin", "seattle", "boston", "california", "texas", "florida"),
    "united kingdom": ("london", "manchester", "birmingham", "edinburgh"),
    "germany": ("berlin", "munich", "hamburg", "frankfurt"),
    "canada": ("toronto", "vancouver", "montreal", "ontario"),
    "australia": ("sydney", "melbourne", "brisbane", "perth"),
}

_GEO_COUNTRY_SIGNATURES: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "india": ((".in", ".co.in", "india"), ("bangladesh", ".bd", "bd.com", "pakistan", ".pk", "new zealand", ".co.nz", ".uk", ".co.uk", ".de", ".au")),
    "united states": ((".us", ".com", "usa", "united states"), (".co.in", ".in", ".co.uk", ".de", ".bd")),
    "germany": ((".de", "germany", "gmbh"), (".co.in", ".in", ".bd", ".co.uk")),
    "united kingdom": ((".uk", ".co.uk", "united kingdom"), (".co.in", ".in", ".de", ".bd")),
    "canada": ((".ca", "canada"), (".co.in", ".in", ".co.uk", ".de", ".bd")),
    "australia": ((".au", ".com.au", "australia"), (".co.in", ".in", ".co.uk", ".de", ".bd")),
    "singapore": ((".sg", ".com.sg", "singapore"), (".co.in", ".in", ".co.uk", ".de", ".bd")),
}

_PUBLICATION_NAME_WORDS = (
    "journal", "tribune", "gazette", "herald", "chronicle", "telegraph",
    "magazine", "digest", "observer", "tv18", "newswire", "daily",
)

_QA_FORUM_DOMAINS = {
    "zhihu.com", "zhidao.baidu.com", "tieba.baidu.com", "baidu.com",
    "quora.com", "stackexchange.com", "stackoverflow.com", "superuser.com",
    "serverfault.com", "askubuntu.com", "reddit.com", "answers.com",
    "chegg.com", "coursehero.com", "experts-exchange.com", "brainly.com", "brainly.in",
}


_AGGREGATOR_DOMAINS.update(['123helpme.com', 'academia.edu', 'adweek.com', 'alibaba.com', 'answers.com', 'askubuntu.com', 'baidu.com', 'bartleby.com', 'brainly.com', 'brainly.in', 'britannica.com', 'byjus.com', 'cambridge.org', 'chegg.com', 'cio.com', 'collinsdictionary.com', 'computerworld.com', 'coursehero.com', 'coursera.org', 'cram.com', 'dictionary.com', 'experts-exchange.com', 'franchiseindia.com', 'franchiseindia.in', 'geeksforgeeks.org', 'globalsources.com', 'gradesfixer.com', 'indianrealtynews.com', 'indianretailer.com', 'indiaretailbiz.com', 'indiaretailjobs.com', 'infoworld.com', 'investopedia.com', 'ivypanda.com', 'logisticsmgmt.com', 'martech.org', 'merriam-webster.com', 'moz.com', 'ndtvprofit.com', 'ondc.org', 'researchgate.net', 'retailbiz.com', 'retaildive.com', 'searchenginejournal.com', 'searchengineland.com', 'serverfault.com', 'siliconindia.com', 'stackexchange.com', 'stackoverflow.com', 'studocu.com', 'superuser.com', 'supplychainbrain.com', 'supplychaindive.com', 'techrepublic.com', 'thehindubusinessline.com', 'thesaurus.com', 'tieba.baidu.com', 'tracxn.co', 'tradewheel.com', 'udemy.com', 'ukessays.co.uk', 'ukessays.com', 'vccircle.com', 'vedantu.com', 'wiktionary.org', 'zhidao.baidu.com', 'zhihu.com'])


def classify_source_type(url: str, title: str = "", snippet: str = "") -> str:
    """
    Classify a search result/page before fetching it.

    Returns one of: 'company_site', 'news', 'blog', 'listicle', 'directory',
    'market_report', 'job_board', 'social', 'aggregator', 'unknown'.

    Classification is host-first: a `/news` path on a company's own domain is a company
    page, while the same path on a publisher host is news. This prevents publishers and
    content-marketing sites from becoming prospects merely because their pages carry
    Organization schema.
    """
    raw = (url or "").strip()
    if not raw:
        return "unknown"
    if is_job_board_or_directory_url(raw, title, snippet):
        return "job_board"
    dom = normalize_domain(raw)
    if not dom:
        return "unknown"
    low_url = raw.lower()
    if any(dom == h or dom.endswith("." + h) for h in _SOCIAL_HOSTS):
        return "social"

    # Reference / publisher / dictionary hosts are never company identities.
    if is_reference_host(dom):
        return "reference"

    # Product and download pages describe a product, not a B2B company identity.
    path_low = urlparse(raw).path.lower()
    path_parts = [p for p in path_low.split("/") if p]
    if any(part in ("download", "downloads") for part in path_parts):
        return "download_page"
    if any(part in ("product", "products", "app", "apps") for part in path_parts):
        return "product_page"

    if is_aggregator_domain(dom):
        if any(m in low_url for m in ("/blog/", "/blogs/", "/insights/")):
            return "blog"
        if any(m in low_url for m in ("/top-10", "/top-20", "/top-50", "/best-", "/list-of-", "/rankings/")):
            return "listicle"
        if any(m in low_url for m in ("/directory", "/b2b-suppliers", "/suppliers/", "/business-directory")):
            return "directory"
        if any(m in low_url for m in ("/market-report", "/market-size", "/industry-report", "/research/", "/reports/")):
            return "market_report"
        if any(m in low_url for m in ("/news", "/article", "/story", "/business/", "/markets/", "/economy/", "/companies/")):
            return "news"
        return "aggregator"

    if is_market_report_or_directory_page(raw, title, snippet):
        return "market_report"
    if any(m in low_url for m in ("/top-10", "/top-20", "/best-", "/list-of-", "/-companies", "/rankings/")):
        return "listicle"
    if any(m in low_url for m in ("/blog/", "/blogs/", "/insights/")):
        return "blog"
    return "company_site"


def is_market_report_or_directory_page(url: str, title: str = "", corpus: str = "") -> bool:
    """Detect industry reports, trade portals, encyclopedias, academic pages, and Top-N listicles."""
    u_low = (url or "").lower()
    t_low = (title or "").lower()
    c_low = (corpus or "").lower()[:600]
    if any(p in u_low for p in (
        "/industry/", "/market-report", "/market-size", "/market-takeaways", "/top-10-",
        "-companies-in-", "/companies-in-", "/companies-of-", "/best-", "/wiki/", "/trends/",
        "/rankings/", "/list-of-", "/dictionary/", "/definition/", "/franchise", "/franchises/",
        "/distributor-directory", "/directory/", "/dealers/", ".gov.in", ".gov/",
        ".ac.in", ".edu.in", ".edu/", "/knowledge-hub/", "/courses/", "/course/", "/syllabus/",
        "/essays/", "/essay/", "/dissertation", "/thesis/", "/marketing-essay",
        "/tag/", "/tags/", "/topic/", "/topics/", "/viewpoints/",
    )):
        return True
    if re.search(r"\b(?:top\s+\d+|\d+\s+top|best\s+\d+|\d+\s+best)\b", t_low):
        return True
    if any(m in t_low for m in (
        "top 10 ", "top 20 ", "top 50 ", "top 100 ", "top warehousing", "top warehouse companies",
        "industry in india", "market size", "meaning, types", "what is ", "definition, examples",
        "outlook", "list of ", "companies in india", "best companies", "complete list",
        "franchise opportunities", "franchise portal", "franchise directory",
        "business opportunities", "distributor directory", "ways to ", "design your ",
        "marketing essay", "essays", "dissertation", "modes reshaping",
    )):
        return True
    if any(p in c_low for p in (
        "franchise opportunities", "start a franchise", "find distributors",
        "distributor directory", "b2b marketplace portal",
    )):
        return True
    return False


_JOB_BOARD_HOST_BRANDS = (
    "indeed.", "glassdoor.", "naukri.", "foundit.", "monster.", "shine.com",
    "timesjobs.com", "ziprecruiter.", "simplyhired.", "wellfound.com", "instahyre.com",
    "ambitionbox.com", "internshala.com", "careerbuilder.", "dice.com", "jooble.",
    "talent.com", "iimjobs.com", "hirist.com", "cutshort.io", "apna.co", "workindia.in",
)


_REFERENCE_HOST_MARKERS = (
    "dictionary", "encyclopedia", "thesaurus", "wikipedia", "wiktionary",
    "britannica", "merriam", "collins", "oxford", "cambridge", "reference",
)


def _is_product_or_download_url(url: str) -> bool:
    """True when a URL points at a product/download/app page rather than a company identity."""
    raw = (url or "").strip()
    if not raw:
        return False
    try:
        path = urlparse(raw).path.lower()
    except Exception:
        return False
    parts = [p for p in path.split("/") if p]
    if any(part in ("download", "downloads", "product", "products", "app", "apps") for part in parts):
        return True
    if any(tok in path for tok in ("/download", "/product", "/app")):
        return True
    return False


def is_reference_host(url_or_domain: str) -> bool:
    """Return True for dictionaries, encyclopedias and other reference/publisher hosts."""
    raw = (url_or_domain or "").strip()
    if not raw:
        return False
    dom = raw.lower()
    if "://" in dom:
        try:
            dom = urlparse(dom).netloc.lower()
        except Exception:
            dom = ""
    if dom.startswith("www."):
        dom = dom[4:]
    dom = dom.rstrip(".")
    if not dom:
        return False
    if any(marker in dom for marker in _REFERENCE_HOST_MARKERS):
        return True
    return False


def is_aggregator_domain(url_or_domain: str) -> bool:
    """Return True if host is a social network, media site, review portal, or job board."""
    raw = (url_or_domain or "").strip()
    if not raw:
        return False
    dom = raw.lower()
    if "://" in dom:
        try:
            dom = urlparse(dom).netloc.lower()
        except Exception:
            dom = ""
    if dom.startswith("www."):
        dom = dom[4:]
    # A fully-qualified host may carry a trailing root dot ("example.com."); strip it before
    # any suffix comparison so aggregator detection cannot be evaded that way.
    dom = dom.rstrip(".")
    if not dom:
        return False
    if dom in _AGGREGATOR_DOMAINS or any(dom.endswith("." + agg) for agg in _AGGREGATOR_DOMAINS):
        return True
    if any(dom.startswith(b) or f".{b}" in dom for b in _JOB_BOARD_HOST_BRANDS):
        return True
    if is_reference_host(url_or_domain):
        return True
    return False


def is_individual_linkedin_profile_url(url: str) -> bool:
    """Return True ONLY for an individual member's LinkedIn profile (/in/...), never job listings."""
    u = (url or "").strip()
    if not u:
        return False
    try:
        parsed = urlparse(u)
        host = parsed.netloc.lower()
        path = (parsed.path or "").lower()
    except Exception:
        return False
    if not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return False
    if "/jobs" in path:
        return False
    return bool(re.match(r"^/in/[a-z0-9\-_%]{2,}/?$", path))


def is_job_board_or_directory_url(url: str, title: str = "", snippet: str = "") -> bool:
    """
    Detect generic job-search portals, career/vacancy listings, interview guides, and directories
    that must NEVER seed company candidates or verify individual decision-makers.
    Allows individual LinkedIn profile URLs (/in/...) and legitimate company news/leadership pages.
    """
    u = (url or "").strip()
    if not u:
        return False
    if is_individual_linkedin_profile_url(u):
        return False
    try:
        parsed = urlparse(u)
        host = parsed.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        path = (parsed.path or "").lower()
    except Exception:
        return False

    # Any LinkedIn URL other than /in/ or specific company about page — specifically /jobs, /salary, /learning
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        if any(seg in path for seg in ("/jobs", "/job/", "/salary", "/salaries", "/learning", "/posts/")):
            return True
        # Country subdomain linkedin job hubs e.g. in.linkedin.com without /in/ or /company/
        if not path.startswith("/in/") and not re.match(r"^/company/[a-z0-9\-_%]+/?$", path):
            return True

    if any(host.startswith(b) or f".{b}" in host for b in _JOB_BOARD_HOST_BRANDS):
        return True

    job_path_markers = (
        "/jobs/", "/jobs-", "/job/", "/job-", "/careers", "/career/",
        "/vacancies", "/openings", "/recruitment", "/hiring/",
        "/interview-guide", "/interview-questions", "/salaries",
    )
    if path.rstrip("/") == "/jobs" or any(m in path for m in job_path_markers):
        return True

    combined = f"{title or ''} {snippet or ''}".lower()
    job_listing_markers = (
        r"\b(?:manager\s+operations|ecommerce\s+experience|career\s+opening|job\s+opening|vacancy|hiring\s+now|apply\s+now|experience\s*\d*\+?\s*years?)\b"
    )
    if re.search(job_listing_markers, combined):
        return True
    if (host == "linkedin.com" or host.endswith(".linkedin.com") or "/jobs" in path) and re.search(
        r"\b(?:\d+\+?\s+.*\bjobs\b|\bjob\s+openings\b|\bapply\s+now\b)\b",
        combined,
    ):
        return True

    return False


_RECRUITMENT_PROVIDER_NAME_MARKERS = (
    "personnel search", "executive search", "staffing", "recruitment",
    "headhunt", "placement services", "manpower", "talent acquisition agency",
    "job portal", "careers portal", "naukri", "indeed", "glassdoor",
)

_RECRUITMENT_PROVIDER_TEXT_MARKERS = (
    "executive search firm", "executive search and selection", "recruitment agency",
    "staffing agency", "staffing and recruiting", "placement agency",
    "manpower consultancy", "headhunting firm", "job portal", "recruitment consultancy",
    "talent search firm", "hr consultancy providing recruitment",
)


def is_irrelevant_service_provider(
    company_name: str,
    overview_or_corpus: str = "",
    product_profile: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """
    Reject recruitment/staffing agencies, job portals, IT outsourcing/software agencies,
    and media publications dynamically unless the saved product profile explicitly targets them.
    """
    prof = product_profile or {}
    target_corpus = " ".join(
        [
            " ".join(prof.get("explicit_industries") or prof.get("target_industries") or []),
            str(prof.get("product_category") or ""),
            str(prof.get("what_it_does") or ""),
            str(prof.get("ideal_customer_profile") or ""),
        ]
    ).lower()

    name_low = (company_name or "").strip().lower()
    corpus_low = (overview_or_corpus or "").strip().lower()

    hr_target_tokens = {
        "staffing", "recruiting", "recruitment", "talent acquisition",
        "executive search", "manpower", "human resources", "hr tech",
    }
    if not any(tok in target_corpus for tok in hr_target_tokens):
        for marker in _RECRUITMENT_PROVIDER_NAME_MARKERS:
            if marker in name_low:
                return f"Irrelevant service provider filtered ('{company_name}' appears to be a staffing/recruitment agency)."

        for marker in _RECRUITMENT_PROVIDER_TEXT_MARKERS:
            if marker in corpus_low:
                return f"Irrelevant service provider filtered (evidence identifies '{company_name}' as '{marker}')."

    agency_or_media_targets = {
        "software development", "it outsourcing", "it services", "consulting",
        "marketing agency", "advertising", "media", "publishing", "market research",
        "agency", "saas", "software",
    }
    if prof.get("explicit_industries") and not any(tok in target_corpus for tok in agency_or_media_targets):
        if any(pub in name_low for pub in _PUBLICATION_NAME_WORDS):
            return f"Irrelevant publication filtered ('{company_name}' appears to be a media/news publication)."
        for marker in _AGENCY_AND_PUBLICATION_TEXT_MARKERS:
            if marker in corpus_low:
                return f"Irrelevant service provider filtered (evidence identifies '{company_name}' as '{marker}')."

    # Academic / training / essay portals (e.g. IIT Knowledge Hub / UKEssays) when education is not targeted
    edu_target_tokens = {"education", "edtech", "university", "college", "training", "school", "academic"}
    if not any(tok in target_corpus for tok in edu_target_tokens):
        if (
            any(dom_sfx in corpus_low for dom_sfx in (".ac.in", ".edu.in", "/knowledge-hub/", "/essays/", "/essay/", "ukessays"))
            or any(
                edu_tok in name_low
                for edu_tok in ("iit ", "iitk", "university", "institute of technology", "academy", "college", "eicta", "essay", "ukessays")
            )
        ):
            return f"Excluded academic/essay institution '{company_name}' (not a commercial buyer)."

    return None

_MEDIA_AND_GENERIC_NAMES = {
    "techcrunch", "forbes", "bloomberg", "reuters", "cnbc", "wsj", "wall street journal",
    "financial times", "business insider", "venturebeat", "zdnet", "wired",
    "wikipedia", "linkedin", "youtube", "reddit", "quora", "medium", "github",
    "g2", "capterra", "trustradius", "getapp", "softwareadvice", "clutch", "gartner",
    "forrester", "idc", "glassdoor", "indeed", "crunchbase", "zoominfo", "pitchbook",
    "pr newswire", "business wire", "businesswire", "globenewswire", "yahoo finance",
    "overview", "pricing", "features", "about us", "contact us", "privacy policy",
    "terms of service", "terms of use", "cookie policy", "case study", "case studies",
    "whitepaper", "blog", "newsroom", "careers", "solutions", "platform", "products",
    "industry report", "market report", "market research", "comparison", "alternatives",
    "review", "reviews", "login", "sign up", "get started", "dashboard", "home",
    "official website", "learn more", "read more", "artificial intelligence",
    "machine learning", "cloud computing", "digital transformation", "cybersecurity",
    "enterprise software", "healthcare technology", "human resources", "supply chain",
    "revenue operations", "sales automation", "python", "javascript", "typescript",
    "kubernetes", "docker", "tensorflow", "pytorch", "postgresql", "mongodb",
    "chatgpt", "saas", "crm", "erp", "hipaa", "gdpr", "soc 2", "iso 27001", "api",
    "duckduckgo", "bing", "google search",
}

_NON_COMPANY_STARTERS = (
    "best ", "top ", "how ", "why ", "what ", "when ", "where ", "who ",
    "guide ", "list of ", "leading ", "free ", "open source", "compare ",
    "get ", "find ", "learn ", "read ", "watch ", "download ", "click ",
    "understanding ", "introducing ", "announcing ", "welcome to ",
    "the ", "a ", "an ", "new ", "our ", "your ",
)

_NON_COMPANY_SINGLE_WORDS = {
    "today", "yesterday", "tomorrow", "recently", "meanwhile", "however", "furthermore",
    "moreover", "therefore", "many", "several", "most", "some", "these", "those",
    "another", "every", "each", "report", "study", "survey", "research", "analysis",
    "company", "companies", "enterprise", "enterprises", "business", "businesses",
    "organization", "organizations", "team", "teams", "user", "users", "customer",
    "customers", "client", "clients", "market", "markets", "growth", "revenue",
    "technology", "industry", "software", "hardware", "service", "services",
    "solution", "solutions", "partner", "partners", "healthcare", "fintech",
    "cloud", "digital", "global", "modern", "future", "inside", "around", "about",
    "read", "see", "learn", "more", "home", "page", "article", "news", "press",
}

_MEDIA_AND_GENERIC_NAMES.update(['adweek', 'alibaba', 'britannica', 'business opportunities', 'business standard', 'cnbctv18', 'coursera', 'dictionary', 'economic times', 'entrackr', 'exportersindia', 'financial express', 'franchise india', 'geeksforgeeks', 'history', 'history stack', 'inc42', 'indiamart', 'indianretailer', 'inventory management software', 'justdial', 'livemint', 'merriam webster', 'merriam-webster', 'ondc', 'online inventory', 'open network', 'politics', 'retail dive', 'search engine journal', 'search engine land', 'siliconindia', 'stackexchange', 'stackoverflow', 'supply chain dive', 'thesaurus', 'times of india', 'tradeindia', 'tradewheel', 'udemy', 'vccircle', 'wiktionary', 'yourstory'])

_NON_COMPANY_STARTERS += tuple(['automate ', 'boost ', 'build ', 'discover ', 'explore ', 'grow ', 'improve ', 'manage ', 'modernize ', 'optimize ', 'reduce ', 'scale ', 'streamline ', 'transform ', 'unlock ', 'upgrade '])  # local regression additions

_NON_COMPANY_SINGLE_WORDS.update(['apac', 'asia', 'australia', 'bangalore', 'bengaluru', 'canada', 'chennai', 'china', 'delhi', 'emea', 'europe', 'france', 'germany', 'history', 'hyderabad', 'india', 'indian', 'japan', 'kolkata', 'latam', 'mumbai', 'politics', 'pune', 'singapore', 'stackexchange', 'stackoverflow', 'uk', 'usa'])

_PERSON_TITLE_PREFIXES = (
    "ceo ", "cto ", "cfo ", "coo ", "ciso ", "cio ", "vp ", "president ",
    "founder ", "director ", "head of ", "dr ", "mr ", "ms ", "mrs ", "by ",
)

_DOMAIN_TAXONOMY: List[Dict[str, Any]] = [
    {
        "triggers": {"dental", "dentist", "dso", "clinic", "patient", "ehr", "hipaa", "healthcare", "medical", "hospital", "pharmacy", "telehealth"},
        "category": "Healthcare & Clinical Operations Software",
        "industries": ["Healthcare", "Dental Group Practices", "DSOs", "Outpatient Clinics"],
        "icp": "Practice Administrators, VP Clinical Operations, CIO / IT Directors at provider groups",
        "size": "Multi-location clinics, DSOs, and regional healthcare networks",
        "use_cases": ["patient scheduling automation", "practice workflow management", "clinical billing and compliance"],
        "role_hints": ["practice operations", "clinical systems", "healthcare IT"],
    },
    {
        "triggers": {"security", "cybersecurity", "cyber", "soc2", "compliance", "vulnerability", "siem", "iam", "zero trust", "endpoint", "ciso", "gdpr", "audit", "pentest"},
        "category": "Cybersecurity & Compliance Automation",
        "industries": ["Enterprise SaaS", "Fintech", "Financial Services", "Healthcare Technology"],
        "icp": "CISOs, VP of Security, Head of Compliance, Cloud Security Architects",
        "size": "Mid-market and enterprise regulated technology organizations",
        "use_cases": ["continuous compliance monitoring", "cloud security posture", "threat and vulnerability remediation"],
        "role_hints": ["CISO", "security engineering", "GRC compliance"],
    },
    {
        "triggers": {"testing", "regression", "qa", "devops", "microservices", "ci/cd", "kubernetes", "observability", "monitoring", "deployment", "sdk", "api", "developer"},
        "category": "Developer Tools & Engineering Automation",
        "industries": ["SaaS", "Cloud Infrastructure", "Fintech Engineering", "Enterprise Software"],
        "icp": "VP of Engineering, CTO, Head of QA, Platform Engineering Leads",
        "size": "Engineering-led software companies and enterprise digital product teams",
        "use_cases": ["automated QA regression testing", "CI/CD release velocity", "microservices reliability"],
        "role_hints": ["VP Engineering", "QA automation", "platform engineering"],
    },
    {
        "triggers": {"fleet", "logistics", "supply chain", "warehouse", "freight", "cold chain", "shipment", "delivery", "inventory", "manufacturing", "procurement"},
        "category": "Supply Chain, Fleet & Operations Software",
        "industries": ["Logistics & Freight", "Supply Chain", "Cold-Chain Distribution", "Manufacturing"],
        "icp": "VP of Supply Chain, Fleet Operations Director, COO, Logistics Managers",
        "size": "Multi-region fleet operators, 3PL providers, and manufacturers",
        "use_cases": ["fleet telemetry monitoring", "warehouse inventory tracking", "dispatch and SLA optimization"],
        "role_hints": ["supply chain", "fleet operations", "logistics manager"],
    },
    {
        "triggers": {"payment", "payments", "billing", "invoice", "treasury", "fintech", "underwriting", "fraud", "accounting", "payroll", "expense", "checkout"},
        "category": "Fintech & Financial Operations Software",
        "industries": ["Fintech", "E-commerce Marketplaces", "B2B SaaS", "Financial Services"],
        "icp": "CFO, VP Finance, Head of Payments, Revenue Controller",
        "size": "High-volume digital merchants, marketplaces, and growing B2B companies",
        "use_cases": ["automated billing reconciliation", "payment fraud prevention", "treasury workflow automation"],
        "role_hints": ["VP Finance", "payments operations", "revenue accounting"],
    },
    {
        "triggers": {"recruiting", "hiring", "talent", "onboarding", "people ops", "workforce", "hr", "human resources", "payroll"},
        "category": "HR & Talent Operations Software",
        "industries": ["Technology", "IT Services & Consulting", "Healthcare", "Retail & Logistics"],
        "icp": "Chief People Officer, VP HR, Head of Talent Acquisition",
        "size": "Mid-market and enterprise employers actively scaling distributed teams",
        "use_cases": ["candidate pipeline automation", "employee onboarding workflows", "workforce planning"],
        "role_hints": ["talent acquisition", "human resources", "people operations"],
    },
    {
        "triggers": {"outreach", "sales", "crm", "lead", "prospect", "pipeline", "revops", "sdr", "outbound", "gtm", "account"},
        "category": "Sales, Revenue & GTM Automation",
        "industries": ["B2B SaaS", "Enterprise Cloud", "IT Consulting", "Developer Platforms"],
        "icp": "VP Sales, Head of Revenue Operations, Enterprise SDR Leaders",
        "size": "B2B software and services teams with dedicated outbound sales pipelines",
        "use_cases": ["account research automation", "multi-touch outbound sequencing", "pipeline conversion workflows"],
        "role_hints": ["revenue operations", "sales development", "enterprise GTM"],
    },
]

_BUYING_SIGNAL_CATEGORIES: List[Tuple[str, Tuple[str, ...]]] = [
    ("expansion", ("expand", "expansion", "opened", "new office", "new clinic", "new market", "acquir", "acquisition", "merge")),
    ("hiring", ("hiring", "recruit", "job opening", "scaling team", "appointed", "named chief", "new vp", "head of")),
    ("funding", ("raised", "series a", "series b", "series c", "series d", "funding", "secured investment", "strategic investment", "venture capital", "revenue growth", "record revenue")),
    ("tech_adoption", ("launch", "launched", "deploy", "deployed", "migrat", "moderniz", "adopt", "adopting", "partner", "rolling out", "rollout", "ai platform")),
    ("operational_need", ("challenge", "bottleneck", "compliance", "audit", "manual", "friction", "backlog", "turnover", "scale", "scaling", "latency")),
]


def normalize_domain(url_or_domain: str) -> str:
    """Normalize a URL or domain string to lowercase bare domain (no www.)."""
    raw = (url_or_domain or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        netloc = urlparse(raw).netloc.lower()
    else:
        netloc = raw.split("/")[0]
    netloc = netloc.split(":")[0]
    # Trailing root dots are valid in fully-qualified hosts and must not defeat host
    # comparisons (alias ownership, aggregator detection). Ports/schemes/www/subdomains
    # are otherwise preserved as before.
    netloc = netloc.rstrip(".")
    if netloc.startswith("www."):
        netloc = netloc[4:].rstrip(".")
    return netloc


def normalize_company_name(name: str) -> str:
    """Produce canonical comparison key for a company name."""
    if not name:
        return ""
    clean = re.sub(r"^\s*(?:\d+[\.\)]\s*|[•\-\*]\s*)", "", name.strip())
    clean = _LEGAL_SUFFIX_RE.sub("", clean).strip(" ,.-|:")
    clean = re.sub(r"\s+", " ", clean).lower()
    return clean


def clean_company_display_name(name: str) -> str:
    """Clean minor punctuation artifacts from an extracted company candidate."""
    if not name:
        return ""
    clean = re.sub(r"^\s*(?:\d+[\.\)]\s*|[•\-\*]\s*)", "", name.strip())
    clean = re.sub(r"^(?:company|organization|firm|brand)\s*:\s*", "", clean, flags=re.IGNORECASE)
    return " ".join(clean.split()).strip(" ,:;-–—|\"'")


_STRICT_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:Inc|Incorporated|Corp|Corporation|LLC|Ltd|Limited|LLP|Pvt|GmbH|PLC|Holdings|Enterprises|Industries|Co)\b\.?$"
)

_NON_BRAND_DESCRIPTOR_WORDS = {
    "store", "shop", "dashboard", "checklist", "checklists", "metric", "metrics",
    "kpi", "kpis", "pending", "action", "actions", "expense", "expenses",
    "module", "modules", "feature", "features", "status", "tracker", "analytics",
    "insights", "excellence", "workflow", "workflows", "health", "stock",
    "inventory", "order", "orders", "cart", "checkout", "storefront", "retail",
    "ecommerce", "wholesale", "distribution", "supply", "chain", "warehouse",
    "procurement", "operations", "logistics", "software", "platform", "system",
    "systems", "solution", "solutions", "service", "services", "patient",
    "medical", "clinical", "care", "digital", "modern", "smart", "unified",
    "cloud", "data", "global", "national", "regional", "zonal", "central",
    "primary", "secondary", "tertiary", "management", "control", "manager",
    "director", "head", "officer", "team", "tool", "tools", "app", "guide",
    "review", "reviews", "overview", "article", "report", "trends", "best",
    "top", "new", "your", "our", "free", "multi", "automated", "ai", "goods",
}


_NON_BRAND_DESCRIPTOR_WORDS.update(['accounting', 'advanced', 'automate', 'autonomous', 'barcode', 'billing', 'brands', 'clinic', 'clinics', 'companies', 'complete', 'crm', 'dental', 'easy', 'erp', 'factories', 'factory', 'forecasting', 'franchise', 'franchises', 'growth', 'hospital', 'hospitals', 'hr', 'integrated', 'manufacturing', 'merchants', 'multichannel', 'offline', 'omnichannel', 'online', 'open', 'payroll', 'pharmacies', 'pharmacy', 'pos', 'providers', 'realtime', 'replenishment', 'rfid', 'scheduling', 'sellers', 'simple', 'suppliers', 'total', 'tracking', 'upgrade', 'vendors', 'wms'])


def _clean_phrase_truncation(text: str, max_len: int = 90) -> str:
    """Truncate text cleanly at a word boundary and strip dangling commas, punctuation, or conjunctions."""
    raw = " ".join((text or "").split()).strip()
    if not raw:
        return ""
    if len(raw) <= max_len:
        return raw.rstrip(" ,;:-|")
    cut = raw[:max_len].rsplit(" ", 1)[0]
    if len(cut) < 20:
        cut = raw[:max_len]
    cut = cut.rstrip(" ,;:-|")
    dangling = {"and", "or", "the", "a", "an", "for", "of", "with", "to", "in", "on", "by", "as"}
    tokens = cut.split()
    while len(tokens) > 3 and tokens[-1].lower().strip(".,;:-") in dangling:
        tokens.pop()
    return " ".join(tokens).rstrip(" ,;:-|")


# Explicitly verified brand/legal-name <-> official-domain relationships that name-to-host
# matching cannot derive (rebrands, parent companies, abbreviated legal names).
#
# This is a CURATED, exact-match allowlist: keys are alias names, values are the exact
# registrable hosts that the company verifiably owns. It deliberately supports no substring,
# fuzzy or suffix matching, so it cannot widen ownership for unrelated companies. Add an entry
# only when the relationship is documented by a trustworthy source.
VERIFIED_COMPANY_DOMAIN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "dmart": ("avenuesupermarts.com",),
    "d mart": ("avenuesupermarts.com",),
    "avenue supermarts": ("avenuesupermarts.com",),
    "zomato": ("eternal.com", "zomato.com"),
    "eternal": ("eternal.com",),
    "procter and gamble": ("pg.com", "us.pg.com", "pg.co.in", "in.pg.com"),
    "p and g": ("pg.com", "us.pg.com", "pg.co.in", "in.pg.com"),
    "alphabet": ("abc.xyz",),
    "google": ("google.com", "about.google"),
    "meta": ("meta.com", "about.fb.com"),
    "facebook": ("facebook.com", "meta.com"),
    "hindustan unilever": ("hul.co.in",),
}

_ALIAS_STRIP_TOKENS = {
    "inc", "incorporated", "corp", "corporation", "llc", "ltd", "limited", "plc",
    "gmbh", "llp", "co", "pvt", "private", "group", "holdings", "enterprises",
    "industries", "company", "the",
}


def _alias_lookup_key(name: str) -> str:
    """Normalize a company name into the exact key space used by the alias allowlist."""
    low = (name or "").lower().replace("&", " and ")
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", low).split() if w]
    stripped = [w for w in words if w not in _ALIAS_STRIP_TOKENS]
    return " ".join(stripped or words)


def register_company_domain_alias(company_name: str, domains: List[str]) -> None:
    """Configure a verified name -> owned-domain relationship (exact hosts only)."""
    key = _alias_lookup_key(company_name)
    hosts = tuple(dict.fromkeys(normalize_domain(d) for d in (domains or []) if normalize_domain(d)))
    if key and hosts:
        VERIFIED_COMPANY_DOMAIN_ALIASES[key] = hosts


def _verified_alias_domains(company_name: str) -> Tuple[str, ...]:
    """Return the verified owned domains configured for this company name (may be empty)."""
    key = _alias_lookup_key(company_name)
    if not key:
        return ()
    return VERIFIED_COMPANY_DOMAIN_ALIASES.get(key, ())


def _domain_matches_company(company_name: str, domain: str) -> bool:
    """Return True if an official domain genuinely corresponds to the named company."""
    dom = normalize_domain(domain)
    if not dom or is_aggregator_domain(dom):
        return False
    # Verified brand/parent-domain relationship: exact host equality only.
    if dom in _verified_alias_domains(company_name):
        return True
    comp_clean = re.sub(r"[^a-z0-9]", "", (company_name or "").lower())
    raw_words = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in (company_name or "").split()]
    suffix_skip = {
        "inc", "incorporated", "corp", "corporation", "llc", "ltd", "limited",
        "plc", "gmbh", "llp", "co", "pvt", "group", "holdings", "enterprises",
        "industries", "company", "technologies", "technology", "solutions", "services",
    }
    core_words = [w for w in raw_words if w and w not in suffix_skip] or [w for w in raw_words if w]
    host_base = re.sub(r"[^a-z0-9]", "", dom.split(".")[0])
    if not host_base or not core_words:
        return False
    if comp_clean and (comp_clean in host_base or (len(host_base) >= 4 and host_base in comp_clean)):
        return True
    core_slug = "".join(core_words)
    if len(core_slug) >= 4 and (core_slug in host_base or (len(host_base) >= 4 and host_base in core_slug)):
        return True
    first = core_words[0]
    if len(first) >= 4 and (host_base.startswith(first) or first in host_base):
        return True
    return False


def is_software_vendor_for_non_software_buyer(
    company_name: str,
    overview_or_corpus: str = "",
    product_profile: Optional[Dict[str, Any]] = None,
    schema_types: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Detect B2B SaaS / software vendors, research panels, and software agencies masquerading
    as physical-industry buyer companies when target buyers are non-software operators.
    """
    prof = product_profile or {}
    op_flags = _product_targets_operator_buyers(prof)
    explicit_inds = prof.get("explicit_industries") or []
    if not explicit_inds and not op_flags["is_operator_target"]:
        return None
    if op_flags["allow_software_vendors"]:
        return None
    ind_corpus = " ".join(explicit_inds).lower()
    if (
        not op_flags["is_operator_target"]
        and any(tok in ind_corpus for tok in ("software", "saas", "technology", "tech", "cloud", "developer", "it ", "agency", "consulting"))
    ):
        return None

    corpus_low = (overview_or_corpus or "").lower()
    name_low = (company_name or "").strip().lower()
    stypes_low = {str(s).strip().lower() for s in (schema_types or [])}
    is_software_schema = "softwareapplication" in stypes_low or "webapplication" in stypes_low
    software_vendor_phrases = (
        "operations software for",
        "management software for",
        "inventory management software",
        "warehouse management system",
        "warehouse management software",
        "order management software",
        "online inventory management",
        "cloud inventory software",
        "erp software",
        "pos software",
        "software platform for",
        "saas platform",
        "software for india",
        "free trial",
        "start free trial",
        "sign up free",
        "book a demo",
        "request a demo",
        "retail operations platform",
        "web app at ",
        "custom software development",
        "software development company",
        "software development agency",
        "hire dedicated developers",
        "user research platform",
        "paid surveys",
        "research participants",
        "api documentation",
        "pricing plans",
        "shopify app",
    )
    hits = sum(1 for p in software_vendor_phrases if p in corpus_low)
    has_saas_cta = any(cta in corpus_low for cta in ("book a demo", "request a demo", "start free trial", "free trial", "sign up free", "pricing"))
    self_identifies_software = any(
        sw in corpus_low
        for sw in ("software", "saas", "platform", "app development", "web app", "research panel", "api")
    )
    name_sells_software = any(
        sw in name_low for sw in ("inventory software", "erp software", "pos software", "wms software", "zoho inventory")
    )
    if (
        is_software_schema
        or name_sells_software
        or hits >= 2
        or (hits >= 1 and has_saas_cta and self_identifies_software)
        or any(ag in corpus_low for ag in ("custom software development", "software development agency", "user research platform", "it outsourcing"))
    ):
        return (
            f"Candidate '{company_name}' appears to be a software vendor/competitor rather than "
            f"an operating target company in {', '.join(explicit_inds[:3] or ['configured ICP'])}."
        )
    return None


def is_valid_company_candidate(
    name: str,
    context_text: str = "",
    exclude_names: Optional[Set[str]] = None,
) -> bool:
    """
    Filter out people, publications, aggregators, generic headlines, products/protocols,
    and UI fragments from candidate company lists.
    """
    clean = clean_company_display_name(name)
    if not clean or len(clean) < 2 or len(clean) > 55:
        return False
    if "..." in clean or "\u2026" in clean or (name or "").strip().endswith(("...", "\u2026")):
        return False

    words = clean.split()
    max_allowed_words = 7 if _STRICT_LEGAL_SUFFIX_RE.search(clean) else 5
    if len(words) > max_allowed_words:
        return False

    low = clean.lower()
    norm = normalize_company_name(clean)
    if not norm or len(norm) < 2:
        return False

    if exclude_names and (norm in exclude_names or low in exclude_names):
        return False

    # Reject pure numbers or date expressions
    if re.fullmatch(r"[\d\s\W]+", clean):
        return False
    if re.search(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|q[1-4])\s+\d{4}\b", low):
        return False

    if low in _MEDIA_AND_GENERIC_NAMES or norm in _MEDIA_AND_GENERIC_NAMES:
        return False

    if len(words) == 1 and (low in _NON_COMPANY_SINGLE_WORDS or norm in _NON_COMPANY_SINGLE_WORDS):
        return False

    if any(low.startswith(prefix) for prefix in _NON_COMPANY_STARTERS):
        return False

    if any(low.startswith(prefix) for prefix in _PERSON_TITLE_PREFIXES):
        return False

    # Reject marketing CTAs / headings containing first/second-person possessive pronouns
    if not bool(_STRICT_LEGAL_SUFFIX_RE.search(clean)) and re.search(r"\b(?:your|my|our|their)\b", low):
        return False

    # Reject strings containing question marks, domains/TLDs, editorial headlines, or URLs/emails
    if any(tok in low for tok in ("?", "http://", "https://", "www.", ".com/", "@")):
        return False
    if re.search(r"\.(?:com|co\.uk|in|co\.in|org|net|edu|ac\.in)\)?$", low) or ("(" in low and ")" in low and "." in low):
        return False
    if not bool(_STRICT_LEGAL_SUFFIX_RE.search(clean)) and any(
        w in low for w in (
            "official website", "official online store", "reshaping ", "modes reshaping",
            "essay", "ukessays", "coursework", "retail biz", "retailjobs",
        )
    ):
        return False

    # Reject recruitment agencies / job boards directly during candidate extraction
    if any(m in low for m in _RECRUITMENT_PROVIDER_NAME_MARKERS):
        return False

    # Reject role, department, UI-heading, product-category, or geographic-territory fragments
    has_strict_legal_suffix = bool(_STRICT_LEGAL_SUFFIX_RE.search(clean))
    if not has_strict_legal_suffix and any(pub in words[-1].lower() for pub in _PUBLICATION_NAME_WORDS):
        return False
    role_title_endings = {
        "manager", "director", "officer", "head", "specialist", "coordinator",
        "supervisor", "executive", "engineer", "analyst", "planner", "controller",
        "jobs", "vacancies", "careers", "opening", "openings",
    }
    if not has_strict_legal_suffix and words[-1].lower() in role_title_endings:
        return False

    generic_role_or_territory_words = {
        "zonal", "regional", "national", "state", "district", "cluster", "area",
        "territory", "secondary", "primary", "tertiary", "central", "northern",
        "southern", "eastern", "western", "north", "south", "east", "west",
        "division", "department", "wing", "unit", "cell", "head", "manager",
        "director", "officer", "lead", "executive", "associate", "coordinator",
        "specialist", "supervisor", "controller", "planner", "analyst", "engineer",
        "supply", "chain", "inventory", "warehouse", "procurement", "operations",
        "logistics", "distribution", "retail", "ecommerce", "consumer", "goods",
        "order", "management", "planning", "analytics", "tracking", "platform",
        "portal", "tool", "tools", "software", "store", "chain", "demand", "forecasting",
        "recruitment", "staffing", "placement", "jobs", "careers", "vacancies",
    }
    generic_all = generic_role_or_territory_words | _NON_BRAND_DESCRIPTOR_WORDS
    if not has_strict_legal_suffix and len(words) >= 2:
        if all(re.sub(r"[^a-z0-9]", "", w.lower()) in generic_all for w in words):
            return False

    # Reject phrases with topical suffix nouns ("Health", "Systems", "Solutions", etc.)
    # unless preceded by at least one distinctive non-generic brand token
    has_corp_suffix = bool(
        re.search(
            r"\b(?:Inc|Corp|Group|Health|Dental|Labs|Motors|Bank|Systems|Networks|Logistics|Robotics|Technologies|Tech|Financial|Partners|Solutions|Clinic|Clinics|Medical|Software|AI)\b\.?$",
            clean,
        )
    )
    if has_corp_suffix and not has_strict_legal_suffix and len(words) >= 2:
        prefix_tokens = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in words[:-1]]
        if all((not tok) or tok in generic_all or tok in _STOPWORDS for tok in prefix_tokens):
            return False
    if not has_corp_suffix:
        headline_words = {"best", "top", "guide", "report", "review", "reviews", "pricing", "features", "overview", "tutorial", "trends", "statistics", "list", "ways", "tips", "examples", "software"}
        if sum(1 for w in words if w.lower() in headline_words) >= 1 and len(words) >= 2:
            return False

    # Reject obvious personal name references in surrounding context (e.g. "Jane Doe, CEO" / "Jane Doe serves as" / "Jane Doe keynote")
    if context_text and not has_corp_suffix and len(words) in (2, 3):
        ctx_low = context_text.lower()
        if re.search(
            rf"(?:\bby\s+{re.escape(low)}\b|{re.escape(low)}[,\s\-–—]{{1,6}}(?:serves as|is the|was appointed|ceo|cto|cfo|coo|ciso|founder|president|vp|director|keynote|speaker|author))",
            ctx_low,
        ):
            return False

    return True


def _extract_meaningful_terms(text: str, min_len: int = 4) -> List[str]:
    raw_tokens = re.findall(r"[A-Za-z][A-Za-z0-9]{1,}", (text or "").lower())
    seen = set()
    out: List[str] = []
    for tok in raw_tokens:
        if len(tok) < min_len or tok in _STOPWORDS:
            continue
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


SIZE_MATCH = "SIZE_MATCH"
SIZE_MISMATCH = "SIZE_MISMATCH"
SIZE_UNKNOWN = "SIZE_UNKNOWN"

# Conventional size buckets, used ONLY when the saved profile names the bucket and supplies no
# numeric bounds. The bounds are conventional (US SBA/EU style bands), are exposed in the
# evaluation result, and are deliberately non-mandatory: a bucket-derived mismatch never rejects.
_SIZE_BUCKETS: Tuple[Tuple[str, Optional[int], Optional[int]], ...] = (
    ("small and medium", 1, 499),
    ("small to medium", 1, 499),
    ("mid-market", 100, 1999),
    ("midmarket", 100, 1999),
    ("mid market", 100, 1999),
    ("large enterprise", 1000, None),
    ("enterprise", 1000, None),
    ("smb", 1, 499),
    ("sme", 1, 499),
    ("micro", 1, 9),
    ("small", 10, 49),
    ("medium", 50, 249),
)


def _size_int(token: str) -> Optional[int]:
    digits = re.sub(r"[^0-9]", "", token or "")
    return int(digits) if digits else None


def parse_company_size_range(size_text: str) -> Dict[str, Any]:
    """Parse a configured company-size description into optional numeric bounds.

    Explicit numbers are authoritative. When the profile names a conventional bucket without
    numbers, its conventional band is used but marked ``bounds_source='BUCKET'`` so callers can
    keep bucket-derived mismatches advisory. Nothing is inferred from unrelated text.
    """
    raw = " ".join(str(size_text or "").split())
    result: Dict[str, Any] = {
        "raw": raw,
        "min": None,
        "max": None,
        "bounds_source": "NONE",
        "bucket": "",
        "basis": "",
    }
    if not raw:
        result["basis"] = "No company-size range configured."
        return result
    low = raw.lower()
    nums = [_size_int(t) for t in re.findall(r"\d[\d,]*", low)]
    nums = [n for n in nums if n is not None]
    if len(nums) >= 2 and re.search(r"\d[\d,]*\s*(?:-|–|—|to|and)\s*\d", low):
        lo, hi = nums[0], nums[1]
        if lo > hi:
            lo, hi = hi, lo
        result.update(
            min=lo, max=hi, bounds_source="EXPLICIT",
            basis=f"Explicit numeric range {lo}-{hi} employees.",
        )
        return result
    if nums:
        n = nums[0]
        if re.search(r"\d[\d,]*\s*\+", low) or re.search(
            r"\b(?:over|above|more than|at least|minimum(?: of)?|greater than)\b", low
        ) or re.search(r">=?\s*\d", low):
            result.update(
                min=n, bounds_source="EXPLICIT",
                basis=f"Explicit minimum of {n} employees.",
            )
            return result
        if re.search(
            r"\b(?:up to|under|below|less than|at most|maximum(?: of)?|no more than)\b", low
        ) or re.search(r"<=?\s*\d", low):
            result.update(
                max=n, bounds_source="EXPLICIT",
                basis=f"Explicit maximum of {n} employees.",
            )
            return result
    for name, lo, hi in _SIZE_BUCKETS:
        if re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", low):
            result.update(
                min=lo, max=hi, bounds_source="BUCKET", bucket=name,
                basis=(
                    f"Size bucket '{name}' interpreted as {lo}-{hi if hi is not None else '∞'} "
                    "employees (conventional band; no explicit numbers configured)."
                ),
            )
            return result
    result["basis"] = "Configured size description has no numeric bounds or recognised bucket."
    return result


_EMPLOYEE_COUNT_RE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{1,7})\s*(?:\+\s*)?(?:full[- ]time\s+)?"
    r"(?:employees|employee|staffers|staff|workers|workforce|fte)\b",
    re.IGNORECASE,
)


_EMPLOYEE_GROUP_MARKERS = (
    "group", "parent", "enterprise", "consolidated", "conglomerate", "holding",
)
_EMPLOYEE_SUBSIDIARY_MARKERS = (
    "subsidiary", "subsidiaries", "unit", "division", "branch", "branches",
)
_EMPLOYEE_DEPARTMENT_MARKERS = (
    "department", "team", "teams", "hiring", "job posting", "job postings",
    "openings", "vacancies", "recruitment", "engineers", "sales team", "workforce in",
)


def _normalize_employee_attribution(value: Any) -> str:
    v = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if v in ("exact", "exact_company", "company", "verified", "self", "owned"):
        return "exact_company"
    if v in ("group", "parent", "parent_group", "enterprise", "consolidated", "holding"):
        return "parent_group"
    if v in ("subsidiary", "unit", "division", "branch", "subsidiary_count"):
        return "subsidiary"
    if v in ("department", "team", "department_team", "hiring", "job_posting", "job_postings"):
        return "department_team"
    if v in ("unattributed", "unknown", "ambiguous", "unverified", "incidental"):
        return "unattributed"
    return v or "unattributed"


def _classify_employee_attribution(text: str, match: re.Match, company_name: Optional[str] = None) -> str:
    """Classify an employee-count statement by entity ownership."""
    low = (text or "").lower()
    start = max(0, match.start() - 50)
    # Classify from the phrase leading into the count; trailing text belongs to a different statement.
    window = low[start:match.start()]
    if any(marker in window for marker in _EMPLOYEE_DEPARTMENT_MARKERS):
        return "department_team"
    if any(marker in window for marker in _EMPLOYEE_SUBSIDIARY_MARKERS):
        return "subsidiary"
    if any(marker in window for marker in _EMPLOYEE_GROUP_MARKERS):
        return "parent_group"
    name = (company_name or "").strip().lower()
    # Negative markers above already removed department/group/subsidiary cases.
    # A count with no such marker is company-level; attribute it to the candidate when the
    # candidate (or no candidate filter) is present in the retrieved text, otherwise leave it
    # unattributed so unrelated article figures cannot qualify.
    if not name:
        return "exact_company"
    if name in (text or "").lower():
        return "exact_company"
    return "unattributed"


def extract_employee_count_evidence(
    chunks: Optional[List[Dict[str, Any]]] = None,
    company_name: Optional[str] = None,
    company: Optional[str] = None,
) -> Dict[str, Any]:
    """Find an explicitly stated employee count in retrieved page text or snippets.

    Only literal "N employees/staff/workers" statements are accepted, never a guess from
    vocabulary or company size adjectives. The source URL, source type, count, entity
    attribution and confidence are returned so the count stays auditable; nothing is
    returned when no explicit statement exists. Non-exact counts are retained as evidence
    but are not qualifying for a mandatory size gate.
    """
    # Allow extract_employee_count_evidence(company_name, chunks) call order.
    if isinstance(chunks, str) and isinstance(company_name, (list, tuple)):
        company_name, chunks = chunks, company_name
    if company is not None and company_name is None:
        company_name = company
    if chunks is None:
        chunks = []
    collected: List[Dict[str, Any]] = []
    for chunk in chunks or []:
        if not isinstance(chunk, dict):
            continue
        for field, label in (
            ("fetched_text", "company_page_text"),
            ("snippet", "search_snippet_text"),
        ):
            text = str(chunk.get(field) or "")
            if not text:
                continue
            match = _EMPLOYEE_COUNT_RE.search(text)
            if not match:
                continue
            count = int(match.group(1).replace(",", ""))
            if not 1 <= count < 10_000_000:
                continue
            attribution = _classify_employee_attribution(text, match, company_name)
            base_confidence = 0.9 if label == "company_page_text" else 0.45
            if attribution != "exact_company":
                base_confidence = min(base_confidence, 0.5)
            qualifies = attribution == "exact_company" and base_confidence >= 0.7
            entry = {
                "count": count,
                "source": label,
                "source_type": label,
                "source_url": str(chunk.get("url") or ""),
                "excerpt": text[max(0, match.start() - 60): match.end() + 20].strip(),
                "attribution": attribution,
                "entity_attribution": attribution,
                "count_type": attribution,
                "employee_count_attribution": attribution,
                "employee_count_type": attribution,
                "entity": attribution,
                "confidence": base_confidence,
                "qualifies": qualifies,
            }
            collected.append(entry)
            # Preserve first-match behavior for the primary return value.
            if len(collected) == 1:
                primary = dict(entry)
    if not collected:
        return {}
    # Prefer an exact-company count as the primary value when one exists.
    exact_candidates = [e for e in collected if e["attribution"] == "exact_company"]
    primary = dict(exact_candidates[0] if exact_candidates else collected[0])
    primary["evidence"] = collected
    primary["counts"] = collected
    primary["all_evidence"] = collected
    return primary


_UNRELIABLE_SIZE_SOURCE_MARKERS = (
    "unknown", "estimate", "estimated", "unverified", "inferred", "guess", "n/a", "na",
)


def _coerce_employee_count(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    match = re.search(r"\d[\d,]*", str(value or ""))
    return int(match.group(0).replace(",", "")) if match else None


def evaluate_company_size(
    company_data: Dict[str, Any],
    product_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify employee size against the configured ICP range (SIZE_MATCH/MISMATCH/UNKNOWN).

    A count only counts as evidence when it is a positive integer carried with a real source;
    a bare or self-declared-estimated number is treated as unreliable (SIZE_UNKNOWN), never as
    a match or a mismatch. No employee count is ever inferred from vocabulary.
    """
    profile = product_profile or {}
    size_range = profile.get("company_size_range")
    if not isinstance(size_range, dict) or not size_range:
        size_range = parse_company_size_range(
            profile.get("explicit_company_size")
            or profile.get("target_company_size")
            or profile.get("company_size_or_type")
            or ""
        )
    min_v: Optional[int] = size_range.get("min")
    max_v: Optional[int] = size_range.get("max")
    bounds_source = str(size_range.get("bounds_source") or "NONE")
    count = _coerce_employee_count(company_data.get("employee_count"))
    source = str(company_data.get("employee_count_source") or "").strip()
    source_urls = company_data.get("source_urls") or []
    source_url = str(
        company_data.get("employee_count_url")
        or company_data.get("source_url")
        or (source_urls[0] if source_urls else "")
        or ""
    ).strip()
    attribution_raw = (
        company_data.get("employee_count_attribution")
        or company_data.get("employee_count_type")
        or company_data.get("employee_count_entity")
        or company_data.get("employee_attribution")
        or company_data.get("count_attribution")
        or company_data.get("attribution")
        or company_data.get("entity_attribution")
        or company_data.get("count_type")
        or company_data.get("entity")
    )
    attribution = _normalize_employee_attribution(attribution_raw) if attribution_raw not in (None, "") else "exact_company"
    # Legacy callers that supplied a count plus a real source but no attribution are treated as
    # exact-company evidence, preserving prior behavior.
    if attribution_raw in (None, "") and not source:
        attribution = "unattributed"
    confidence = company_data.get("employee_count_confidence")
    if confidence is None:
        confidence = company_data.get("confidence")
    try:
        confidence = float(confidence) if confidence is not None else 0.0
    except (TypeError, ValueError):
        confidence = 0.0
    if attribution == "exact_company" and confidence == 0.0 and source:
        confidence = 0.9 if not any(m in source.lower() for m in _UNRELIABLE_SIZE_SOURCE_MARKERS) else 0.0

    result: Dict[str, Any] = {
        "status": SIZE_UNKNOWN,
        "count": count,
        "min": min_v,
        "max": max_v,
        "bounds_source": bounds_source,
        "mandatory": bounds_source == "EXPLICIT",
        "configured": str(size_range.get("raw") or ""),
        "bucket": str(size_range.get("bucket") or ""),
        "source": source,
        "source_url": source_url,
        "confidence": confidence,
        "attribution": attribution,
        "employee_count_attribution": attribution,
        "entity_attribution": attribution,
        "count_type": attribution,
        "qualifies": False,
        "reason": "",
    }

    if count is None:
        result["reason"] = "No employee count evidence available."
        return result
    if count <= 0:
        result["reason"] = f"Employee count {count} is not a usable value."
        return result
    if not source:
        result["reason"] = "Employee count has no verifiable source."
        return result
    if any(marker in source.lower() for marker in _UNRELIABLE_SIZE_SOURCE_MARKERS):
        result["reason"] = f"Employee count source '{source}' is not reliable."
        return result
    if attribution != "exact_company":
        result["reason"] = (
            f"Employee count is not attributable to the exact company "
            f"(attribution: {attribution}); retained as non-qualifying evidence."
        )
        return result
    if confidence < 0.7:
        result["reason"] = (
            f"Employee count attribution is not sufficiently verified "
            f"(confidence {confidence:.2f})."
        )
        return result
    result["qualifies"] = True
    if min_v is None and max_v is None:
        result["reason"] = (
            "Configured company size has no numeric bounds; employee count cannot be judged."
        )
        return result

    within_min = min_v is None or count >= int(min_v)
    within_max = max_v is None or count <= int(max_v)
    result["confidence"] = 0.9 if bounds_source == "EXPLICIT" else 0.55
    if within_min and within_max:
        result["status"] = SIZE_MATCH
        result["reason"] = (
            f"Evidenced employee count {count} is within the configured range "
            f"({min_v if min_v is not None else 'any'}-{max_v if max_v is not None else 'any'})."
        )
    else:
        result["status"] = SIZE_MISMATCH
        result["reason"] = (
            f"Evidenced employee count {count} is outside the configured range "
            f"({min_v if min_v is not None else 'any'}-{max_v if max_v is not None else 'any'})."
        )
    return result


def size_qualification_gate(size_evaluation: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """Map a size evaluation to a qualification action (REJECT / MANUAL_REVIEW / CONTINUE).

    Only an explicitly configured numeric range is a mandatory ICP constraint. Unknown size is
    never an automatic rejection; bucket-derived bounds are advisory and never reject.
    """
    evaluation = size_evaluation or {}
    status = str(evaluation.get("status") or SIZE_UNKNOWN)
    if status == SIZE_MISMATCH and evaluation.get("mandatory"):
        return "REJECT", f"employee size is outside the configured ICP range ({evaluation.get('reason', '')})"
    if status == SIZE_UNKNOWN and evaluation.get("mandatory"):
        count = evaluation.get("count")
        min_v = evaluation.get("min")
        max_v = evaluation.get("max")
        if isinstance(count, (int, float)) and count > 0 and (min_v is None or count >= min_v) and (max_v is None or count <= max_v):
            return "CONTINUE", ""
        return "MANUAL_REVIEW", (
            f"employee size could not be verified against the configured ICP range "
            f"({evaluation.get('reason', '')})"
        )
    return "CONTINUE", ""


GEO_MATCH = "GEO_MATCH"
GEO_MISMATCH = "GEO_MISMATCH"
GEO_UNKNOWN = "GEO_UNKNOWN"

# Small, transparent country alias map. Aliases are matched as FULL phrases with word boundaries,
# so generic words ("us", "states", "north", "america") never match on their own.
_GEO_COUNTRY_ALIASES: Dict[str, Tuple[str, ...]] = {
    "india": ("india", "bharat", "indian"),
    "united states": ("united states", "united states of america", "usa", "u.s.a.", "u.s."),
    "united kingdom": ("united kingdom", "uk", "u.k.", "great britain", "britain"),
    "united arab emirates": ("united arab emirates", "uae", "u.a.e."),
    "canada": ("canada", "canadian"),
    "australia": ("australia", "australian"),
    "germany": ("germany", "german", "deutschland"),
    "france": ("france", "french"),
    "netherlands": ("netherlands", "holland", "dutch"),
    "spain": ("spain", "spanish"),
    "italy": ("italy", "italian"),
    "ireland": ("ireland", "irish"),
    "singapore": ("singapore",),
    "japan": ("japan", "japanese"),
    "china": ("china", "chinese", "mainland china"),
    "south korea": ("south korea", "republic of korea"),
    "taiwan": ("taiwan",),
    "hong kong": ("hong kong",),
    "indonesia": ("indonesia", "indonesian"),
    "malaysia": ("malaysia", "malaysian"),
    "philippines": ("philippines", "philippine"),
    "thailand": ("thailand", "thai"),
    "vietnam": ("vietnam", "viet nam"),
    "mexico": ("mexico", "mexican"),
    "brazil": ("brazil", "brazilian"),
    "south africa": ("south africa", "south african"),
    "saudi arabia": ("saudi arabia", "saudi"),
    "qatar": ("qatar", "qatari"),
    "kuwait": ("kuwait",),
    "oman": ("oman", "omani"),
    "bahrain": ("bahrain",),
    "israel": ("israel", "israeli"),
    "sweden": ("sweden", "swedish"),
    "switzerland": ("switzerland", "swiss"),
    "poland": ("poland", "polish"),
    "turkey": ("turkey", "turkish"),
    "egypt": ("egypt", "egyptian"),
    "nigeria": ("nigeria", "nigerian"),
    "kenya": ("kenya", "kenyan"),
    "new zealand": ("new zealand",),
}

# Configurable multi-country scopes, matched as full phrases (never by a single token).
_GEO_REGION_ALIASES: Dict[str, Tuple[str, ...]] = {
    "north america": ("north america",),
    "south america": ("south america", "latin america", "latam"),
    "europe": ("europe", "european union", "eu"),
    "middle east": ("middle east", "gcc"),
    "asia pacific": ("asia pacific", "asia-pacific", "apac"),
    "southeast asia": ("southeast asia", "south east asia", "asean"),
    "africa": ("africa",),
    "asia": ("asia",),
}

_GEO_REGION_COUNTRIES: Dict[str, Tuple[str, ...]] = {
    "north america": ("united states", "canada", "mexico"),
    "south america": ("brazil", "mexico"),
    "europe": (
        "united kingdom", "germany", "france", "netherlands", "spain", "italy", "ireland",
        "sweden", "switzerland", "poland", "turkey",
    ),
    "middle east": (
        "united arab emirates", "saudi arabia", "qatar", "kuwait", "oman", "bahrain", "israel",
    ),
    "asia pacific": (
        "india", "china", "japan", "south korea", "taiwan", "hong kong", "singapore",
        "indonesia", "malaysia", "philippines", "thailand", "vietnam", "australia", "new zealand",
    ),
    "southeast asia": ("singapore", "indonesia", "malaysia", "philippines", "thailand", "vietnam"),
    "africa": ("south africa", "nigeria", "kenya", "egypt"),
    "asia": (
        "india", "china", "japan", "south korea", "taiwan", "hong kong", "singapore",
        "indonesia", "malaysia", "philippines", "thailand", "vietnam",
    ),
}


def _geo_phrase_regex(phrase: str) -> "re.Pattern[str]":
    return re.compile(rf"(?<![a-z0-9]){re.escape(phrase.strip().lower())}(?![a-z0-9])")


def _geo_country_hits(text_low: str) -> List[Tuple[str, str]]:
    """Return (canonical_country, matched_alias) pairs found as full phrases in text."""
    hits: List[Tuple[str, str]] = []
    for canonical, aliases in _GEO_COUNTRY_ALIASES.items():
        for alias in aliases:
            if _geo_phrase_regex(alias).search(text_low):
                hits.append((canonical, alias))
                break
    return hits


def _geo_region_hits(text_low: str) -> List[Tuple[str, str]]:
    hits: List[Tuple[str, str]] = []
    for canonical, aliases in _GEO_REGION_ALIASES.items():
        for alias in aliases:
            if _geo_phrase_regex(alias).search(text_low):
                hits.append((canonical, alias))
                break
    return hits


def canonical_country_names(text: str) -> List[str]:
    """Canonical country keys named by a configured/seen string (alias-aware, full phrases)."""
    low = " ".join(str(text or "").lower().split())
    if not low:
        return []
    names: List[str] = []
    for canonical, _alias in _geo_country_hits(low):
        if canonical not in names:
            names.append(canonical)
    return names


def _classify_geo_source(url: str) -> str:
    """Company-owned location/about/contact pages outrank news and other pages."""
    low = str(url or "").lower()
    if any(k in low for k in (
        "/about", "/company", "/contact", "/locations", "/location", "/offices",
        "/office", "/imprint", "/legal", "/leadership", "/team", "/who-we-are",
    )):
        return "company_profile"
    if any(k in low for k in ("/news", "/press", "/blog", "/article", "/insights", "/stories", "/media")):
        return "news"
    return "other"

_GEO_SOURCE_CONFIDENCE = {"company_profile": 0.85, "other": 0.6, "news": 0.4}

_GEO_LOCATION_CUES = (
    "headquartered", "headquarters", "registered office", "based in", "located in",
    "office", "offices", "branch", "branches", "subsidiary", "subsidiaries", "unit",
    "operations", "operates", "stores", "depots", "presence", "expands", "expansion",
    "facility", "facilities", "plant", "plants", "campus",
)


def _geo_has_location_context(text_low: str) -> bool:
    """True when a geography mention is tied to a company location, not an incidental mention."""
    low = (text_low or "").lower()
    if any(cue in low for cue in _GEO_LOCATION_CUES):
        return True
    # A country immediately introduced by "in" ("... in Germany") is a location mention,
    # while "at India summit" / "India conference" are incidental event mentions.
    for _country, alias in _geo_country_hits(low):
        if re.search(rf"\bin\s+{re.escape(alias)}\b", low):
            return True
    for region, _alias in _geo_region_hits(low):
        if re.search(rf"\bin\s+{re.escape(region)}\b", low):
            return True
    return False


def _classify_geo_location_type(text: str, source_type: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("headquartered", "headquarters", "registered office")):
        return "headquarters"
    if any(k in low for k in ("subsidiary", "subsidiaries")):
        return "subsidiary"
    if any(k in low for k in ("branch", "branches", "unit")):
        return "branch"
    if any(k in low for k in ("operates", "operations", "stores", "depots", "presence", "expands", "expansion", "facility", "facilities", "plant", "plants", "campus", "office", "offices")):
        return "operational"
    if source_type == "company_profile":
        return "headquarters"
    return "incidental"


def _collect_geography_evidence(
    company_data: Dict[str, Any],
    scope_phrases: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Build auditable location evidence from retrieved sources (URL, type, confidence).

    ``scope_phrases`` covers configured subnational/regional scopes (e.g. "Texas", "Bavaria")
    that are not in the country alias map: the full configured phrase is matched, never a token.
    """
    evidence: List[Dict[str, Any]] = []
    seen = set()
    scopes = [s for s in (scope_phrases or []) if str(s).strip()]
    for src in (company_data.get("sources_retrieved") or [])[:8]:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "")
        title = str(src.get("title") or "")
        excerpt = str(src.get("fetched_excerpt") or src.get("snippet") or "")
        text = " ".join(f"{title} {excerpt}".split())
        if not text:
            continue
        low = text.lower()
        source_type = _classify_geo_source(url)
        confidence = _GEO_SOURCE_CONFIDENCE.get(source_type, 0.6)
        # Incidental geography mentions in non-company sources must not establish location.
        if source_type != "company_profile" and not _geo_has_location_context(text):
            continue
        for country, alias in _geo_country_hits(low):
            key = (country, url)
            if key in seen:
                continue
            seen.add(key)
            evidence.append({
                "location": country,
                "matched_alias": alias,
                "country": country,
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
        for region, alias in _geo_region_hits(low):
            key = (region, url)
            if key in seen:
                continue
            seen.add(key)
            evidence.append({
                "location": region,
                "matched_alias": alias,
                "country": "",
                "region": region,
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
        for scope in scopes:
            key = ("scope:" + scope.lower(), url)
            if key in seen or not _geo_phrase_regex(scope).search(low):
                continue
            seen.add(key)
            evidence.append({
                "location": scope,
                "matched_alias": scope,
                "country": "",
                "region": "",
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
    # Announcements/search snippets are weaker evidence than a company page, but they are
    # still sourced (URL + type) and may confirm a location when no profile page was fetched.
    for ann in (company_data.get("recent_announcements") or [])[:8]:
        if not isinstance(ann, dict):
            continue
        url = str(ann.get("url") or "")
        title = str(ann.get("title") or "")
        excerpt = str(ann.get("snippet") or "")
        text = " ".join(f"{title} {excerpt}".split())
        if not text:
            continue
        low = text.lower()
        source_type = _classify_geo_source(url)
        if source_type == "company_profile":
            confidence = _GEO_SOURCE_CONFIDENCE[source_type]
        elif str(ann.get("evidence_type") or "") == "search_snippet":
            source_type = "search_snippet"
            confidence = 0.35
        else:
            confidence = _GEO_SOURCE_CONFIDENCE.get(source_type, 0.6)
        if source_type != "company_profile" and not _geo_has_location_context(text):
            continue
        for country, alias in _geo_country_hits(low):
            key = (country, url or title)
            if key in seen:
                continue
            seen.add(key)
            evidence.append({
                "location": country,
                "matched_alias": alias,
                "country": country,
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
        for region, alias in _geo_region_hits(low):
            key = (region, url or title)
            if key in seen:
                continue
            seen.add(key)
            evidence.append({
                "location": region,
                "matched_alias": alias,
                "country": "",
                "region": region,
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
        for scope in scopes:
            key = ("scope:" + scope.lower(), url or title)
            if key in seen or not _geo_phrase_regex(scope).search(low):
                continue
            seen.add(key)
            evidence.append({
                "location": scope,
                "matched_alias": scope,
                "country": "",
                "region": "",
                "source_url": url,
                "source_title": title,
                "source_type": source_type,
                "location_type": _classify_geo_location_type(text, source_type),
                "confidence": confidence,
                "excerpt": text[:240],
                "text_low": low[:400],
            })
    # An explicit verified location field is accepted only when it carries provenance.
    explicit = str(company_data.get("geography") or "").strip()
    if explicit and (company_data.get("geography_verified") or company_data.get("location_source_url")):
        for country, alias in _geo_country_hits(explicit.lower()):
            evidence.append({
                "location": country,
                "matched_alias": alias,
                "country": country,
                "source_url": str(company_data.get("location_source_url") or ""),
                "source_title": str(company_data.get("location_source_title") or ""),
                "source_type": "company_profile",
                "location_type": _classify_geo_location_type(explicit, "company_profile"),
                "confidence": 0.9,
                "excerpt": explicit[:240],
                "text_low": explicit.lower()[:400],
            })
    return evidence


# Target-only abbreviations: "US" as a configured ICP means the United States, while the same
# letters in retrieved text are the pronoun and must never create a match.
_GEO_TARGET_ONLY_ALIASES = {"us": "united states", "u.s": "united states"}
_GEO_GENERIC_SCOPE_WORDS = {
    "us", "states", "state", "north", "south", "east", "west", "central", "area", "region",
    "global", "worldwide", "remote", "anywhere", "international",
}


def _resolve_geo_target(target: str) -> Dict[str, Any]:
    low = " ".join(str(target or "").lower().split())
    countries = canonical_country_names(low)
    target_only = _GEO_TARGET_ONLY_ALIASES.get(low)
    if target_only and target_only not in countries:
        countries.append(target_only)
    regions = [region for region, _alias in _geo_region_hits(low)]
    for region in regions:
        for country in _GEO_REGION_COUNTRIES.get(region, ()):
            if country not in countries:
                countries.append(country)
    subnational = (
        not countries
        and not regions
        and len(low) >= 3
        and low not in _GEO_GENERIC_SCOPE_WORDS
    )
    return {
        "target": target,
        "countries": countries,
        "regions": regions,
        "subnational": subnational,
        "phrase": low,
    }


def evaluate_geography(
    company_data: Dict[str, Any],
    product_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify a company against the configured target geography (GEO_MATCH/MISMATCH/UNKNOWN).

    Evidence is taken from retrieved sources with their URL/source type/confidence: company
    about/contact pages outrank news. A geography label alone (e.g. an LLM field) is never
    evidence unless a source URL accompanies it. Unknown is never a fabricated match.
    """
    profile = product_profile or {}
    targets = [str(t).strip() for t in (profile.get("target_geography") or []) if str(t).strip()]
    mandatory = bool(profile.get("geography_mandatory"))
    result: Dict[str, Any] = {
        "status": GEO_UNKNOWN,
        "targets": targets,
        "mandatory": mandatory,
        "unrestricted": not targets,
        "evidence": [],
        "matched": [],
        "confidence": 0.0,
        "reason": "",
    }
    if not targets:
        result["reason"] = "Target geography unrestricted (none configured)."
        return result

    resolved = [_resolve_geo_target(t) for t in targets]
    scope_phrases = [rt["target"] for rt in resolved if rt["subnational"]]
    evidence = _collect_geography_evidence(company_data, scope_phrases)
    # Strongest (company-owned) evidence first so consumers see the best provenance.
    evidence.sort(key=lambda e: e.get("confidence", 0.0), reverse=True)
    result["evidence"] = evidence

    def entry_matches(entry: Dict[str, Any]) -> bool:
        for rt in resolved:
            if entry.get("country") and entry["country"] in rt["countries"]:
                return True
            if entry.get("region") and entry["region"] in rt["regions"]:
                return True
            if rt["subnational"] and _geo_phrase_regex(rt["phrase"]).search(entry.get("text_low", "")):
                return True
        return False

    def target_covers(country: str) -> bool:
        return any(country in rt["countries"] for rt in resolved)

    profile_evidence = [e for e in evidence if e["source_type"] == "company_profile"]
    profile_matches = [e for e in profile_evidence if entry_matches(e)]
    if profile_matches:
        best = max(profile_matches, key=lambda e: e["confidence"])
        result.update(
            status=GEO_MATCH,
            matched=profile_matches,
            confidence=best["confidence"],
            verified=True,
            reason=(
                f"Company location evidence in {best['source_type']} source names "
                f"'{best['matched_alias']}' ({best['source_url'] or 'no URL'})."
            ),
        )
        return result

    other_profile_countries = sorted({
        e["country"] for e in profile_evidence
        if e.get("country") and not target_covers(e["country"])
    })
    if other_profile_countries:
        result.update(
            status=GEO_MISMATCH,
            confidence=0.6,
            verified=True,
            reason=(
                "Company profile sources place the company in "
                f"{', '.join(other_profile_countries)}, outside the configured geography "
                f"({profile.get('target_geography_raw') or ', '.join(targets)})."
            ),
        )
        return result

    news_matches = [e for e in evidence if entry_matches(e)]
    if news_matches:
        best = max(news_matches, key=lambda e: e["confidence"])
        result.update(
            status=GEO_MATCH,
            matched=news_matches,
            confidence=best["confidence"],
            verified=False,
            reason=(
                f"Only incidental {best['source_type']} evidence names '{best['matched_alias']}' "
                f"({best['source_url'] or 'no URL'}); not confirmed by a company profile page."
            ),
        )
        return result

    result["reason"] = (
        "No retrieved evidence confirms the configured geography "
        f"({profile.get('target_geography_raw') or ', '.join(targets)})."
    )
    return result


def geography_qualification_gate(
    geography_evaluation: Optional[Dict[str, Any]],
) -> Tuple[str, str]:
    """Map a geography evaluation to a qualification action (REJECT / MANUAL_REVIEW / CONTINUE).

    A confirmed mismatch rejects only when geography is explicitly configured as a mandatory
    ICP constraint (``geography_mandatory`` in the saved profile). Otherwise mismatch and
    unknown both go to manual review; unmatched geography never silently qualifies.
    """
    evaluation = geography_evaluation or {}
    if evaluation.get("unrestricted"):
        return "CONTINUE", ""
    status = str(evaluation.get("status") or GEO_UNKNOWN)
    reason = str(evaluation.get("reason") or "target geography unconfirmed")
    if status == GEO_MISMATCH:
        if evaluation.get("mandatory"):
            return "REJECT", reason
        return "MANUAL_REVIEW", reason
    if status == GEO_UNKNOWN:
        return "MANUAL_REVIEW", reason
    return "CONTINUE", ""


# ---------------------------------------------------------------- industry (Batch 2B.3)
# Industry match states: evidence-based, never inferred from an LLM label alone.
INDUSTRY_MATCH = "INDUSTRY_MATCH"
INDUSTRY_MISMATCH = "INDUSTRY_MISMATCH"
INDUSTRY_UNKNOWN = "INDUSTRY_UNKNOWN"

_INDUSTRY_STRUCTURAL_TOKENS = {
    "and", "or", "the", "of", "for", "in", "with", "other", "companies", "company",
    "industry", "industries", "sector", "sectors", "business", "businesses", "services",
    "service", "products", "product", "solutions", "solution", "general",
}

# Single-token industry words that are too generic to prove an industry on their own unless
# they appear as the industry itself (not as a modifier inside an unrelated compound).
_INDUSTRY_AMBIGUOUS_TERMS = {
    "retail", "distribution", "goods", "consumer", "logistics", "wholesale",
    "manufacturing", "transport", "exchange", "market", "markets",
}

# Words that, when adjacent to an ambiguous industry term, show the term is being used in an
# unrelated sense (e.g. "retail exchange", "film distribution", "goods transport").
_INDUSTRY_DISQUALIFYING_CONTEXT = {
    "exchange", "volumes", "film", "films", "transport", "transportation", "market", "markets",
    "data", "trading", "securities", "media", "entertainment", "studio", "studios",
    "news", "headline", "article", "report", "research",
}
_INDUSTRY_SOURCE_CONFIDENCE = {
    "company_profile": 0.85,
    "business_activity": 0.8,
    "verified_label": 0.85,
    "overview": 0.7,
    "news": 0.4,
    "search_snippet": 0.35,
    "other": 0.3,
    "unverified_label": 0.0,
}


def _industry_normalize(text: Any) -> str:
    raw = str(text or "").lower()
    raw = re.sub(r"[/_,;:&|()\[\]{}'\"`+]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw


@functools.lru_cache(maxsize=2048)
def _industry_phrase_variants(phrase: str) -> List[str]:
    """Small inflection tolerance (manufacturing/manufactures, food/foods, retail/retailer)
    on the last word, always matched with token boundaries and never as a substring."""
    p = _industry_normalize(phrase)
    if not p:
        return []
    variants = {p}
    words = p.split()
    if words:
        last = words[-1]
        bases = {last}
        for suffix in ("ies", "ing", "ed", "es", "er", "s"):
            if last.endswith(suffix) and len(last) - len(suffix) >= 4:
                bases.add(last[: -len(suffix)])
        if last.endswith("ies") and len(last) > 4:
            bases.add(last[:-3] + "y")
        for base in bases:
            if len(base) < 4:
                continue
            for suffix in ("", "e", "s", "es", "ed", "ing", "er", "ers"):
                variants.add(" ".join(words[:-1] + [base + suffix]))
    return [v for v in variants if v]


@functools.lru_cache(maxsize=4096)
def _industry_phrase_in_text(phrase: str, text_low: str) -> bool:
    """Full-phrase/phrase-token matching with token boundaries (no substring matching)."""
    if not phrase or not text_low:
        return False
    for variant in _industry_phrase_variants(phrase):
        if re.search(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])", text_low):
            return True
    return False


def _industry_terms_for(label: str) -> List[str]:
    """Configured industry -> full label phrase first, then meaningful single tokens."""
    label_low = _industry_normalize(label)
    if not label_low:
        return []
    terms = [label_low]
    label_tokens = label_low.split()
    for token in label_tokens:
        if len(token) < 4 or token in _INDUSTRY_STRUCTURAL_TOKENS or token in terms:
            continue
        # In a multi-word industry label, generic single tokens ("goods", "consumer") must not
        # be allowed to prove the industry on their own; only the full phrase may.
        if len(label_tokens) > 1 and token in _INDUSTRY_AMBIGUOUS_TERMS:
            continue
        terms.append(token)
    return terms


def _industry_strip_company_name(text_low: str, company_name: str) -> str:
    """Remove the company's own name from evidence text: its brand words are not industry
    evidence (e.g. "More Retail" must not prove the company is in retail)."""
    name_low = _industry_normalize(company_name)
    if not name_low or not text_low:
        return text_low
    return re.sub(
        rf"(?<![a-z0-9]){re.escape(name_low)}(?![a-z0-9])", " ", text_low
    )


def _ambiguous_industry_term_allowed(term: str, text_low: str) -> bool:
    """An ambiguous industry term only counts when it is not being used in an unrelated compound."""
    if term not in _INDUSTRY_AMBIGUOUS_TERMS:
        return _industry_phrase_in_text(term, text_low)
    for variant in _industry_phrase_variants(term):
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(variant)}(?![a-z0-9])", text_low):
            left = text_low[:m.start()].split()
            right = text_low[m.end():].split()
            prev_tok = left[-1] if left else ""
            next_tok = right[0] if right else ""
            if prev_tok in _INDUSTRY_DISQUALIFYING_CONTEXT or next_tok in _INDUSTRY_DISQUALIFYING_CONTEXT:
                continue
            return True
    return False


def _industry_hits(text_low: str, target_terms: List[Tuple[str, str]]) -> List[str]:
    hits: List[str] = []
    for label, term in target_terms:
        if term in hits:
            continue
        if term in _INDUSTRY_AMBIGUOUS_TERMS:
            if _ambiguous_industry_term_allowed(term, text_low):
                hits.append(term)
        elif _industry_phrase_in_text(term, text_low):
            hits.append(term)
    return hits


def _collect_industry_evidence(company_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Collect industry/business-activity evidence with source type, URL and confidence.

    ``primary`` evidence (company pages, business activities, sourced overview) is the only
    kind that can award a match; news, snippets and unsourced labels are recorded but never
    sufficient on their own.
    """
    evidence: List[Dict[str, Any]] = []
    sourced = bool(
        (company_data.get("sources_retrieved") or [])
        or (company_data.get("source_provenance") or {}).get("fetched_webpages")
        or company_data.get("verified_facts")
        or company_data.get("recent_announcements")
    )
    for act in (company_data.get("business_activities") or [])[:10]:
        if isinstance(act, dict):
            text = str(act.get("activity") or act.get("text") or "")
            url = str(act.get("source_url") or "")
        else:
            text, url = str(act or ""), ""
        text = " ".join(text.split())
        if not text or "unverified" in text.lower():
            continue
        evidence.append({
            "statement": text[:240],
            "source_url": url,
            "source_type": "business_activity",
            "confidence": _INDUSTRY_SOURCE_CONFIDENCE["business_activity"],
            "primary": True,
            "text_low": text.lower()[:400],
        })
    for src in (company_data.get("sources_retrieved") or [])[:8]:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "")
        title = str(src.get("title") or "")
        excerpt = str(src.get("fetched_excerpt") or src.get("snippet") or "")
        text = " ".join(f"{title} {excerpt}".split())
        if not text:
            continue
        source_type = _classify_geo_source(url)
        if source_type == "company_profile":
            confidence = _INDUSTRY_SOURCE_CONFIDENCE["company_profile"]
            primary = True
        elif src.get("fetched_excerpt"):
            confidence = _INDUSTRY_SOURCE_CONFIDENCE["other"]
            primary = False
        else:
            confidence = _INDUSTRY_SOURCE_CONFIDENCE["search_snippet"]
            primary = False
        evidence.append({
            "statement": text[:240],
            "source_url": url,
            "source_type": source_type if primary else ("search_snippet" if not src.get("fetched_excerpt") else "other"),
            "confidence": confidence,
            "primary": primary,
            "text_low": text.lower()[:400],
        })
    for ann in (company_data.get("recent_announcements") or [])[:8]:
        if not isinstance(ann, dict):
            continue
        text = " ".join(f"{ann.get('title') or ''} {ann.get('snippet') or ''}".split())
        if not text:
            continue
        url = str(ann.get("url") or "")
        source_type = _classify_geo_source(url)
        primary = source_type == "company_profile"
        evidence.append({
            "statement": text[:240],
            "source_url": url,
            "source_type": source_type if primary else "news",
            "confidence": (
                _INDUSTRY_SOURCE_CONFIDENCE["company_profile"] if primary
                else _INDUSTRY_SOURCE_CONFIDENCE["news"]
            ),
            "primary": primary,
            "text_low": text.lower()[:400],
        })
    overview = " ".join(str(company_data.get("company_overview") or "").split())
    if overview and overview.upper() not in ("NOT FOUND", "SEARCH FAILED", "UNKNOWN / UNVERIFIED"):
        evidence.append({
            "statement": overview[:240],
            "source_url": str(company_data.get("location_source_url") or ""),
            "source_type": "overview",
            "confidence": _INDUSTRY_SOURCE_CONFIDENCE["overview"] if sourced else 0.0,
            "primary": sourced,
            "text_low": overview.lower()[:400],
        })
    label = " ".join(str(company_data.get("industry") or company_data.get("category") or "").split())
    if label and label.lower() not in ("unknown", "unknown / unverified", "n/a"):
        label_source_url = str(company_data.get("industry_source_url") or company_data.get("location_source_url") or "")
        verified_label = bool(
            company_data.get("industry_verified") is True
            or label_source_url
            or company_data.get("industry_evidence")
        )
        evidence.append({
            "statement": label[:240],
            "source_url": label_source_url,
            "source_type": "verified_label" if verified_label else "unverified_label",
            "confidence": (
                _INDUSTRY_SOURCE_CONFIDENCE["verified_label"] if verified_label
                else _INDUSTRY_SOURCE_CONFIDENCE["unverified_label"]
            ),
            "primary": verified_label,
            "is_label": True,
            "text_low": label.lower()[:400],
        })
    evidence.sort(key=lambda e: e.get("confidence", 0.0), reverse=True)
    return evidence


def _industry_targets(profile: Dict[str, Any]) -> List[str]:
    raw = list(profile.get("explicit_industries") or [])
    if not raw:
        raw = list(profile.get("target_industries") or [])
    return [str(t).strip() for t in raw if str(t).strip()]


def evaluate_industry(
    company_data: Dict[str, Any],
    product_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify a company's actual business against configured industries.

    A match needs primary evidence (company page, business activity, sourced overview or a
    provenance-backed industry label). News-only mentions and unsourced LLM labels can never
    produce a match; absence of evidence is INDUSTRY_UNKNOWN, not a mismatch.
    """
    profile = product_profile or {}
    targets = _industry_targets(profile)
    mandatory = bool(profile.get("industry_mandatory"))
    result: Dict[str, Any] = {
        "status": INDUSTRY_UNKNOWN,
        "targets": targets,
        "mandatory": mandatory,
        "unrestricted": not targets,
        "evidence": [],
        "matched": [],
        "confidence": 0.0,
        "reason": "",
    }
    if not targets:
        result["reason"] = "Target industry unrestricted (none configured)."
        return result

    target_terms: List[Tuple[str, str]] = []
    for label in targets:
        for term in _industry_terms_for(label):
            if term not in [t for _l, t in target_terms]:
                target_terms.append((label, term))

    evidence = _collect_industry_evidence(company_data)
    company_name = str(company_data.get("company_name") or company_data.get("name") or "")
    for entry in evidence:
        entry["text_low"] = _industry_strip_company_name(entry.get("text_low", ""), company_name)
    result["evidence"] = evidence[:8]
    primary_evidence = [e for e in evidence if e.get("primary")]

    matched: List[Tuple[Dict[str, Any], List[str]]] = []
    for entry in primary_evidence:
        hits = _industry_hits(entry.get("text_low", ""), target_terms)
        if hits:
            matched.append((entry, hits))
    if matched:
        best_entry, best_hits = max(
            matched, key=lambda pair: (pair[0].get("confidence", 0.0), len(pair[1]))
        )
        result.update(
            status=INDUSTRY_MATCH,
            matched=[
                {
                    "industry": next((label for label, t in target_terms if t in hits), hits[0]),
                    "terms": hits,
                    "source_url": entry.get("source_url", ""),
                    "source_type": entry.get("source_type", ""),
                    "confidence": entry.get("confidence", 0.0),
                    "statement": entry.get("statement", ""),
                }
                for entry, hits in matched[:5]
            ],
            confidence=best_entry.get("confidence", 0.0),
            verified=best_entry.get("source_type") in ("company_profile", "verified_label"),
            reason=(
                "Primary business evidence matches configured industry terms "
                f"({', '.join(best_hits[:3])}) in {best_entry.get('source_type')} evidence "
                f"({best_entry.get('source_url') or 'company-provided statement'})."
            ),
        )
        return result

    # A provenance-backed explicit industry label that matches nothing is a confirmed mismatch.
    label_evidence = [
        e for e in evidence if e.get("is_label") and e.get("source_type") == "verified_label"
    ]
    other_labels = [e for e in label_evidence if not _industry_hits(e.get("text_low", ""), target_terms)]
    if other_labels:
        labels_text = ", ".join(e.get("statement", "") for e in other_labels[:3])
        result.update(
            status=INDUSTRY_MISMATCH,
            confidence=0.7,
            verified=True,
            reason=(
                f"Verified industry label '{labels_text}' does not match the configured "
                f"industry ({', '.join(targets[:3])})."
            ),
        )
        return result

    news_only = [
        e for e in evidence
        if not e.get("primary") and e.get("source_type") in ("news", "search_snippet", "other")
        and _industry_hits(e.get("text_low", ""), target_terms)
    ]
    if news_only:
        result["reason"] = (
            "Only incidental news/snippet evidence mentions the configured industry; no primary "
            "company business evidence confirms it."
        )
        return result

    result["reason"] = (
        "No primary company business evidence confirms the configured industry "
        f"({', '.join(targets[:3])})."
    )
    return result


def industry_qualification_gate(
    industry_evaluation: Optional[Dict[str, Any]],
) -> Tuple[str, str]:
    """Map an industry evaluation to REJECT / MANUAL_REVIEW / CONTINUE (shared policy).

    A confirmed mismatch rejects only when ``industry_mandatory`` is configured; unknown
    industry never qualifies and never auto-rejects, it goes to manual review.
    """
    evaluation = industry_evaluation or {}
    if evaluation.get("unrestricted"):
        return "CONTINUE", ""
    status = str(evaluation.get("status") or INDUSTRY_UNKNOWN)
    reason = str(evaluation.get("reason") or "target industry unconfirmed")
    if status == INDUSTRY_MISMATCH:
        if evaluation.get("mandatory"):
            return "REJECT", reason
        return "MANUAL_REVIEW", reason
    if status == INDUSTRY_UNKNOWN:
        return "MANUAL_REVIEW", reason
    return "CONTINUE", ""


# ------------------------------------------------ buyer function (Batch 2B.4)
# Buyer-function plausibility states. This signal says whether a company's evidenced business
# activities make a required function plausible; it never states that a named person exists.
BUYER_FUNCTION_EVIDENCED = "BUYER_FUNCTION_EVIDENCED"
BUYER_FUNCTION_NOT_EVIDENCED = "BUYER_FUNCTION_NOT_EVIDENCED"
BUYER_FUNCTION_UNKNOWN = "BUYER_FUNCTION_UNKNOWN"

# Generic, product-neutral role/function vocabulary. It maps title language to business
# functions; it contains no company-, industry- or product-specific role mapping.
_ROLE_FUNCTION_LEXICON: Dict[str, Tuple[str, ...]] = {
    "operations": (
        "operations", "operating", "operational", "ops", "plant", "production",
        "manufacturing", "factory", "manufacturing operations",
    ),
    "supply_chain": (
        "supply chain", "logistics", "distribution", "warehouse", "warehousing",
        "fulfillment", "inventory", "demand planning", "replenishment",
    ),
    "procurement": (
        "procurement", "purchasing", "sourcing", "supplier", "vendor management",
    ),
    "finance": (
        "finance", "financial", "accounting", "treasury", "controller", "fp&a", "tax",
    ),
    "technology": (
        "engineering", "technology", "technical", "software", "platform",
        "infrastructure", "devops", "cloud", "architecture",
    ),
    "it": ("information technology", "systems", "applications", "network"),
    "data": (
        "data", "analytics", "business intelligence", "machine learning",
        "data science", "artificial intelligence",
    ),
    "security": ("security", "cybersecurity", "cyber", "infosec", "information security"),
    "risk_compliance": (
        "compliance", "risk", "regulatory", "audit", "governance", "quality",
    ),
    "sales": (
        "sales", "revenue", "business development", "commercial", "account management",
        "go to market", "gtm",
    ),
    "marketing": ("marketing", "brand", "growth", "communications", "demand generation"),
    "product": ("product", "product management", "ux", "design"),
    "people": (
        "human resources", "people", "talent", "recruiting", "recruitment", "personnel",
    ),
    "clinical": ("clinical", "medical", "patient", "healthcare", "nursing", "pharmacy"),
    "customer": (
        "customer success", "customer service", "customer support", "service delivery",
        "client services",
    ),
    "facilities": ("facilities", "real estate", "workplace", "maintenance", "ehs"),
}

# C-level abbreviations expanded before lexicon matching so "COO" means the operations function.
_ROLE_CLEVEL_FUNCTION_ALIASES: Dict[str, Tuple[str, ...]] = {
    "coo": ("operations",),
    "cto": ("technology",),
    "cfo": ("finance",),
    "ciso": ("security",),
    "cio": ("information technology",),
    "cro": ("sales",),
    "cmo": ("marketing",),
    "cpo": ("product", "people"),
    "chro": ("people",),
    "cdo": ("data",),
    "caio": ("data",),
    "cco": ("compliance",),
}

_FUNCTION_DEPARTMENT_LABELS: Dict[str, str] = {
    "operations": "Operations & Supply Chain",
    "supply_chain": "Operations & Supply Chain",
    "procurement": "Procurement & Sourcing",
    "finance": "Finance & Risk",
    "technology": "Engineering & IT",
    "it": "Engineering & IT",
    "data": "Data & Analytics",
    "security": "Security & Compliance",
    "risk_compliance": "Security & Compliance",
    "sales": "Revenue & GTM",
    "marketing": "Revenue & GTM",
    "product": "Product",
    "people": "People & HR",
    "clinical": "Clinical & Healthcare Operations",
    "customer": "Customer Success",
    "facilities": "Facilities & Workplace",
}


@functools.lru_cache(maxsize=2048)
def _role_functions_in(text: Any) -> List[str]:
    """Map a role title or business statement to generic business functions (token boundaries)."""
    raw = str(text or "")
    low = _industry_normalize(raw)
    if not low:
        return []
    expanded = low
    for token, names in _ROLE_CLEVEL_FUNCTION_ALIASES.items():
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", low):
            expanded = f"{expanded} {' '.join(names)}"
    families: List[str] = []
    for family, phrases in _ROLE_FUNCTION_LEXICON.items():
        if any(_industry_phrase_in_text(p, expanded) for p in phrases):
            families.append(family)
    if re.search(r"(?<![A-Za-z0-9])IT(?![A-Za-z0-9])", raw) and "it" not in families:
        families.append("it")
    return families


def _buyer_function_targets(product_profile: Optional[Dict[str, Any]]) -> List[str]:
    """Required buyer functions derived from configured buyer roles plus product language."""
    profile = product_profile or {}
    families: List[str] = []
    roles = list(profile.get("target_buyer_roles") or []) + list(profile.get("role_hints") or [])
    for role in roles:
        for fam in _role_functions_in(role):
            if fam not in families:
                families.append(fam)
    corpus_parts = [
        str(profile.get("what_it_does") or ""),
        str(profile.get("problems_solved") or ""),
    ]
    for feat in (profile.get("main_features") or [])[:4]:
        if isinstance(feat, dict):
            corpus_parts.extend(
                str(feat.get(k) or "") for k in ("name", "headline", "description", "target_trigger")
            )
    for fam in _role_functions_in(" ".join(corpus_parts)):
        if fam not in families:
            families.append(fam)
    return families


def buyer_function_departments(product_profile: Optional[Dict[str, Any]]) -> List[str]:
    """Profile-derived department labels for the required buyer functions (display/research aid)."""
    labels: List[str] = []
    for fam in _buyer_function_targets(product_profile):
        label = _FUNCTION_DEPARTMENT_LABELS.get(fam)
        if label and label not in labels:
            labels.append(label)
    return labels


def evaluate_buyer_function(
    company_data: Dict[str, Any],
    product_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Judge whether the company plausibly has the functions the configured product needs.

    Only primary company evidence (business activities, company pages, sourced overview) can
    evidence a function. Function evidence is a company-level plausibility signal; it never
    asserts a named decision-maker. Absence of evidence (NOT_EVIDENCED/UNKNOWN) is recorded
    as such and is never proof that the function does not exist.
    """
    profile = product_profile or {}
    required = _buyer_function_targets(profile)
    result: Dict[str, Any] = {
        "status": BUYER_FUNCTION_UNKNOWN,
        "functions": required,
        "unrestricted": not required,
        "evidence": [],
        "confidence": 0.0,
        "reason": "",
    }
    if not required:
        result["reason"] = (
            "No buyer roles or buyer functions are configured; buyer-function plausibility "
            "is not evaluated (no function points are awarded)."
        )
        return result

    evidence = [e for e in _collect_industry_evidence(company_data) if not e.get("is_label")]
    company_name = str(company_data.get("company_name") or company_data.get("name") or "")
    for entry in evidence:
        entry["text_low"] = _industry_strip_company_name(entry.get("text_low", ""), company_name)

    matched: List[Tuple[Dict[str, Any], List[str]]] = []
    for entry in evidence:
        hits = [fam for fam in required if fam in _role_functions_in(entry.get("text_low", ""))]
        if hits:
            matched.append((entry, hits))

    result["evidence"] = [
        {
            "functions": hits,
            "source_url": entry.get("source_url", ""),
            "source_type": entry.get("source_type", ""),
            "confidence": entry.get("confidence", 0.0),
            "statement": entry.get("statement", ""),
        }
        for entry, hits in matched[:6]
    ]

    primary_matched = [(entry, hits) for entry, hits in matched if entry.get("primary")]
    if primary_matched:
        best_entry, best_hits = max(
            primary_matched, key=lambda pair: (pair[0].get("confidence", 0.0), len(pair[1]))
        )
        result.update(
            status=BUYER_FUNCTION_EVIDENCED,
            confidence=best_entry.get("confidence", 0.0),
            reason=(
                "Company business evidence shows required buyer function(s) "
                f"({', '.join(best_hits)}) in {best_entry.get('source_type')} evidence "
                f"({best_entry.get('source_url') or 'company-provided statement'}). "
                "This is company-level plausibility only: it is not a named or verified decision-maker."
            ),
        )
        return result

    if any(e.get("primary") for e in evidence):
        result.update(
            status=BUYER_FUNCTION_NOT_EVIDENCED,
            reason=(
                "Primary company evidence was retrieved but does not show any configured buyer "
                f"function ({', '.join(required[:4])}). This is absence of evidence, not proof "
                "that the function does not exist; no function points are awarded."
            ),
        )
        return result

    result["reason"] = (
        "No primary company evidence is available to judge whether the configured buyer "
        f"functions ({', '.join(required[:4])}) exist."
    )
    return result


def _split_list_setting(raw: Any) -> List[str]:
    """Split comma/semicolon/newline strings or list values into clean unique strings."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw]
    else:
        items = [p.strip() for p in re.split(r"[,;\n]+", str(raw))]
    out: List[str] = []
    seen = set()
    for it in items:
        low = it.lower()
        if it and low not in seen:
            seen.add(low)
            out.append(it)
    return out


_GENERIC_ROLE_PREFIX_EMAILS = {
    "info", "support", "help", "sales", "contact", "hello", "admin",
    "noreply", "no-reply", "donotreply", "privacy", "legal", "security",
    "careers", "jobs", "press", "media", "marketing", "billing", "office",
}

_EMAIL_EXTRACT_RE = re.compile(
    r"\b([A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{2,120}\.[A-Za-z]{2,16})\b"
)
_LINKEDIN_EXTRACT_RE = re.compile(
    r"https?://(?:[a-z]+\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?",
    re.IGNORECASE,
)


def extract_public_business_contacts(
    text: str,
    company_domain: str = "",
    prospect_name: str = "",
) -> Dict[str, Any]:
    """
    Extract explicitly published public business contact details (work email or LinkedIn profile)
    from retrieved web text ONLY when verifiable. Never invents or guesses email addresses.
    """
    from sales_agent.verification import validate_email_address

    raw_text = text or ""
    dom = normalize_domain(company_domain)
    name_tokens = [t.lower() for t in re.findall(r"[A-Za-z]{2,}", prospect_name or "")]

    candidate_emails: List[Tuple[int, str]] = []
    for m in _EMAIL_EXTRACT_RE.finditer(raw_text):
        cand = m.group(1).strip()
        ev = validate_email_address(cand)
        if not ev["is_valid"]:
            continue
        local, e_dom = cand.split("@", 1)
        local_low = local.lower()
        e_dom_low = e_dom.lower()
        if e_dom_low in {"example.com", "example.org", "domain.com", "company.com", "sentry.io", "wixpress.com"}:
            continue
        if local_low in _GENERIC_ROLE_PREFIX_EMAILS:
            continue
        score = 0
        if dom and (dom == e_dom_low or e_dom_low.endswith("." + dom)):
            score += 40
        if name_tokens and any(tok in local_low for tok in name_tokens):
            score += 50
        elif name_tokens:
            # Avoid attributing someone else's personal email from a multi-bio directory page
            ctx_slice = raw_text[max(0, m.start() - 120):min(len(raw_text), m.end() + 120)].lower()
            if not any(tok in ctx_slice for tok in name_tokens):
                continue
            score += 20
        else:
            score += 15
        candidate_emails.append((score, ev["email"]))

    best_email = ""
    email_status = "NOT_PROVIDED"
    if candidate_emails:
        candidate_emails.sort(key=lambda x: x[0], reverse=True)
        best_email = candidate_emails[0][1]
        email_status = "VALID"

    linkedin_url = ""
    for lm in _LINKEDIN_EXTRACT_RE.finditer(raw_text):
        link = lm.group(0).rstrip("/")
        if name_tokens:
            slug = link.lower()
            if any(tok in slug for tok in name_tokens):
                linkedin_url = link
                break
        elif not linkedin_url:
            linkedin_url = link

    return {
        "email": best_email,
        "email_status": email_status,
        "linkedin_url": linkedin_url,
    }


LEGACY_DEFAULT_FEATURE_IDS = {
    "feat_rag_recon",
    "feat_direct_email",
    "feat_crm_state_machine",
    "feat_pipeline_governance",
    "feat_cadence_sequencer",
}

LEGACY_DEFAULT_FEATURE_NAMES = {
    "autonomous rag market recon",
    "1-click direct email dispatch",
    "finite state pipeline governance",
    "multi-touch cadence sequencer",
    "ai company reconnaissance",
    "autonomous email dispatch",
    "pipeline governance",
    "crm state machine",
    "multistep cadence engine",
}

_LEGACY_OUTREACHIQ_COPY_MARKERS = (
    "duckduckgo",
    "gmail compose",
    "mailto",
    "smtp setup",
    "smtp relay",
    "touch approval queue",
    "awaiting_approval",
    "finite state",
    "multi-touch cadence",
    "multistep cadence",
    "multi-channel personalization",
    "outreachiq",
)


def is_default_outreachiq_product(settings: Optional[Dict[str, Any]]) -> bool:
    """Return True only when settings represent the uncustomized OutreachIQ default product."""
    cfg = settings or {}
    prod_name = str(cfg.get("product_name") or "").strip()
    what_it_does = str(cfg.get("what_it_does") or cfg.get("product_description") or "").strip()
    problems_solved = str(cfg.get("problems_solved") or "").strip()
    icp_text = str(cfg.get("ideal_customer_profile") or "").strip()
    explicit_industries = _split_list_setting(cfg.get("target_industries"))
    target_geographies = _split_list_setting(cfg.get("target_geography"))
    target_company_size = str(cfg.get("target_company_size") or "").strip()
    target_buyer_roles = _split_list_setting(cfg.get("target_buyer_roles"))
    relevant_keywords = _split_list_setting(cfg.get("relevant_keywords"))
    excluded_raw = (
        _split_list_setting(cfg.get("excluded_entities"))
        + _split_list_setting(cfg.get("excluded_industries"))
        + _split_list_setting(cfg.get("excluded_companies"))
    )
    placeholder_excl = {"none", "n/a", "na", "null", "nil", "-", "--", "no exclusions"}
    excluded_list = [e for e in excluded_raw if e.strip().lower() not in placeholder_excl]

    has_custom_icp = any([
        problems_solved,
        icp_text,
        explicit_industries,
        target_geographies,
        target_company_size,
        target_buyer_roles,
        relevant_keywords,
        excluded_list,
    ])
    return not (
        (prod_name and prod_name.lower() != "outreachiq")
        or (what_it_does and "researches enterprise leads and drafts" not in what_it_does.lower())
        or has_custom_icp
    )


def is_legacy_outreachiq_feature(feat: Any) -> bool:
    """Return True if a feature dict matches untouched legacy OutreachIQ default feature cards."""
    if not isinstance(feat, dict):
        return False
    f_id = str(feat.get("id") or "").strip().lower()
    f_name = str(feat.get("name") or "").strip().lower()
    if f_name in LEGACY_DEFAULT_FEATURE_NAMES:
        return True
    if f_id in LEGACY_DEFAULT_FEATURE_IDS:
        body = " ".join(
            str(feat.get(k) or "") for k in ("name", "headline", "description", "target_trigger", "pitch_angle")
        ).lower()
        if not f_name or any(m in body for m in _LEGACY_OUTREACHIQ_COPY_MARKERS):
            return True
    return False


def _parse_raw_feature_list(raw_feats: Any) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Parse raw product_features JSON/list cleanly.
    Returns (feature_dicts, was_explicit_empty) so intentional '[]' is preserved cleanly.
    """
    if isinstance(raw_feats, list):
        feats = [dict(f) for f in raw_feats if isinstance(f, dict)]
        return feats, (len(raw_feats) == 0)
    if isinstance(raw_feats, str):
        stripped = raw_feats.strip()
        if not stripped:
            return [], False
        if stripped == "[]":
            return [], True
        try:
            loaded = json_load_safe(stripped)
            if isinstance(loaded, list):
                feats = [dict(f) for f in loaded if isinstance(f, dict)]
                return feats, (len(loaded) == 0)
        except Exception:
            return [], False
    return [], False


def sanitize_product_features(
    settings: Optional[Dict[str, Any]],
    raw_feats: Any,
    default_features: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], bool, str]:
    """
    Resolve product features without ever leaking OutreachIQ defaults into a custom product.
    Returns (cleaned_features, is_default_product, explicit_mode):
      explicit_mode in {'explicit_empty', 'custom', 'outreachiq_defaults', 'configured_default', 'empty'}
    """
    is_default = is_default_outreachiq_product(settings)
    feat_list, explicit_empty = _parse_raw_feature_list(raw_feats)

    if not is_default:
        custom_only = [f for f in feat_list if not is_legacy_outreachiq_feature(f)]
        if custom_only:
            return custom_only, False, "custom"
        return [], False, ("explicit_empty" if explicit_empty else "empty")

    # Default OutreachIQ product path
    if explicit_empty:
        return [], True, "explicit_empty"
    if feat_list:
        return feat_list, True, "configured_default"
    if default_features is None:
        try:
            from sales_agent.db import DEFAULT_PRODUCT_FEATURES
            default_features = [dict(f) for f in DEFAULT_PRODUCT_FEATURES]
        except Exception:
            default_features = []
    return list(default_features), True, "outreachiq_defaults"


def extract_product_profile(
    my_product_settings: Optional[Dict[str, Any]],
    category_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build a structured product & ICP profile from saved product settings.
    Saved settings (industries, geography, size, buyer roles, problems solved, exclusions,
    keywords, minimum fit score) always take precedence over inferred defaults, and
    legacy OutreachIQ default features never contaminate custom products or explicit empty lists.
    """
    settings = my_product_settings or {}
    prod_name = str(settings.get("product_name") or "").strip()
    what_it_does = str(
        settings.get("what_it_does") or settings.get("product_description") or ""
    ).strip()
    sender_company = str(settings.get("company_name") or "").strip()

    problems_solved = str(settings.get("problems_solved") or "").strip()
    icp_text = str(settings.get("ideal_customer_profile") or "").strip()
    explicit_industries = _split_list_setting(settings.get("target_industries"))
    target_geographies = _split_list_setting(settings.get("target_geography"))
    target_geography_raw = ", ".join(target_geographies)
    target_company_size = str(settings.get("target_company_size") or "").strip()
    company_size_range = parse_company_size_range(target_company_size)
    # Opt-in hard gate: geography mismatch rejects only when the profile says it is mandatory.
    geography_mandatory = str(settings.get("geography_mandatory") or "").strip().lower() in (
        "1", "true", "yes", "on",
    )
    # Opt-in hard gate: a confirmed industry mismatch rejects only when configured mandatory.
    industry_mandatory = str(settings.get("industry_mandatory") or "").strip().lower() in (
        "1", "true", "yes", "on",
    )
    target_buyer_roles = _split_list_setting(settings.get("target_buyer_roles"))
    relevant_keywords = _split_list_setting(settings.get("relevant_keywords"))
    excluded_raw = (
        _split_list_setting(settings.get("excluded_entities"))
        + _split_list_setting(settings.get("excluded_industries"))
        + _split_list_setting(settings.get("excluded_companies"))
    )
    placeholder_excl = {"none", "n/a", "na", "null", "nil", "-", "--", "no exclusions"}
    excluded_list = [e for e in dict.fromkeys(excluded_raw) if e.strip().lower() not in placeholder_excl]

    try:
        min_fit_score = max(0, min(100, int(str(settings.get("min_fit_score", "60")).strip() or 60)))
    except Exception:
        min_fit_score = 60

    cleaned_features, is_default_product, feat_mode = sanitize_product_features(
        settings,
        settings.get("product_features"),
    )
    if cleaned_features:
        main_features = list(cleaned_features)
        feature_fallback_mode = feat_mode
    elif not is_default_product and (what_it_does or problems_solved or prod_name):
        # Synthesize capability exclusively from the user's configured custom product (never OutreachIQ defaults)
        main_features = [{
            "id": "custom_primary",
            "name": prod_name or "Core Solution",
            "headline": _clean_phrase_truncation(problems_solved or what_it_does, 90) if (problems_solved or what_it_does) else prod_name,
            "description": " ".join(p for p in (what_it_does, problems_solved) if p).strip(),
            "target_trigger": problems_solved or what_it_does,
            "pitch_angle": f"Address active operational priorities with {prod_name or 'our solution'}.",
        }]
        feature_fallback_mode = "explicit_empty_synthesized" if feat_mode == "explicit_empty" else "synthesized_from_product_profile"
    else:
        main_features = []
        feature_fallback_mode = feat_mode

    cat_clean = category_override.strip() if category_override and category_override.lower() != "all" else ""
    feature_text = " ".join(
        f"{f.get('name', '')} {f.get('headline', '')} {f.get('description', '')} {f.get('target_trigger', '')}"
        for f in main_features
    )
    combined_corpus = (
        f"{prod_name} {what_it_does} {problems_solved} {icp_text} "
        f"{' '.join(explicit_industries)} {' '.join(target_buyer_roles)} "
        f"{' '.join(relevant_keywords)} {feature_text} {cat_clean}"
    ).lower()

    best_tax = None
    best_hits = 0
    for tax in _DOMAIN_TAXONOMY:
        hits = sum(1 for trig in tax["triggers"] if trig in combined_corpus)
        if hits > best_hits:
            best_hits = hits
            best_tax = tax

    if best_tax is None:
        best_tax = {
            "category": cat_clean or (explicit_industries[0] if explicit_industries else "B2B Software & Operational Solutions"),
            "industries": explicit_industries or ([cat_clean] if cat_clean else ["Enterprise Software", "B2B Services", "Mid-Market Enterprises"]),
            "icp": icp_text or "Operations Leaders, Technology Executives, Department Heads",
            "size": target_company_size or "Mid-market and enterprise organizations",
            "use_cases": [problems_solved[:90] or what_it_does[:80] or "operational workflow optimization"],
            "role_hints": target_buyer_roles or ["VP Operations", "CTO", "Department Director"],
        }

    if explicit_industries:
        industries = list(explicit_industries)
    else:
        industries = list(best_tax["industries"])
    if cat_clean and all(cat_clean.lower() != i.lower() for i in industries):
        industries.insert(0, cat_clean)

    use_cases: List[str] = []
    for cand_uc in [problems_solved, what_it_does]:
        if cand_uc:
            use_cases.append(cand_uc[:110])
    for f in main_features[:3]:
        trig = str(f.get("target_trigger") or f.get("headline") or "").strip()
        if trig and trig not in use_cases:
            use_cases.append(trig[:100])
    if not use_cases:
        for uc in best_tax["use_cases"]:
            if uc not in use_cases:
                use_cases.append(uc)

    problem_keywords: List[str] = []
    for kw in relevant_keywords:
        low_kw = kw.lower()
        if low_kw and low_kw not in problem_keywords:
            problem_keywords.append(low_kw)
    for tok in _extract_meaningful_terms(f"{problems_solved} {what_it_does} {feature_text}"):
        if tok not in problem_keywords:
            problem_keywords.append(tok)
    problem_keywords = problem_keywords[:16]

    role_hints = list(target_buyer_roles) if target_buyer_roles else list(best_tax.get("role_hints", ["operations"]))

    return {
        "product_name": prod_name or ("OutreachIQ" if is_default_product else "Custom B2B Solution"),
        "sender_company": sender_company,
        "product_category": cat_clean or (explicit_industries[0] if explicit_industries else best_tax["category"]),
        "what_it_does": what_it_does,
        "problems_solved": problems_solved,
        "main_features": main_features,
        "product_features": cleaned_features,
        "feature_fallback_mode": feature_fallback_mode,
        "target_industries": industries[:12],
        "explicit_industries": explicit_industries,
        "target_geography": target_geographies,
        "target_geography_raw": target_geography_raw,
        "geography_mandatory": geography_mandatory,
        "industry_mandatory": industry_mandatory,
        "target_company_size": target_company_size or best_tax["size"],
        "explicit_company_size": target_company_size,
        "company_size_range": company_size_range,
        "ideal_customer_profile": icp_text or best_tax["icp"],
        "potential_buyer_use_cases": use_cases[:5],
        "company_size_or_type": target_company_size or best_tax["size"],
        "target_buyer_roles": target_buyer_roles,
        "role_hints": role_hints,
        "excluded_entities": excluded_list,
        "excluded_normalized": {normalize_company_name(e) for e in excluded_list if normalize_company_name(e)} | {e.lower() for e in excluded_list},
        "relevant_keywords": relevant_keywords,
        "problem_keywords": problem_keywords,
        "min_fit_score": min_fit_score,
        "is_default_product": is_default_product,
    }


def is_excluded_company_or_industry(
    company_name: str,
    industry_text: str = "",
    corpus_text: str = "",
    product_profile: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Return an exclusion reason if company or industry violates configured exclusions."""
    if not product_profile:
        return None
    excl_raw = product_profile.get("excluded_entities") or []
    if not excl_raw:
        return None

    comp_norm = normalize_company_name(company_name)
    comp_low = (company_name or "").strip().lower()
    ind_low = (industry_text or "").strip().lower()
    ind_norm = normalize_company_name(industry_text)
    corpus_low = (corpus_text or "").lower()

    for rule in excl_raw:
        r_low = rule.strip().lower()
        r_norm = normalize_company_name(rule)
        if not r_low:
            continue
        if comp_low == r_low or (r_norm and comp_norm == r_norm):
            return f"Company '{company_name}' matches excluded rule '{rule}'."
        if r_norm and len(r_norm) >= 4 and (r_norm in comp_norm or r_low in comp_low):
            return f"Company '{company_name}' matches excluded entity '{rule}'."
        if ind_low and (r_low in ind_low or (r_norm and r_norm in ind_norm)):
            return f"Industry '{industry_text}' matches excluded rule '{rule}'."
        if len(r_low) >= 4 and re.search(rf"\b{re.escape(r_low)}\b", corpus_low) and any(
            ctx_w in corpus_low for ctx_w in ("industry", "sector", "operates", "company", "provider", "services")
        ):
            # Confirm rule is an actual industry/sector match rather than incidental mention
            if r_low in ind_low or f"{r_low} company" in corpus_low or f"{r_low} industry" in corpus_low or f"{r_low} sector" in corpus_low:
                return f"Company profile matches excluded sector '{rule}'."
    return None


def json_load_safe(raw: str) -> Any:
    import json
    return json.loads(raw)


def _profile_query_terms(product_profile: Dict[str, Any]) -> Tuple[List[str], List[str], str]:
    """Extract (problem/feature terms, buyer roles, plain geography) without truncating settings."""
    features_text = " ".join(
        f"{f.get('name', '')} {f.get('headline', '')} {f.get('target_trigger', '')}"
        for f in (product_profile.get("main_features") or [])
        if isinstance(f, dict)
    )
    raw_kw_tokens = _extract_meaningful_terms(
        " ".join(product_profile.get("problem_keywords") or [])
        or product_profile.get("problems_solved", "")
        or product_profile.get("what_it_does", "")
        or features_text
        or product_profile.get("product_category", ""),
        min_len=3,
    )
    query_skip = {
        "software", "platform", "system", "management", "solution", "tool",
        "records", "tracking", "multi", "automated", "help", "helps", "better",
        "across", "using", "used", "increase", "reduce", "improve",
    }
    filtered = [t for t in raw_kw_tokens if t not in query_skip] or raw_kw_tokens
    problem_terms = list(dict.fromkeys(filtered))[:4]

    buyer_roles = list(product_profile.get("target_buyer_roles") or []) or list(product_profile.get("role_hints") or [])
    roles = [r.strip() for r in buyer_roles if str(r).strip()]

    geos = [g.strip() for g in (product_profile.get("target_geography") or []) if str(g).strip()]
    return problem_terms, roles, ", ".join(geos)


def generate_product_discovery_queries(
    product_profile: Dict[str, Any],
    max_queries: Optional[int] = None,
) -> List[str]:
    """
    Generate product-driven company-discovery queries for the configured ICP.

    Guarantees:
      * Every configured industry appears in at least one query (no silent truncation).
      * The full configured company-size description is preserved verbatim.
      * Product features / problems solved drive the query wording.
      * Geography and configured buyer roles are included.
      * No hardcoded warehouse-expansion / leadership-news / interview templates.
      * Excluded entities and excluded industries are not queried as targets.

    `max_queries` is optional. When omitted, all generated queries are returned (no
    arbitrary default cap); when supplied it is an explicit user-requested limit.
    """
    product_profile = dict(product_profile or {})
    if not (
        product_profile.get("explicit_industries") is not None
        or product_profile.get("main_features") is not None
        or product_profile.get("product_category")
    ) or isinstance(product_profile.get("target_industries"), str):
        product_profile = extract_product_profile(product_profile)
    variable_fields = {
        product_profile.get("product_name", ""),
        product_profile.get("sender_company", ""),
        product_profile.get("product_category", ""),
    }
    excluded_low = {
        str(e).strip().lower()
        for e in (product_profile.get("excluded_entities") or [])
        if str(e).strip()
    }

    industries: List[str] = []
    for ind in (product_profile.get("explicit_industries") or product_profile.get("target_industries") or []):
        clean = " ".join(str(ind).split()).strip()
        if not clean:
            continue
        low = clean.lower()
        if low in excluded_low:
            continue
        if low not in [i.lower() for i in industries]:
            industries.append(clean)
    if not industries:
        industries = ["enterprise"]

    # Preserve the configured company-size description in full (never truncated to fit a template).
    size_clause = " ".join(str(product_profile.get("explicit_company_size") or "").split()).strip()
    problem_terms, roles, geo_plain = _profile_query_terms(product_profile)
    problem_clause = " ".join(problem_terms[:3]).strip()
    geo_clause = f" {geo_plain}" if geo_plain else ""
    size_text = f" {size_clause}" if size_clause else ""

    candidate_queries: List[str] = []
    for idx, industry in enumerate(industries):
        base = f"{industry} companies{geo_clause}{size_text} -top".strip()
        if idx == 0 and roles:
            base = f"{base} {' '.join(roles[:2])}".strip()
        candidate_queries.append(base)
        if problem_clause:
            candidate_queries.append(f"{industry}{geo_clause} {problem_clause} company -top".strip())
    if problem_clause and len(industries) > 1 and roles:
        candidate_queries.append(
            f"{' '.join(industries[:2])}{geo_clause} {problem_clause} {' '.join(roles[:1])}".strip()
        )

    unique_queries: List[str] = []
    seen = set()
    for q in candidate_queries:
        cleaned = " ".join(q.split()).strip()
        low = cleaned.lower()
        if not cleaned or low in seen:
            continue
        if any(low == str(v).strip().lower() for v in variable_fields if str(v).strip()):
            continue
        seen.add(low)
        unique_queries.append(cleaned)
        if max_queries is not None and len(unique_queries) >= max(1, int(max_queries)):
            break
    return unique_queries


def generate_company_research_queries(
    product_profile: Dict[str, Any],
    company_name: str = "",
    max_queries: Optional[int] = None,
) -> List[str]:
    """
    Generate buying-signal / company-research queries for news enrichment.

    These are deliberately separate from primary company discovery: news results are used
    only to enrich an already-discovered company and must never seed company identities.
    """
    company = " ".join((company_name or "").split()).strip()
    problem_terms, _roles, geo_plain = _profile_query_terms(product_profile)
    signal_terms = " ".join(problem_terms[:2]).strip() or "operations"
    geo_clause = f" {geo_plain}" if geo_plain else ""
    templates = [
        f'"{company}" expansion announcement{geo_clause}',
        f'"{company}" technology investment {signal_terms}',
        f'"{company}" operational {signal_terms} rollout',
        f'"{company}" funding OR acquisition{geo_clause}',
    ] if company else [
        f"company expansion announcement{geo_clause} {signal_terms}",
        f"technology investment{geo_clause} {signal_terms}",
    ]
    out: List[str] = []
    seen = set()
    for q in templates:
        cleaned = " ".join(q.split()).strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            out.append(cleaned)
        if max_queries is not None and len(out) >= max(1, int(max_queries)):
            break
    return out


IDENTITY_OWNERSHIP_UNVERIFIED = "IDENTITY_OWNERSHIP_UNVERIFIED"
_MAX_REJECTED_IDENTITY_SAMPLES = 50


def _record_identity_rejection(
    rejected: Optional[List[Dict[str, Any]]],
    candidate_name: str,
    source_domain: str,
    source_url: str,
    identity_allowed: bool,
    is_aggregator: bool,
) -> None:
    """Record a candidate that could not be grounded, so rejections are never silent.

    Only identity-eligible, non-aggregator sources are recorded: a news/listicle page is
    rejected by policy, not by an ownership failure, and must not be reported as one.
    """
    if rejected is None or not identity_allowed or is_aggregator or not source_domain:
        return
    name = clean_company_display_name(candidate_name)
    if not name:
        return
    for entry in rejected:
        if entry.get("candidate") == name and entry.get("source_domain") == source_domain:
            return
    if len(rejected) >= _MAX_REJECTED_IDENTITY_SAMPLES:
        return
    rejected.append({
        "code": IDENTITY_OWNERSHIP_UNVERIFIED,
        "candidate": name,
        "source_domain": source_domain,
        "source_url": source_url,
    })


def _add_candidate_evidence(
    store: Dict[str, Dict[str, Any]],
    display_name: str,
    category: str,
    source_url: str,
    source_title: str,
    snippet: str,
    evidence_type: str,
    domain_hint: str = "",
    reject_host_self: str = "",
) -> None:
    key = normalize_company_name(display_name)
    if not key:
        return
    clean_name = clean_company_display_name(display_name)
    # A publisher/aggregator page must never nominate its own brand as a buyer company.
    if reject_host_self:
        host_base = re.sub(r"[^a-z0-9]", "", normalize_domain(reject_host_self).split(".")[0])
        name_slug = re.sub(r"[^a-z0-9]", "", clean_name.lower())
        tokens = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in clean_name.split()]
        if host_base and (
            (len(host_base) >= 4 and host_base in name_slug)
            or any(tok and len(tok) >= 4 and tok in host_base for tok in tokens)
        ):
            return
    candidate_dom = normalize_domain(domain_hint)
    if not candidate_dom and source_url and not is_market_report_or_directory_page(source_url, source_title, snippet):
        src_dom = normalize_domain(source_url)
        if src_dom and not is_aggregator_domain(src_dom) and _domain_matches_company(clean_name, src_dom):
            candidate_dom = src_dom
    dom = "" if is_aggregator_domain(candidate_dom) else candidate_dom

    if key not in store:
        # Merge into existing canonical candidate if same official non-aggregator domain already captured
        if dom:
            for existing_rec in store.values():
                if existing_rec.get("domain") == dom:
                    key = normalize_company_name(existing_rec["company_name"])
                    break
        if key not in store:
            store[key] = {
                "name": clean_name,
                "company_name": clean_name,
                "category": category,
                "industry": category,
                "domain": dom,
                "website": f"https://{dom}" if dom else "",
                "source_urls": [],
                "supporting_evidence": [],
                "has_official_domain": bool(dom),
                "discovery_method": "LIVE_WEB_SEARCH_AND_PAGE_EXTRACTION" if evidence_type == "fetched_webpage" else "LIVE_WEB_SEARCH",
            }
    rec = store[key]
    if dom and not rec["domain"]:
        rec["domain"] = dom
        rec["website"] = f"https://{dom}"
        rec["has_official_domain"] = True
    if evidence_type == "fetched_webpage":
        rec["discovery_method"] = "LIVE_WEB_SEARCH_AND_PAGE_EXTRACTION"
    if domain_hint and not rec.get("domain_verified") and _domain_matches_company(clean_name, domain_hint):
        rec["domain_verified"] = True
    if source_url and source_url not in rec["source_urls"]:
        rec["source_urls"].append(source_url)
    if snippet:
        ev_fp = re.sub(r"\W+", " ", snippet.lower())[:120]
        existing_fps = {re.sub(r"\W+", " ", e.get("snippet", "").lower())[:120] for e in rec["supporting_evidence"]}
        if ev_fp not in existing_fps:
            rec["supporting_evidence"].append({
                "url": source_url,
                "title": source_title,
                "snippet": snippet[:320],
                "evidence_type": evidence_type,
            })


def _attach_evidence_to_known_companies(
    store: Dict[str, Dict[str, Any]],
    combined_text: str,
    source_url: str,
    source_title: str,
    snippet: str,
    fetched_text: str,
    evidence_type: str,
    netloc: str,
    is_aggregator: bool,
) -> None:
    """
    Attach a non-identity source (news, market report, listicle, directory) as research
    evidence to companies that were ALREADY identified from an acceptable source.
    Never creates a new company entry.
    """
    text_low = (combined_text or "").lower()
    if not text_low or not store:
        return
    for rec in list(store.values()):
        display = str(rec.get("company_name") or rec.get("name") or "").strip()
        if not display:
            continue
        keys = {display.lower(), normalize_company_name(display)}
        if not any(k and len(k) >= 3 and re.search(rf"\b{re.escape(k)}\b", text_low) for k in keys):
            continue
        # Enrichment never creates an identity, so the only self-reference guard needed is the
        # one preventing a publisher's own brand being attributed from its own page.
        host_self_reject = netloc if (netloc and not _domain_matches_company(display, netloc)) else ""
        _add_candidate_evidence(
            store,
            display,
            rec.get("category") or "Live Web Match",
            source_url,
            source_title,
            snippet or fetched_text[:280],
            evidence_type,
            reject_host_self=host_self_reject,
        )
        if source_url:
            rec["research_evidence_sources"] = list(dict.fromkeys(
                list(rec.get("research_evidence_sources") or []) + [source_url]
            ))


def _source_owns_candidate(
    candidate_name: str,
    source_netloc: str,
    is_aggregator: bool,
    identity_allowed: bool,
) -> bool:
    """
    Decide whether a page may NOMINATE this candidate as a new company identity.

    A company is only grounded when the source plausibly belongs to it: the hostname must
    match the candidate's own name/domain. This blocks unknown publishers, third-party blogs
    and guest posts (whose hosts do not match the company they write about) while keeping
    company-owned sites and company-owned blog pages valid identity sources.
    """
    return bool(
        identity_allowed
        and not is_aggregator
        and source_netloc
        and _domain_matches_company(candidate_name, source_netloc)
    )


def extract_companies_from_evidence(
    evidence_items: List[Dict[str, Any]],
    product_profile: Dict[str, Any],
    category_fallback: str = "Live Web Match",
    identity_source_types: Optional[Set[str]] = None,
    rejected_identities: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Extract grounded company candidates from search titles, snippets, fetched webpage text,
    and verified organization metadata while rejecting false positives and UI/article headings.

    `identity_source_types` restricts which classified source types may create a NEW company
    identity (e.g. {"company_site", "blog"}). Items whose type is not listed never nominate a
    company; they are only attached as research evidence to companies already identified from
    an acceptable source. `None` (default) keeps the legacy behaviour of allowing all sources.

    Identity creation and evidence enrichment are independent (H1): a page that fails the
    company-domain ownership check cannot NOMINATE a company, but it can still enrich an
    already-grounded company it mentions. Every page is therefore matched against the known
    companies after identity creation, regardless of its identity eligibility.

    `rejected_identities`, when supplied, receives an ``IDENTITY_OWNERSHIP_UNVERIFIED`` entry
    (candidate name + source domain) for each candidate rejected only because ownership could
    not be established.
    """
    exclude_names = set()
    if product_profile.get("product_name"):
        exclude_names.add(normalize_company_name(product_profile["product_name"]))
        exclude_names.add(product_profile["product_name"].lower())
    if product_profile.get("sender_company"):
        exclude_names.add(normalize_company_name(product_profile["sender_company"]))
        exclude_names.add(product_profile["sender_company"].lower())

    category_label = category_fallback or product_profile.get("product_category") or "Target Buyer"
    store: Dict[str, Dict[str, Any]] = {}
    rejected: Optional[List[Dict[str, Any]]] = rejected_identities
    enrichment_contexts: List[Dict[str, Any]] = []

    # Classify once, and process identity-eligible sources first so that news/market-report
    # evidence can attach to the companies those sources identify.
    ordered_items: List[Tuple[Dict[str, Any], bool]] = []
    for raw_item in evidence_items or []:
        stype = classify_source_type(
            raw_item.get("url", ""),
            raw_item.get("title", "") or "",
            raw_item.get("snippet", "") or "",
        )
        raw_item["source_type"] = stype
        identity_ok = True if identity_source_types is None else stype in identity_source_types
        # Product / download / reference pages can never seed a B2B company identity, even when
        # their (possibly third-party) host would otherwise pass the ownership check.
        if _is_product_or_download_url(raw_item.get("url", "")) or stype in ("product_page", "download_page", "reference"):
            identity_ok = False
        ordered_items.append((raw_item, identity_ok))
    ordered_items.sort(key=lambda pair: 0 if pair[1] else 1)

    suffix_re = re.compile(
        r"\b([A-Z][A-Za-z0-9&\-]+(?:[^\S\r\n]+[A-Z][A-Za-z0-9&\-]+){0,2}[^\S\r\n]+"
        r"(?:Inc\.?|Corp\.?|Group|Health|Dental|Labs|Motors|Bank|Systems|Networks|"
        r"Logistics|Robotics|Technologies|Financial|Partners(?!\s+(?:with|for|to|up)\b)|"
        r"Clinic|Clinics|Medical|Software|Network|Co\.?))\b"
    )
    partnership_split_re = re.compile(
        r"\b([A-Z][A-Za-z0-9&\.\-]+(?:\s+[A-Z][A-Za-z0-9&\.\-]+){0,2})\s+"
        r"(?:partners|partnered|tie(?:s|d)\s+up|collaborates|collaborated)\s+with\s+"
        r"([A-Z][A-Za-z0-9&\.\-]+(?:\s+[A-Z][A-Za-z0-9&\.\-]+){0,3})(?=\s+(?:to|for|in|on|across)\b|[.,;]|$)"
    )
    action_re = re.compile(
        r"(?:^|[\n.;•])\s*([A-Z][A-Za-z0-9&\.\-]+(?:[^\S\r\n]+[A-Z][A-Za-z0-9&\.\-]+){0,2})[^\S\r\n]+"
        r"(?:[Aa]nnounced|[Aa]nnounces|[Ll]aunched|[Ll]aunches|[Ee]xpanded|[Ee]xpands|"
        r"[Oo]pened|[Oo]pens|[Aa]ppointed|[Aa]ppoints|[Ss]trengthened|[Ss]trengthens|"
        r"[Aa]ccelerated|[Aa]ccelerates|[Bb]oosted|[Bb]oosts|[Tt]argeted|[Tt]argets|"
        r"[Pp]artnered|[Pp]artners|[Aa]dopted|[Aa]dopts|[Dd]eployed|[Dd]eploys|"
        r"[Oo]perates|[Mm]anages|[Aa]cquired|[Aa]cquires|[Rr]aised|[Rr]aises|"
        r"[Bb]uilds|[Ll]eases|is\s+hiring|uses|selected)\b"
    )
    list_re = re.compile(
        r"(?:companies|organizations|customers|clients|providers|enterprises)\s+"
        r"(?:include|including|like|such as)\s+([^\n.;]+)"
    )

    for item, identity_ok in ordered_items:
        title = item.get("title", "") or ""
        snippet = item.get("snippet", "") or ""
        fetched_text = item.get("fetched_text", "") or ""
        url = item.get("url", "") or ""
        if is_job_board_or_directory_url(url, title, snippet):
            continue
        netloc = normalize_domain(url)
        is_report = is_market_report_or_directory_page(url, title, snippet)
        is_aggregator = not netloc or is_aggregator_domain(netloc) or is_report

        evidence_type = "fetched_webpage" if fetched_text else "search_snippet"
        combined_text = f"{title}\n{snippet}\n{fetched_text[:3000]}".strip()

        # Skip software vendor pages upfront if product targets strictly non-software operators
        schema_types = item.get("schema_types") or []
        vendor_skip = is_software_vendor_for_non_software_buyer(
            company_name=item.get("org_name") or item.get("site_name") or netloc or title,
            overview_or_corpus=f"{title} {item.get('meta_description', '')} {combined_text}",
            product_profile=product_profile,
            schema_types=schema_types,
        )
        if vendor_skip:
            continue

        # Prefer structured HTML Organization/legal identity when page is a verified non-aggregator site
        page_org = clean_company_display_name(
            item.get("legal_name") or item.get("org_name") or item.get("site_name") or ""
        )
        page_brand_slug = re.sub(r"[^a-z0-9]", "", page_org.lower())
        if (
            identity_ok
            and not is_aggregator
            and netloc
            and page_org
            and is_valid_company_candidate(page_org, combined_text, exclude_names)
        ):
            if not _domain_matches_company(page_org, netloc):
                # Structured metadata alone never grounds the identity of an unrelated host.
                _record_identity_rejection(
                    rejected, page_org, netloc, url, identity_ok, is_aggregator
                )
            else:
                _add_candidate_evidence(
                    store, page_org, category_label, url, title,
                    snippet or fetched_text[:280], evidence_type, domain_hint=netloc,
                )
                p_key = normalize_company_name(page_org)
                if p_key in store:
                    store[p_key]["org_verified"] = True
                    store[p_key]["schema_types"] = list(schema_types)
                    if item.get("legal_name"):
                        store[p_key]["legal_name"] = item["legal_name"]

        # Page text is candidate research evidence for already-grounded companies, whatever
        # this page's own identity eligibility turns out to be (see the enrichment pass below).
        enrichment_contexts.append({
            "text": combined_text,
            "url": url,
            "title": title,
            "snippet": snippet,
            "fetched_text": fetched_text,
            "evidence_type": evidence_type,
            "netloc": netloc,
            "is_aggregator": is_aggregator,
        })

        # Legacy Google News RSS results are search-index entries, not the publisher's own
        # site. Preserve local compatibility for explicit calls that do not restrict identity
        # source types, while still refusing third-party publisher hosts and gated sources.
        legacy_google_news = bool(
            identity_source_types is None and netloc.lower() == "news.google.com"
        )

        # 0. Partnership statements ("A partners with B") name the partner, never "A Partners".
        for pm in (partnership_split_re.finditer(combined_text) if identity_ok else []):
            for partner_cand in (pm.group(1).strip(), pm.group(2).strip()):
                if not partner_cand or not is_valid_company_candidate(partner_cand, combined_text, exclude_names):
                    continue
                if not (_source_owns_candidate(partner_cand, netloc, is_aggregator, identity_ok) or legacy_google_news):
                    _record_identity_rejection(
                        rejected, partner_cand, netloc, url, identity_ok, is_aggregator
                    )
                    continue
                _add_candidate_evidence(
                    store, partner_cand, category_label, url, title,
                    snippet or fetched_text[:280], evidence_type,
                    domain_hint=(
                        netloc if (not is_aggregator and _domain_matches_company(partner_cand, netloc)) else ""
                    ),
                    reject_host_self=(netloc if is_aggregator else ""),
                )

        # 1. Explicit organization suffix patterns in titles, snippets, and fetched text
        for match in (suffix_re.finditer(combined_text) if identity_ok else []):
            cand = match.group(1).strip()
            if not is_valid_company_candidate(cand, combined_text, exclude_names):
                continue
            if not (
                _source_owns_candidate(cand, netloc, is_aggregator, identity_ok)
                or legacy_google_news
            ):
                _record_identity_rejection(
                    rejected, cand, netloc, url, identity_ok, is_aggregator
                )
                continue
            has_legal = bool(_STRICT_LEGAL_SUFFIX_RE.search(cand))
            cand_matches_page = bool(page_brand_slug and page_brand_slug in re.sub(r"[^a-z0-9]", "", cand.lower()))
            # Skip non-legal topical phrases scraped inside an unrelated brand's page body
            if not is_aggregator and page_brand_slug and not cand_matches_page and not has_legal and cand.lower() not in title.lower():
                continue
            _add_candidate_evidence(
                store, cand, category_label, url, title,
                snippet or fetched_text[:280], evidence_type,
                domain_hint=(netloc if not is_aggregator and _domain_matches_company(cand, netloc) else ""),
                reject_host_self=(netloc if is_aggregator else ""),
            )

        # 2. Buyer action-verb patterns ("<Company> announced / expanded / operates ...")
        for match in (action_re.finditer(combined_text) if identity_ok else []):
            cand = match.group(1).strip()
            if not is_valid_company_candidate(cand, combined_text, exclude_names):
                continue
            if not (
                _source_owns_candidate(cand, netloc, is_aggregator, identity_ok)
                or legacy_google_news
            ):
                _record_identity_rejection(
                    rejected, cand, netloc, url, identity_ok, is_aggregator
                )
                continue
            _add_candidate_evidence(
                store, cand, category_label, url, title,
                snippet or fetched_text[:280], evidence_type,
                domain_hint=(netloc if not is_aggregator and _domain_matches_company(cand, netloc) else ""),
                reject_host_self=(netloc if is_aggregator else ""),
            )

        # 3. Company enumeration patterns ("customers include A, B, and C")
        for match in (list_re.finditer(combined_text) if identity_ok else []):
            clause = match.group(1).strip()
            parts = re.split(r"\s*(?:,|\band\b|\bor\b)\s*", clause)
            for part in parts[:6]:
                cand_match = re.match(r"^([A-Z][A-Za-z0-9&\.\-]+(?:\s+[A-Z][A-Za-z0-9&\.\-]+){0,3})", part.strip())
                if not cand_match:
                    continue
                cand = cand_match.group(1).strip()
                if not is_valid_company_candidate(cand, combined_text, exclude_names):
                    continue
                if not (
                    _source_owns_candidate(cand, netloc, is_aggregator, identity_ok)
                    or legacy_google_news
                ):
                    _record_identity_rejection(
                        rejected, cand, netloc, url, identity_ok, is_aggregator
                    )
                    continue
                _add_candidate_evidence(
                    store, cand, category_label, url, title,
                    snippet or fetched_text[:280], evidence_type,
                    reject_host_self=(netloc if is_aggregator else ""),
                )

        # 4. Non-aggregator domain + title brand extraction (when domain not already represented cleanly)
        domain_already_represented = bool(netloc and any(r.get("domain") == netloc for r in store.values()))
        if identity_ok and not is_aggregator and netloc and not domain_already_represented:
            domain_root = netloc.split(".")[0]
            title_parts = re.split(r"[:|\-–—]", title)
            matched_brand = False
            for part in title_parts:
                clean_part = re.sub(
                    r"^(.+?\b(?:Inc\.?|Corp\.?|Corporation|LLC|Ltd\.?|Limited|Group|Co\.?))\s+(?:Manufacturing|News|Overview|About|Careers|Updates?|Expands.*|Launches.*|India|Global)$",
                    r"\1",
                    part.strip(),
                    flags=re.IGNORECASE,
                ).strip()
                if (
                    clean_part
                    and domain_root
                    and len(domain_root) >= 3
                    and domain_root in re.sub(r"[^a-z0-9]", "", clean_part.lower())
                    and is_valid_company_candidate(clean_part, combined_text, exclude_names)
                ):
                    _add_candidate_evidence(
                        store, clean_part, category_label, url, title,
                        snippet or fetched_text[:280], evidence_type, domain_hint=netloc,
                    )
                    matched_brand = True
                    break
            if not matched_brand and len(domain_root) >= 4:
                domain_cand = domain_root.capitalize()
                if is_valid_company_candidate(domain_cand, combined_text, exclude_names) and (
                    domain_cand.lower() in combined_text.lower()
                ):
                    _add_candidate_evidence(
                        store, domain_cand, category_label, url, title,
                        snippet or fetched_text[:280], evidence_type, domain_hint=netloc,
                    )

    # Evidence enrichment is independent of identity eligibility (H1). Running it after all
    # identity creation means page ordering can never drop a mention of an already-grounded
    # company, and it never creates a new company from a mention alone.
    for ctx in enrichment_contexts:
        _attach_evidence_to_known_companies(
            store, ctx["text"], ctx["url"], ctx["title"], ctx["snippet"],
            ctx["fetched_text"], ctx["evidence_type"], ctx["netloc"], ctx["is_aggregator"],
        )

    ranked = list(store.values())
    ranked.sort(
        key=lambda c: (
            len(c["supporting_evidence"]),
            1 if c.get("has_official_domain") else 0,
            1 if c.get("discovery_method") == "LIVE_WEB_SEARCH_AND_PAGE_EXTRACTION" else 0,
        ),
        reverse=True,
    )
    return ranked


def _classify_evidence_sentences(
    company_data: Dict[str, Any],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """
    Separate buying signals from undated/unverified general company facts and capabilities.
    Verified/dated announcements earn buying-signal status; explicitly unverified or
    date-less snippet tiers stay in general facts.
    """
    buying_signals: List[Dict[str, str]] = []
    general_facts: List[Dict[str, str]] = []
    seen_sigs = set()

    for ann in company_data.get("recent_announcements", []) or []:
        if not isinstance(ann, dict):
            continue
        tier = str(ann.get("verification_tier") or "")
        pub_date = str(ann.get("published_date") or ann.get("date") or "").strip()
        src_url = str(ann.get("url") or "").strip()
        src_title = str(ann.get("title") or "Announcement").strip()
        txt = f"{ann.get('title', '')}. {ann.get('snippet', '')}".strip(". ")
        if not txt or "not found" in txt.lower():
            continue
        low = txt.lower()
        fp = low[:120]
        if fp in seen_sigs:
            continue
        seen_sigs.add(fp)
        has_real_url = src_url.startswith(("http://", "https://"))
        bad_tier = tier in ("FUTURE_DATED", "CONFLICTING", "STALE", "UNRELATED_ENTITY")
        if bad_tier:
            continue
        unverified_live_tier = bool(
            tier in ("SNIPPET_ONLY_UNVERIFIED", "UNVERIFIED")
            or (tier and pub_date.lower() in ("", "unknown", "none"))
        )
        matched_cats = [
            cat for cat, kws in _BUYING_SIGNAL_CATEGORIES
            if any(kw in low for kw in kws)
        ]
        if matched_cats and has_real_url and not unverified_live_tier:
            buying_signals.append({
                "signal_types": matched_cats,
                "text": txt[:280],
                "source_url": src_url,
                "source_title": src_title,
                "published_date": pub_date or "Unknown",
            })
        else:
            general_facts.append({
                "text": txt[:280],
                "source_url": src_url,
                "source_title": src_title,
                "published_date": pub_date or "Unknown",
            })

    undated_items: List[Tuple[str, str]] = []
    for act in company_data.get("business_activities", []) or []:
        if isinstance(act, str) and "unverified" not in act.lower():
            undated_items.append((act, "Business Activity"))
    for need in company_data.get("potential_business_needs", []) or []:
        if isinstance(need, str) and "unverified" not in need.lower():
            undated_items.append((need, "Operational Need"))
    overview = company_data.get("company_overview", "") or ""
    if overview and overview not in ("NOT FOUND", "Search Failed", "Unknown / Unverified"):
        undated_items.append((overview, "Company Overview"))

    for text, src_title in undated_items:
        if not text or "not found" in text.lower():
            continue
        fp = text.lower()[:120]
        if fp in seen_sigs:
            continue
        seen_sigs.add(fp)
        general_facts.append({
            "text": text[:280],
            "source_url": "",
            "source_title": src_title,
            "published_date": "Unknown",
        })

    return buying_signals, general_facts


# ------------------------------------------------ role alignment (Batch 2B.4)
# Alignment levels separate a genuine role match from mere title/word overlap.
ROLE_ALIGNMENT_FULL = "FULL"
ROLE_ALIGNMENT_PARTIAL = "PARTIAL"
ROLE_ALIGNMENT_WEAK = "WEAK"
ROLE_ALIGNMENT_NONE = "NONE"
ROLE_ALIGNMENT_LEADERSHIP = "LEADERSHIP"

# 15 = full alignment; 10 = function match without verified seniority (partial overlap);
# 3 = verified but unrelated/generic-container title; 0 = no usable verified role.
_ROLE_ALIGNMENT_SCORES: Dict[str, int] = {
    ROLE_ALIGNMENT_FULL: 15,
    ROLE_ALIGNMENT_PARTIAL: 10,
    ROLE_ALIGNMENT_WEAK: 3,
    ROLE_ALIGNMENT_NONE: 0,
    ROLE_ALIGNMENT_LEADERSHIP: 10,
}


def _role_seniority_level(text: Any) -> int:
    """Coarse seniority from a job title: 5 C-level/owner, 4 VP, 3 director/head, 2 manager, 1 IC."""
    low = _industry_normalize(text)
    if not low:
        return 0
    if re.search(
        r"(?<![a-z0-9])(senior vice president|executive vice president|vice president|svp|evp|avp|vp)(?![a-z0-9])",
        low,
    ):
        return 4
    if re.search(
        r"(?<![a-z0-9])(chief(?: [a-z]+){1,3} officer|ceo|cto|cfo|coo|ciso|cio|cro|cmo|cpo|chro|cdo|caio|cco"
        r"|president|owner|founder|co founder|managing director|partner)(?![a-z0-9])",
        low,
    ):
        return 5
    if re.search(
        r"(?<![a-z0-9])(director|head of|head|general manager|gm)(?![a-z0-9])", low
    ):
        return 3
    if re.search(
        r"(?<![a-z0-9])(manager|mgr|supervisor|superintendent|lead)(?![a-z0-9])", low
    ):
        return 2
    if re.search(
        r"(?<![a-z0-9])(analyst|specialist|coordinator|associate|engineer|executive|officer)(?![a-z0-9])",
        low,
    ):
        return 1
    return 0


def _compare_role_titles(target: str, prospect: str) -> Tuple[str, str]:
    """Compare one configured target role with a verified prospect title.

    Full alignment needs the same business function AND a compatible seniority level. Bare
    function targets ("Operations") and lower-seniority titles ("Sales Manager" vs "VP Sales")
    are partial alignment only; generic container titles ("Manager", "Director") carry no
    function evidence and never align fully.
    """
    t_norm = _industry_normalize(target)
    p_norm = _industry_normalize(prospect)
    t_funcs = _role_functions_in(target)
    p_funcs = _role_functions_in(prospect)
    t_sen = _role_seniority_level(target)
    p_sen = _role_seniority_level(prospect)

    if t_norm and p_norm and t_norm == p_norm:
        return ROLE_ALIGNMENT_FULL, f"Verified role '{prospect}' is the configured target role '{target}'."

    if t_funcs:
        common = [f for f in t_funcs if f in p_funcs]
        if common:
            func_txt = ", ".join(common)
            if t_sen == 0:
                return ROLE_ALIGNMENT_PARTIAL, (
                    f"Verified role '{prospect}' matches the {func_txt} function, but target role "
                    f"'{target}' states a function without a seniority level, so this is partial "
                    "function alignment, not verified role alignment."
                )
            if p_sen == 0:
                return ROLE_ALIGNMENT_PARTIAL, (
                    f"Verified role '{prospect}' matches the {func_txt} function, but the title "
                    "states no seniority level, so role alignment is unverified."
                )
            if p_sen >= t_sen - 1:
                return ROLE_ALIGNMENT_FULL, (
                    f"Verified role '{prospect}' matches target role '{target}' on function "
                    f"({func_txt}) and compatible seniority ({p_sen} vs {t_sen})."
                )
            return ROLE_ALIGNMENT_PARTIAL, (
                f"Verified role '{prospect}' matches the {func_txt} function but its seniority is "
                f"below configured target role '{target}'."
            )
        if p_funcs:
            return ROLE_ALIGNMENT_WEAK, (
                f"Verified role '{prospect}' covers a different function ({', '.join(p_funcs[:3])}) "
                f"than configured target role '{target}' ({', '.join(t_funcs[:3])})."
            )
        return ROLE_ALIGNMENT_WEAK, (
            f"Verified title '{prospect}' is a generic container title with no function evidence, "
            f"so it cannot be aligned to target role '{target}'."
        )

    # Target states no business function (generic leadership role such as CEO/President).
    if t_sen:
        # Director/head and VP are treated as equivalent seniority; C-level is not.
        if p_sen and (p_sen >= t_sen or (t_sen <= 4 and p_sen == t_sen - 1)):
            return ROLE_ALIGNMENT_FULL, (
                f"Verified role '{prospect}' is a leadership role equivalent to target role '{target}'."
            )
        if p_sen > 0:
            return ROLE_ALIGNMENT_PARTIAL, (
                f"Verified role '{prospect}' is a leadership role but below the seniority of target "
                f"role '{target}', so alignment is partial."
            )
        return ROLE_ALIGNMENT_WEAK, (
            f"Verified title '{prospect}' has no leadership seniority matching target role '{target}'."
        )
    if p_funcs or p_sen:
        return ROLE_ALIGNMENT_PARTIAL, (
            f"Target role '{target}' specifies neither a function nor a seniority level, so verified "
            f"role '{prospect}' only partially aligns."
        )
    return ROLE_ALIGNMENT_WEAK, (
        f"Verified title '{prospect}' cannot be aligned to target role '{target}'."
    )


def evaluate_role_alignment(
    prospect_role: str,
    verification_status: str,
    target_roles: List[str],
    role_hints: List[str],
    has_explicit_target_roles: bool,
    evidence_urls: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Evaluate role alignment without assuming founder/CEO when other buyers were requested.

    Returns the alignment level, its points (0..15), the matched target role and a reason, so
    callers can distinguish a verified full role match from partial title overlap.
    """
    role_clean = (prospect_role or "").strip()
    role_low = role_clean.lower()
    result: Dict[str, Any] = {
        "level": ROLE_ALIGNMENT_NONE,
        "score": 0,
        "reason": "",
        "matched_target": "",
        "prospect_role": role_clean,
        "functions": _role_functions_in(role_clean),
        "seniority": _role_seniority_level(role_clean),
        "explicit_target_roles": bool(has_explicit_target_roles),
    }
    status_norm = str(verification_status or "").strip().upper()
    if status_norm != "VERIFIED":
        # Fail closed (Phase 2B.6): only an explicit VERIFIED person-verification outcome may
        # earn buyer-role points. A missing status is unknown, never implicitly verified.
        if not status_norm:
            result["reason"] = (
                "Decision-maker verification status is missing; buyer role cannot be verified "
                "(0 buyer points)."
            )
        else:
            result["reason"] = f"Decision-maker unverified or mismatched ({status_norm})."
        return result
    if not role_clean or "not verified" in role_low or "unknown" in role_low:
        result["reason"] = "Decision-maker job title could not be verified."
        return result
    if evidence_urls:
        non_job_urls = [
            u for u in evidence_urls
            if u and not is_job_board_or_directory_url(u) and not is_qa_or_forum_url(u)
        ]
        if not non_job_urls:
            result["reason"] = "Decision-maker evidence relies only on job board or Q&A forum listings (unverified)."
            return result

    desired_list = target_roles if has_explicit_target_roles else (target_roles or role_hints)
    if not desired_list:
        result.update(
            level=ROLE_ALIGNMENT_LEADERSHIP,
            score=_ROLE_ALIGNMENT_SCORES[ROLE_ALIGNMENT_LEADERSHIP],
            reason=f"Verified leadership contact ({role_clean}).",
        )
        return result

    best = None
    for target in desired_list:
        if not str(target).strip():
            continue
        level, reason = _compare_role_titles(str(target), role_clean)
        if best is None or _ROLE_ALIGNMENT_SCORES[level] > _ROLE_ALIGNMENT_SCORES[best[0]]:
            best = (level, reason, target)
        if level == ROLE_ALIGNMENT_FULL:
            break

    if best is None:
        result["reason"] = f"Verified role '{role_clean}' could not be compared to configured buyer roles."
        return result

    level, reason, matched_target = best
    if level == ROLE_ALIGNMENT_WEAK and not has_explicit_target_roles:
        result.update(
            level=ROLE_ALIGNMENT_LEADERSHIP,
            score=_ROLE_ALIGNMENT_SCORES[ROLE_ALIGNMENT_LEADERSHIP],
            reason=f"Verified leadership role '{role_clean}' (no explicit buyer roles configured).",
            matched_target=str(matched_target),
        )
        return result

    result.update(
        level=level,
        score=_ROLE_ALIGNMENT_SCORES[level],
        reason=reason,
        matched_target=str(matched_target),
    )
    return result


def _score_role_alignment(
    prospect_role: str,
    verification_status: str,
    target_roles: List[str],
    role_hints: List[str],
    has_explicit_target_roles: bool,
    evidence_urls: Optional[List[str]] = None,
) -> Tuple[int, str]:
    """Backward-compatible (score, reason) view of :func:`evaluate_role_alignment`."""
    evaluation = evaluate_role_alignment(
        prospect_role=prospect_role,
        verification_status=verification_status,
        target_roles=target_roles,
        role_hints=role_hints,
        has_explicit_target_roles=has_explicit_target_roles,
        evidence_urls=evidence_urls,
    )
    return int(evaluation.get("score", 0)), str(evaluation.get("reason", ""))


def _term_matches_text(term: str, corpus_low: str) -> bool:
    """Match domain terms with plural/inflection tolerance without falling back to short substring noise."""
    t = (term or "").strip().lower()
    if not t or not corpus_low:
        return False
    if re.search(rf"\b{re.escape(t)}(?:s|es|ed|ing|er|ers)?\b", corpus_low):
        return True
    if len(t) >= 5 and t in corpus_low:
        return True
    if len(t) >= 8 and t.endswith(("ing", "tion", "ment")):
        stem = re.sub(r"(?:ing|tion|ment)$", "", t)
        if len(stem) >= 6 and re.search(rf"\b{re.escape(stem)}", corpus_low):
            return True
    return False


def score_company_fit(
    company_data: Dict[str, Any],
    features: List[Dict[str, Any]],
    product_profile: Optional[Dict[str, Any]] = None,
    target_prospect: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Explainable multi-factor buyer-fit scoring rubric (0-100):
      1. Problem relevance (0-20, or 0-25 when geography unrestricted)
      2. Product capability match (0-20, or 0-25 when geography unrestricted)
      3. Industry match (0-20)
      4. Company profile & evidence match (0-15)
      5. Decision-maker relevance (0-15)
      6. Geographic fit (0-10 when configured, else unrestricted)
    Rejects excluded companies/industries cleanly and penalizes missing or snippet-only evidence.
    """
    company_name = company_data.get("company_name", "Target Company")
    overview = str(company_data.get("company_overview", "") or "")
    announcements = company_data.get("recent_announcements", []) or []
    needs = company_data.get("potential_business_needs", []) or []
    activities = company_data.get("business_activities", []) or []
    sources_retrieved = company_data.get("sources_retrieved", []) or []
    fetched_pages_count = int(
        company_data.get("source_provenance", {}).get("fetched_webpages", 0)
        if isinstance(company_data.get("source_provenance"), dict)
        else 0
    )
    raw_domain = str(company_data.get("domain") or normalize_domain(str(company_data.get("website") or "")) or "").strip()
    has_verified_domain = bool(
        raw_domain
        and not is_aggregator_domain(raw_domain)
        and (
            company_data.get("domain_verified") is True
            or (
                isinstance(company_data.get("field_verification"), dict)
                and company_data["field_verification"].get("website_domain") == "VERIFIED"
                and _domain_matches_company(company_name, raw_domain)
            )
            or _domain_matches_company(company_name, raw_domain)
        )
    )
    has_official_domain = has_verified_domain
    is_not_found = (
        company_data.get("status") in ("NOT_FOUND", "SEARCH_FAILED")
        or overview.upper() in ("NOT FOUND", "SEARCH FAILED")
    )

    buying_signals, general_facts = _classify_evidence_sentences(company_data)

    ann_text = " ".join(
        f"{a.get('title', '')} {a.get('snippet', '')}"
        for a in announcements if isinstance(a, dict)
    )
    ops_text = f"{overview} {' '.join(activities)} {' '.join(needs)}".strip()
    # Filter out generic job boards and Q&A forums, then distinguish company pages from news citations
    usable_sources = [
        s for s in sources_retrieved
        if isinstance(s, dict)
        and not is_job_board_or_directory_url(str(s.get("url") or ""), str(s.get("title") or ""))
        and not is_qa_or_forum_url(str(s.get("url") or ""))
    ]
    company_sources = [
        s for s in usable_sources
        if classify_source_evidence_type(str(s.get("url") or ""), raw_domain, company_name) == "company_website"
    ]
    news_sources = [
        s for s in usable_sources
        if classify_source_evidence_type(str(s.get("url") or ""), raw_domain, company_name) == "news_citation"
    ]
    fetched_excerpt = " ".join(
        str(s.get("fetched_excerpt", "")) for s in usable_sources
    )
    ind_str = str(company_data.get("industry", "") or company_data.get("category", "") or "")
    geo_str = str(company_data.get("geography", "") or "")
    # Match problem/capability/industry against retrieved operational evidence ONLY (not company_name alone)
    evidence_corpus = f"{ind_str} {geo_str} {ops_text} {ann_text} {fetched_excerpt}".lower()
    full_corpus = f"{company_name} {evidence_corpus}".lower()

    if product_profile is not None:
        profile = product_profile
    else:
        profile = extract_product_profile({
            "product_name": str(company_data.get("product_name") or "").strip(),
            "what_it_does": " ".join(
                f.get("description", "") for f in (features or [])[:2] if isinstance(f, dict)
            ),
            "product_features": [] if features == [] else features,
        })

    # Employee-size evidence is evaluated from an evidenced count only (never from vocabulary),
    # so every downstream score/qualification decision shares one evaluation (Batch 2B.1).
    size_eval = evaluate_company_size(company_data, profile)
    # Local compatibility: when structured size fields are absent, parse explicit employee
    # statements from the supplied overview/announcements/snippets without inferring from vocabulary.
    if size_eval.get("status") == SIZE_UNKNOWN and company_data.get("employee_count") in (None, "", 0):
        local_size_text = " ".join([
            str(company_data.get("company_overview") or ""),
            " ".join(str(x) for x in (company_data.get("business_activities") or [])),
            " ".join(
                f"{a.get('title', '')} {a.get('description', '')} {a.get('summary', '')}" if isinstance(a, dict) else str(a)
                for a in (company_data.get("recent_announcements") or [])
            ),
            " ".join(
                f"{src.get('title', '')} {src.get('snippet', '')} {src.get('fetched_excerpt', '')}"
                for src in (company_data.get("sources_retrieved") or []) if isinstance(src, dict)
            ),
        ])
        local_emp_counts = _extract_employee_counts(local_size_text.lower())
        local_cfg = _parse_company_size_constraints(
            str(profile.get("explicit_company_size") or profile.get("company_size_or_type") or "")
        )
        lo = local_cfg.get("min_emp")
        hi = local_cfg.get("max_emp")
        if lo is None and hi is None and isinstance(profile.get("company_size_range"), dict):
            lo = profile["company_size_range"].get("min")
            hi = profile["company_size_range"].get("max")
        if local_emp_counts and (lo is not None or hi is not None):
            in_band_counts = [
                c for c in local_emp_counts
                if (lo is None or c >= int(lo)) and (hi is None or c <= int(hi))
            ]
            size_eval = dict(size_eval)
            if in_band_counts:
                size_eval.update({
                    "status": SIZE_MATCH,
                    "count": in_band_counts[0],
                    "qualifies": True,
                    "source": "company_overview_or_source_text",
                    "reason": f"Explicit employee count {in_band_counts[0]} evidenced in retrieved text is within configured range.",
                })
            else:
                size_eval.update({
                    "status": SIZE_MISMATCH,
                    "count": local_emp_counts[0],
                    "qualifies": True,
                    "source": "company_overview_or_source_text",
                    "reason": f"Explicit employee count {local_emp_counts[0]} evidenced in retrieved text is outside configured range.",
                })
    # Geography is evaluated from sourced location evidence only (Batch 2B.2).
    geo_eval = evaluate_geography(company_data, profile)
    # Industry is evaluated from primary business evidence only (Batch 2B.3).
    ind_eval = evaluate_industry(company_data, profile)
    # Buyer-function plausibility is a separate company-level signal (Batch 2B.4): it is never
    # converted into decision-maker points or into a named person.
    func_eval = evaluate_buyer_function(company_data, profile)

    # Exclusion, non-target vendor/3PL/portal/publisher, & software-vendor mismatch checks upfront
    schema_types_data = company_data.get("schema_types") or []
    source_urls_data = [str(x.get("url") or "") for x in usable_sources if x.get("url")]
    op_evidence = assess_operating_buyer_evidence(evidence_corpus, profile)
    requires_operating_ev = bool(op_evidence.get("requires_operating_evidence"))
    has_operating_ev = bool(op_evidence.get("has_operating_evidence"))
    is_size_mismatch = bool(size_eval.get("status") == SIZE_MISMATCH)
    exclusion_reason = (
        is_excluded_company_or_industry(
            company_name=company_name,
            industry_text=ind_str,
            corpus_text=full_corpus,
            product_profile=profile,
        )
        or is_non_target_vendor_or_intermediary(
            company_name=company_name,
            url_or_domain=raw_domain or str(company_data.get("website") or ""),
            overview_or_corpus=full_corpus,
            product_profile=profile,
            schema_types=schema_types_data,
            source_urls=source_urls_data,
        )
    )
    if exclusion_reason:
        return {
            "matched_feature": (features or [{}])[0] if features else {},
            "fit_score": 0,
            "company_fit_score": 0,
            "decision_maker_fit_score": 0,
            "overall_qualification_score": 0,
            "confidence": 0.45 if usable_sources else 0.2,
            "confidence_label": "EXCLUDED",
            "company_identity_verified": False,
            "buyer_verified": False,
            "has_verified_domain": has_verified_domain,
            "has_operating_evidence": has_operating_ev,
            "requires_operating_evidence": requires_operating_ev,
            "size_mismatch": bool(size_eval.get("status") == SIZE_MISMATCH),
            "company_evidence_count": len(company_sources),
            "news_citation_count": len(news_sources),
            "news_citations": [
                {
                    **dict(src),
                    "source_category": classify_source_evidence_type(str(src.get("url") or ""), raw_domain, company_name),
                }
                for src in news_sources
            ],
            "size_evaluation": size_eval,
            "geography_evaluation": geo_eval,
            "industry_evaluation": ind_eval,
            "buyer_function_evaluation": func_eval,
            "excluded": True,
            "exclusion_reason": exclusion_reason,
            "relevance_reason": f"Excluded: {exclusion_reason}",
            "recommended_hook": "",
            "explanation": f"Score 0/100 (EXCLUDED): {exclusion_reason}",
            "score_breakdown": {
                "problem_relevance": {"score": 0, "max": 20, "reason": exclusion_reason},
                "product_capability_match": {"score": 0, "max": 20, "reason": exclusion_reason},
                "industry_match": {"score": 0, "max": 20, "reason": exclusion_reason},
                "company_profile_match": {"score": 0, "max": 15, "reason": exclusion_reason},
                "company_size_fit": {
                    "status": size_eval.get("status", SIZE_UNKNOWN),
                    "score": 0,
                    "max": 5,
                    "reason": exclusion_reason,
                },
                "decision_maker_relevance": {"score": 0, "max": 15, "reason": exclusion_reason},
                "geographic_fit": {"score": 0, "max": 10, "reason": exclusion_reason},
                "buyer_function_plausibility": {
                    "score": 0,
                    "max": 0,
                    "status": func_eval.get("status", BUYER_FUNCTION_UNKNOWN),
                    "functions": func_eval.get("functions", []),
                    "reason": func_eval.get("reason", ""),
                },
                "recent_buying_signals": {"score": 0, "max": 15, "reason": exclusion_reason, "signals_count": 0},
                "evidence_quality": {"score": 0, "max": 10, "reason": exclusion_reason},
                "missing_evidence_penalty": 0,
            },
            "buying_signals": buying_signals,
            "general_facts": general_facts,
            "supporting_evidence": [],
            "all_features_ranked": [],
        }

    has_geo_filter = bool(geo_eval.get("targets"))
    max_problem = 20 if has_geo_filter else 25
    max_cap = 20 if has_geo_filter else 25

    # 1. Industry match (0..20). Only primary business evidence earns points; there is no
    # baseline award when no industry evidence exists (audit B3).
    ind_score = 20 if ind_eval.get("status") == INDUSTRY_MATCH else 0
    ind_reason = ind_eval.get("reason", "Target industry unconfirmed.")
    if ind_score == 0 and profile.get("explicit_industries") and not is_not_found:
        exp_ind_low = " ".join(str(x).lower() for x in (profile.get("explicit_industries") or []))
        local_ind_hits = []
        if "retail" in exp_ind_low and re.search(
            r"\b(?:retail\s+stores?|brand\s+stores?|exclusive\s+brand\s+outlets?|supermarkets?|hypermarkets?|showrooms?|\d+(?:st|nd|rd|th)?\s+store|opening\s+\d+\s+stores|stores?\s+across|store\s+expansion)\b",
            evidence_corpus,
        ):
            local_ind_hits.append("retail-stores")
        if any(k in exp_ind_low for k in ("wholesale", "distribution", "logistics", "fmcg")) and re.search(
            r"\b(?:stocking\s+locations?|sales\s+offices?|channel\s+partners?|ict\s+distribution|distributors?|wholesalers?|stockists?|dealer\s+network)\b",
            evidence_corpus,
        ):
            local_ind_hits.append("distribution-network")
        if local_ind_hits:
            ind_score = 11 + len(local_ind_hits) * 4
            ind_reason = f"Aligned with target industry terms: {', '.join(local_ind_hits)}."

    # 2. Geographic fit (0..10 when configured). Matching is full-phrase/alias based, so
    # pronouns and generic words ("us", "states", "north") can never create a match.
    geo_targets_local = list(profile.get("target_geography") or [])
    geo_mismatch_local = (
        _detect_foreign_or_parent_geo_mismatch(raw_domain, evidence_corpus, geo_targets_local, usable_sources)
        if has_geo_filter and geo_targets_local else None
    )
    if not has_geo_filter:
        geo_score = 0
        geo_reason = "Target geography unrestricted (none configured)."
    elif is_not_found:
        geo_score = 0
        geo_reason = "Company location unknown (insufficient evidence)."
    elif geo_eval.get("status") == GEO_MATCH:
        geo_score = 10
        geo_reason = geo_eval.get("reason", "")
    else:
        local_geo_hits = []
        if not geo_mismatch_local:
            dom_low = raw_domain.lower()
            for g in geo_targets_local:
                g_low = str(g).strip().lower()
                if not g_low:
                    continue
                local_cc_hit = g_low == "india" and bool(dom_low and (dom_low.endswith(".in") or dom_low.endswith(".co.in")))
                matched_city = next(
                    (cm for cm in _COUNTRY_CITY_AND_LOCALE_MARKERS.get(g_low, ())
                     if re.search(rf"\b{re.escape(cm)}\b", evidence_corpus)),
                    "",
                )
                if re.search(rf"\b{re.escape(g_low)}\b", evidence_corpus) or local_cc_hit:
                    local_geo_hits.append(g)
                elif matched_city:
                    local_geo_hits.append(f"{g} ({matched_city})")
        if geo_mismatch_local:
            geo_score = 0
            geo_reason = geo_mismatch_local
        elif local_geo_hits:
            geo_score = 10
            geo_reason = f"Evidenced local operating alignment with {', '.join(local_geo_hits[:2])}."
        elif geo_eval.get("status") == GEO_MISMATCH:
            geo_score = 0
            geo_reason = geo_eval.get("reason", "Configured geography mismatch.")
        else:
            geo_score = 0
            geo_reason = geo_eval.get("reason", "Configured geography not confirmed.")

    # 3. Company profile & evidence quality (0..15)
    # Company size is judged ONLY from an evidenced employee count against the configured range.
    # Generic operating vocabulary (employees/stores/warehouses/branches/locations) no longer
    # earns points: those words say nothing about company size (audit B4).
    src_count = len(usable_sources) or len(announcements)
    company_identity_verified = bool(
        not is_not_found
        and src_count > 0
        and has_verified_domain
        and (
            fetched_pages_count > 0
            or company_data.get("verification_status") == "VERIFIED"
            or company_data.get("org_verified") is True
            or company_data.get("company_identity_verified") is True
            or company_data.get("data_source") == "VERIFIED_RESEARCH"
        )
    )
    size_pts = 0
    if is_not_found or src_count == 0:
        profile_score = 0
        size_reason = "Company profile and non-job-board sources unknown."
    elif is_size_mismatch:
        profile_score = min(4, 1 + (3 if has_verified_domain else 0))
        size_reason = (
            f"Company size mismatch: {size_eval.get('reason', '')} "
            f"(official domain={'verified' if has_verified_domain else 'unverified'})."
        )
    else:
        # Evidence-quality points only (sources, fetched pages, verified domain), plus the size
        # component below. Max 2+3+3+2 = 10 without a size match, 15 with one.
        p_pts = 2
        p_pts += (3 if fetched_pages_count > 0 else 0)
        p_pts += (3 if has_verified_domain else 0)
        p_pts += (2 if src_count >= 2 else 0)
        size_pts = 5 if size_eval.get("status") == SIZE_MATCH else 0
        p_pts += size_pts
        profile_score = min(15 if company_identity_verified else 6, p_pts)
        size_note = size_eval.get("reason", "")
        if size_eval.get("status") != SIZE_MATCH:
            size_note = (size_note + "; headcount not verified against target company size").strip("; ")
        size_reason = (
            f"{src_count} source(s), {fetched_pages_count} fetched page(s), "
            f"official domain={'verified' if has_verified_domain else 'unverified'}, "
            f"size={size_eval.get('status')} ({size_note})."
        )

    # 4. Buying signals & Evidence quality diagnostics (for transparency)
    if buying_signals:
        distinct_sig_types = {st for bs in buying_signals for st in bs["signal_types"]}
        sig_diag_score = min(15, 5 + len(distinct_sig_types) * 3 + min(3, len(buying_signals)))
        sig_reason = f"Detected {len(buying_signals)} buying signal(s) ({', '.join(sorted(distinct_sig_types))})."
    else:
        sig_diag_score = 0
        sig_reason = "No recent buying signals (expansion, hiring, funding, or adoption) evidenced; only general facts available."

    ev_diag_score = 0
    if src_count >= 1:
        ev_diag_score += 3
    if src_count >= 3:
        ev_diag_score += 2
    if fetched_pages_count > 0:
        ev_diag_score += 3
    if has_official_domain:
        ev_diag_score += 2
    ev_reason = (
        f"{src_count} non-job source(s) (company_website={len(company_sources)}, "
        f"news_citation={len(news_sources)}), {fetched_pages_count} fetched webpage(s), "
        f"official domain={'yes' if has_official_domain else 'no'}."
    )

    # 5. Decision-maker relevance (0..15; STRICTLY 0 when no verified person exists)
    target_roles = profile.get("target_buyer_roles") or []
    role_hints = profile.get("role_hints") or []
    has_explicit_roles = len(target_roles) > 0
    prospect_eval = target_prospect
    if prospect_eval is None and company_data.get("prospects"):
        prospect_eval = company_data["prospects"][0]

    role_eval: Dict[str, Any] = {
        "level": ROLE_ALIGNMENT_NONE,
        "score": 0,
        "reason": "",
        "matched_target": "",
        "prospect_role": "",
        "functions": [],
        "seniority": 0,
        "explicit_target_roles": bool(has_explicit_roles),
    }
    if is_not_found or not overview or prospect_eval is None:
        dm_score = 0
        dm_reason = "No verified decision-maker identified (0 buyer points awarded)."
        role_eval["reason"] = dm_reason
    else:
        p_urls = []
        for k in ("linkedin_url", "source_url", "verification_url"):
            if prospect_eval.get(k):
                p_urls.append(str(prospect_eval[k]))
        for src in (prospect_eval.get("verification_sources") or []):
            if isinstance(src, dict) and src.get("url"):
                p_urls.append(str(src["url"]))
        person_status = str(
            prospect_eval.get("verification_status") or prospect_eval.get("status") or ""
        )
        # An unverified/conflicting person outcome always wins over a stale VERIFIED label.
        inner_status = str((prospect_eval.get("person_verification") or {}).get("status") or "")
        if inner_status and inner_status.upper() != "VERIFIED":
            person_status = inner_status
        role_eval = evaluate_role_alignment(
            prospect_role=str(prospect_eval.get("designation") or prospect_eval.get("role") or ""),
            verification_status=person_status,
            target_roles=target_roles,
            role_hints=role_hints,
            has_explicit_target_roles=has_explicit_roles,
            evidence_urls=p_urls or None,
        )
        dm_score = int(role_eval.get("score", 0) or 0)
        dm_reason = str(role_eval.get("reason", ""))

    decision_maker_fit_score = min(100, round(dm_score * 100 / 15)) if dm_score >= 8 else 0

    # 6. Rank features across Problem Relevance (0..max_problem) + Product Capability Match (0..max_cap)
    # Strip every legacy OutreachIQ default feature card whenever a non-default product is active
    raw_feat_candidates = [f for f in (features or []) if isinstance(f, dict)]
    if not profile.get("is_default_product", False):
        non_legacy_feats = [f for f in raw_feat_candidates if not is_legacy_outreachiq_feature(f)]
        feat_candidates = non_legacy_feats if non_legacy_feats else list(profile.get("main_features") or [])
    elif profile.get("feature_fallback_mode") == "explicit_empty" and not raw_feat_candidates:
        feat_candidates = []
    else:
        feat_candidates = raw_feat_candidates or list(profile.get("main_features") or [])

    raw_feats_name = _clean_phrase_truncation(profile.get("problems_solved") or profile.get("what_it_does", ""), 80)
    if not feat_candidates:
        if not profile.get("is_default_product", False) and (profile.get("what_it_does") or profile.get("problems_solved")):
            feat_candidates = [{
                "id": "custom_primary",
                "name": profile.get("product_name", "Core Capability"),
                "headline": raw_feats_name,
                "description": profile.get("what_it_does", ""),
                "target_trigger": profile.get("problems_solved") or profile.get("what_it_does", ""),
                "pitch_angle": "",
            }]
        else:
            feat_candidates = [{
                "id": "no_features",
                "name": profile.get("product_name") or "Core Capability",
                "headline": raw_feats_name,
                "description": profile.get("what_it_does", ""),
                "target_trigger": profile.get("problems_solved", ""),
                "pitch_angle": "",
            }]

    problem_corpus_terms = set(profile.get("problem_keywords") or [])
    problem_corpus_terms.update(_extract_meaningful_terms(profile.get("problems_solved", ""), min_len=4))

    ranked_features: List[Dict[str, Any]] = []
    max_company_scale = 20 + 15 + (10 if has_geo_filter else 0) + max_problem + max_cap  # always 85
    has_buyer_eval_context = prospect_eval is not None or ("prospects" in company_data)

    industry_label_terms = set()
    for _label in list(profile.get("target_industries") or []) + list(profile.get("explicit_industries") or []):
        industry_label_terms.update(_industry_terms_for(_label))
    ind_overlap_skip = industry_label_terms | {
        "retailer", "retailers", "wholesaler", "wholesalers", "distributor", "distributors",
        "brand", "brands", "merchant", "merchants", "chain", "chains", "store", "stores",
    }
    for feat in feat_candidates:
        f_name = feat.get("name", "")
        f_desc = feat.get("description", "")
        f_head = feat.get("headline", "")
        f_trig = feat.get("target_trigger", "")

        raw_cap = set(_extract_meaningful_terms(f"{f_name} {f_head} {f_desc} {profile.get('what_it_does', '')}"))
        raw_prob = set(_extract_meaningful_terms(f"{f_trig} {profile.get('problems_solved', '')} {' '.join(profile.get('potential_buyer_use_cases', []))}")) | problem_corpus_terms
        cap_terms = (raw_cap - ind_overlap_skip) or raw_cap
        prob_terms = (raw_prob - ind_overlap_skip) or raw_prob

        op_cap_terms: List[str] = []
        op_prob_terms: List[str] = []
        if is_not_found or not overview:
            cap_score = 0
            prob_score = 0
            matched_cap: List[str] = []
            matched_prob: List[str] = []
        else:
            matched_cap = [t for t in cap_terms if _term_matches_text(t, evidence_corpus)]
            matched_prob = [t for t in prob_terms if _term_matches_text(t, evidence_corpus)]
            cap_score = min(max_cap, 6 + len(matched_cap) * 5) if matched_cap else 0
            sig_bonus = 3 if buying_signals else 0
            prob_score = min(max_problem, 6 + len(matched_prob) * 5 + (sig_bonus if matched_prob else 0)) if matched_prob else 0
            op_signals = list(op_evidence.get("operating_signals") or [])
            strong_op_markers = {
                "retail store", "retail stores", "stores across", "outlets", "showrooms",
                "supermarket", "supermarkets", "hypermarket", "hypermarkets", "dark store", "dark stores",
                "warehouse", "warehouses", "distribution center", "distribution centers",
                "distribution hub", "distribution hubs", "fulfillment center", "fulfillment centers",
                "godown", "godowns", "cold storage", "distribution network", "supply chain",
                "wholesaler", "wholesale", "distributor", "distributors", "stockists",
                "stocking locations", "sales offices", "ict distribution",
                "skus", "sku", "merchandise", "apparel", "footwear", "grocery", "groceries",
                "inventory", "stockouts", "replenishment", "fmcg", "consumer goods",
            }
            has_strong_ops = any(sig in strong_op_markers for sig in op_signals)
            if (
                requires_operating_ev
                and has_operating_ev
                and not is_size_mismatch
                and (not profile.get("explicit_industries") or ind_score > 0)
                and (len(op_signals) >= 2 or has_strong_ops)
            ):
                if cap_score == 0:
                    cap_score = min(max_cap, 7 + min(5, len(op_signals) * 2))
                    op_cap_terms = op_signals[:4]
                if prob_score == 0 and (buying_signals or len(op_signals) >= 2 or has_strong_ops):
                    op_sig_bonus = 3 if buying_signals else 0
                    prob_score = min(max_problem, 6 + min(4, len(op_signals) * 2) + op_sig_bonus)
                    op_prob_terms = (
                        [f"{bs['signal_types'][0]} signal" for bs in buying_signals[:1] if bs.get("signal_types")]
                        + op_signals[:3]
                    )

        raw_company_pts = ind_score + cap_score + prob_score + profile_score + geo_score
        comp_pct = min(100, round(raw_company_pts * 100 / max(1, max_company_scale)))

        penalty = 0
        if is_not_found or src_count == 0:
            penalty = max(0, comp_pct - 10)
            capped_comp = min(10, comp_pct)
        elif profile.get("explicit_industries") and ind_score == 0:
            # Off-industry companies cannot pass high-fit threshold via generic text overlap
            capped_comp = min(45, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif prob_score == 0 and cap_score == 0:
            # Zero evidenced problem relevance AND zero capability match cannot yield inflated fit scores
            capped_comp = min(35, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif requires_operating_ev and not has_operating_ev:
            # Require physical inventory, stores, warehouses, or distribution operating evidence
            capped_comp = min(30, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif not company_identity_verified:
            # Unverified company identity/domain capped below qualification threshold
            capped_comp = min(49, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif fetched_pages_count == 0 and not buying_signals and (cap_score + prob_score) < 12:
            capped_comp = min(50, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif is_size_mismatch:
            # Confirmed headcount outside target size caps company fit below qualification threshold
            capped_comp = min(45, comp_pct)
            penalty = max(0, comp_pct - capped_comp)
        elif has_geo_filter and geo_score == 0:
            # Unconfirmed geographic fit caps score cleanly below high-confidence threshold
            capped_comp = min(max(30, comp_pct - 10), 59)
            penalty = max(0, comp_pct - capped_comp)
        else:
            capped_comp = min(100, comp_pct)

        if decision_maker_fit_score > 0:
            # Shared final-score formula (Phase 2B.5): 75% company fit + 25% buyer fit.
            overall_pct = combine_fit_scores(capped_comp, decision_maker_fit_score)
            if is_not_found or src_count == 0:
                overall_pct = min(10, overall_pct)
            elif profile.get("explicit_industries") and ind_score == 0:
                overall_pct = min(45, overall_pct)
            elif prob_score == 0 and cap_score == 0:
                overall_pct = min(32, overall_pct)
            elif requires_operating_ev and not has_operating_ev:
                overall_pct = min(25, overall_pct)
            elif not company_identity_verified:
                overall_pct = min(49, overall_pct)
            elif is_size_mismatch:
                overall_pct = min(45, overall_pct)
            elif has_geo_filter and geo_score == 0:
                overall_pct = min(59, overall_pct)
            if requires_operating_ev and not has_operating_ev:
                overall_pct = min(25, overall_pct)
            if is_size_mismatch:
                overall_pct = min(45, overall_pct)
        else:
            # High company score CANNOT auto-qualify without a verified decision-maker
            overall_pct = combine_fit_scores(
                capped_comp,
                0,
                zero_requirement_evidence=(prob_score == 0 and cap_score == 0),
            )
            if requires_operating_ev and not has_operating_ev:
                overall_pct = min(25, overall_pct)
            if is_size_mismatch:
                overall_pct = min(45, overall_pct)

        # Preserve fit_score on company-only calls (without prospects context)
        # while exposing overall buyer+company score whenever prospect/verification context is evaluated
        compat_fit = overall_pct if has_buyer_eval_context else capped_comp

        ranked_features.append({
            "feature": feat,
            "fit_score": int(compat_fit),
            "company_fit_score": int(capped_comp),
            "overall_qualification_score": int(overall_pct),
            "cap_score": cap_score,
            "prob_score": prob_score,
            "matched_cap": matched_cap,
            "matched_prob": matched_prob,
            "penalty": penalty,
        })

    ranked_features.sort(key=lambda s: (s["overall_qualification_score"], s["company_fit_score"]), reverse=True)
    top = ranked_features[0]
    top_feat = top["feature"]
    final_score = top["fit_score"]
    company_fit_score = top["company_fit_score"]
    overall_qualification_score = top["overall_qualification_score"]
    buyer_verified = bool(dm_score >= 8 and decision_maker_fit_score > 0)

    if is_not_found or src_count == 0:
        confidence = 0.1
        confidence_label = "INSUFFICIENT_EVIDENCE"
    else:
        conf_val = (
            0.15
            + (0.10 * min(3, src_count))
            + (0.18 if fetched_pages_count > 0 else 0.0)
            + (0.12 if company_identity_verified and has_verified_domain else 0.0)
            + (0.12 if buying_signals else 0.0)
            + (0.15 if dm_score >= 10 else (0.08 if dm_score >= 8 else 0.0))
        )
        # Strictly enforce evidence-based caps: NEVER HIGH on unverified company, unverified buyer, or zero problem/cap match
        if not company_identity_verified or not has_verified_domain:
            conf_val = min(conf_val, 0.45)
        if fetched_pages_count == 0:
            conf_val = min(conf_val, 0.48)
        if top["prob_score"] == 0 and top["cap_score"] == 0 and not buying_signals:
            conf_val = min(conf_val, 0.45)
        if not buyer_verified:
            conf_val = min(conf_val, 0.65)
        confidence = round(min(0.95, conf_val), 2)
        confidence_label = "HIGH" if confidence >= 0.75 else ("MEDIUM" if confidence >= 0.5 else "LOW")

    cap_reason = (
        f"Capability keywords matched {company_name}'s evidenced operations: {', '.join(sorted(top['matched_cap'])[:4])}."
        if top["matched_cap"] else "No strong product capability keyword match found in retrieved company evidence."
    )
    prob_reason = (
        f"Problem/need indicators aligned: {', '.join(sorted(top['matched_prob'])[:4])}."
        if top["matched_prob"] else "No explicit problem or operational need trigger verified in retrieved sources."
    )

    supporting_evidence = []
    for bs in buying_signals[:3]:
        supporting_evidence.append({
            "factor": "buying_signal:" + ",".join(bs["signal_types"]),
            "excerpt": bs["text"],
            "source_url": bs.get("source_url", ""),
            "source_title": bs.get("source_title", ""),
        })
    if not supporting_evidence:
        for gf in general_facts[:2]:
            supporting_evidence.append({
                "factor": "general_fact",
                "excerpt": gf["text"],
                "source_url": gf.get("source_url", ""),
                "source_title": gf.get("source_title", ""),
            })

    score_breakdown = {
        "problem_relevance": {"score": top["prob_score"], "max": max_problem, "reason": prob_reason},
        "product_capability_match": {"score": top["cap_score"], "max": max_cap, "reason": cap_reason},
        "industry_match": {
            "score": ind_score,
            "max": 20,
            "reason": ind_reason,
            "status": ind_eval.get("status", INDUSTRY_UNKNOWN),
            "confidence": ind_eval.get("confidence", 0.0),
            "verified": bool(ind_eval.get("verified", False)),
            "evidence": ind_eval.get("matched") or [],
        },
        "company_profile_match": {"score": profile_score, "max": 15, "reason": size_reason},
        "company_size_fit": {
            "status": size_eval.get("status", SIZE_UNKNOWN),
            "score": size_pts,
            "max": 5,
            "count": size_eval.get("count"),
            "min_employees": size_eval.get("min"),
            "max_employees": size_eval.get("max"),
            "source": size_eval.get("source", ""),
            "source_url": size_eval.get("source_url", ""),
            "confidence": size_eval.get("confidence", 0.0),
            "mandatory": size_eval.get("mandatory", False),
            "reason": size_eval.get("reason", ""),
        },
        "decision_maker_relevance": {
            "score": dm_score,
            "max": 15,
            "reason": dm_reason,
            "level": role_eval.get("level", ROLE_ALIGNMENT_NONE),
            "matched_target": role_eval.get("matched_target", ""),
            "functions": role_eval.get("functions", []),
            "seniority": role_eval.get("seniority", 0),
        },
        "buyer_function_plausibility": {
            "score": 0,
            "max": 0,
            "status": func_eval.get("status", BUYER_FUNCTION_UNKNOWN),
            "functions": func_eval.get("functions", []),
            "confidence": func_eval.get("confidence", 0.0),
            "reason": func_eval.get("reason", ""),
            "evidence": func_eval.get("evidence", []),
        },
        "geographic_fit": {
            "score": geo_score,
            "max": 10 if has_geo_filter else 0,
            "reason": geo_reason,
            "status": geo_eval.get("status", GEO_UNKNOWN),
            "confidence": geo_eval.get("confidence", 0.0),
            "verified": bool(geo_eval.get("verified", False)),
            "evidence": [
                {
                    "location": e.get("location"),
                    "source_url": e.get("source_url", ""),
                    "source_type": e.get("source_type", ""),
                    "confidence": e.get("confidence", 0.0),
                }
                for e in (geo_eval.get("evidence") or [])[:5]
            ],
        },
        "separated_scores": {
            "company_fit_score": company_fit_score,
            "decision_maker_fit_score": decision_maker_fit_score,
            "overall_qualification_score": overall_qualification_score,
        },
        # Backward-compatible diagnostic keys preserved cleanly
        "recent_buying_signals": {"score": sig_diag_score, "max": 15, "reason": sig_reason, "signals_count": len(buying_signals)},
        "evidence_quality": {"score": ev_diag_score, "max": 10, "reason": ev_reason},
        "missing_evidence_penalty": top["penalty"],
    }

    if is_not_found or src_count == 0:
        explanation = f"Insufficient verified evidence for {company_name} (score {final_score}/100, confidence {confidence_label})."
        relevance_reason = explanation
        recommended_hook = ""
    else:
        geo_part = f", Geography {geo_score}/10" if has_geo_filter else ""
        explanation = (
            f"Company {company_fit_score}/100 | Buyer {decision_maker_fit_score}/100 | "
            f"Overall {overall_qualification_score}/100 ({confidence_label} confidence): "
            f"Problem {top['prob_score']}/{max_problem}, Capability {top['cap_score']}/{max_cap}, "
            f"Industry {ind_score}/20, Profile {profile_score}/15, BuyerRole {dm_score}/15{geo_part}."
        )
        if buying_signals:
            sig_snippet = _clean_phrase_truncation(buying_signals[0]["text"], 85)
            feat_headline = _clean_phrase_truncation(top_feat.get("headline") or top_feat.get("name") or "", 90)
            relevance_reason = (
                f"{company_name} shows active buying/operational signal ('{sig_snippet}') matching "
                f"'{top_feat.get('name')}'. {explanation}"
            )
            recommended_hook = (
                f"Noticed {company_name}'s update: {sig_snippet}. "
                f"Our {top_feat.get('name')} helps address {feat_headline}."
            )
        else:
            relevance_reason = (
                f"Based on general company context for {company_name} (no recent buying signal confirmed), "
                f"'{top_feat.get('name')}' aligns partially. {explanation}"
            )
            recommended_hook = ""

    return {
        "matched_feature": top_feat,
        "fit_score": final_score,
        "company_fit_score": company_fit_score,
        "decision_maker_fit_score": decision_maker_fit_score,
        "overall_qualification_score": overall_qualification_score,
        "confidence": confidence,
        "confidence_label": confidence_label,
        "company_identity_verified": company_identity_verified,
        "buyer_verified": buyer_verified,
        "has_verified_domain": has_verified_domain,
        "has_operating_evidence": has_operating_ev,
        "requires_operating_evidence": requires_operating_ev,
        "size_mismatch": is_size_mismatch,
        "company_evidence_count": len(company_sources),
        "news_citation_count": len(news_sources),
        "news_citations": [
            {
                **dict(src),
                "source_category": classify_source_evidence_type(str(src.get("url") or ""), raw_domain, company_name),
            }
            for src in news_sources
        ],
        "size_evaluation": size_eval,
        "geography_evaluation": geo_eval,
        "industry_evaluation": ind_eval,
        "buyer_function_evaluation": func_eval,
        "role_alignment_evaluation": role_eval,
        "excluded": False,
        "exclusion_reason": "",
        "relevance_reason": relevance_reason,
        "recommended_hook": recommended_hook,
        "explanation": explanation,
        "score_breakdown": score_breakdown,
        "buying_signals": buying_signals,
        "general_facts": general_facts,
        "supporting_evidence": supporting_evidence,
        "all_features_ranked": [
            {
                "name": s["feature"].get("name"),
                "fit_score": s["fit_score"],
                "company_fit_score": s["company_fit_score"],
                "overall_qualification_score": s["overall_qualification_score"],
                "headline": s["feature"].get("headline"),
            }
            for s in ranked_features
        ],
    }


def is_media_or_publication_page(
    url: str,
    title: str = "",
    corpus: str = "",
    org_hint: str = "",
    schema_types: Optional[List[str]] = None,
) -> bool:
    """
    Detect news broadcasters, trade publications, blogs, and editorial articles so publisher
    brands are never mistakenly promoted as target buyer companies.
    """
    if is_aggregator_domain(url):
        return True
    stypes = {str(s).strip().lower() for s in (schema_types or [])}
    if stypes & {"newsmediaorganization", "newsarticle", "blog", "blogposting", "periodical"}:
        return True
    u_low = (url or "").lower()
    dom = normalize_domain(url)
    org_low = (org_hint or "").lower()
    title_low = (title or "").lower()
    if any(tok in org_low for tok in _PUBLICATION_NAME_WORDS) or any(tok in dom for tok in ("journal", "news", "media", "tv18", "magazine", "times", "herald", "tribune")):
        return True
    if any(marker in u_low for marker in _ARTICLE_URL_MARKERS) or re.search(r"-\d{6,}\.html?(?:$|\?)", u_low):
        # Article URLs should not auto-promote publisher site_name as the buyer
        if org_low and any(tok in title_low for tok in (" - " + org_low, " | " + org_low)):
            return True
        if not org_low or any(w in (corpus or "").lower()[:600] for w in ("published by", "subscribe", "newsletter", "editorial", "journalist", "correspondent")):
            return True
    return False


def is_qa_or_forum_url(url: str) -> bool:
    """Return True if URL belongs to a Q&A portal or user-generated discussion forum."""
    u = (url or "").strip()
    if not u:
        return False
    try:
        host = urlparse(u).netloc.lower()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return False
    return host in _QA_FORUM_DOMAINS or any(host.endswith("." + qd) for qd in _QA_FORUM_DOMAINS)


def classify_source_evidence_type(
    url: str,
    company_domain: str = "",
    company_name: str = "",
) -> str:
    """Distinguish first-party company website evidence from third-party news citations and profiles."""
    u = (url or "").strip()
    if not u:
        return "external_source"
    if is_qa_or_forum_url(u):
        return "qa_forum"
    if is_job_board_or_directory_url(u):
        return "job_board"
    if is_individual_linkedin_profile_url(u) or "linkedin.com/company" in u.lower():
        return "professional_profile"
    u_dom = normalize_domain(u)
    c_dom = normalize_domain(company_domain)
    if u_dom and not is_aggregator_domain(u_dom):
        if (c_dom and (u_dom == c_dom or u_dom.endswith("." + c_dom))) or (
            company_name and _domain_matches_company(company_name, u_dom)
        ):
            return "company_website"
    if is_media_or_publication_page(u) or is_aggregator_domain(u_dom):
        return "news_citation"
    return "external_source"


def _product_targets_operator_buyers(product_profile: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    """
    Determine whether the active product sells software/tools to physical or commerce operators
    (retailers, wholesalers, distributors, e-commerce sellers, FMCG, manufacturers),
    vs agencies/software-houses/3PL logistics carriers themselves.
    """
    prof = product_profile or {}
    inds_low = " ".join(prof.get("explicit_industries") or prof.get("target_industries") or []).lower()
    prod_body = " ".join([
        str(prof.get("what_it_does") or ""),
        str(prof.get("problems_solved") or ""),
        str(prof.get("ideal_customer_profile") or ""),
        str(prof.get("product_category") or ""),
        " ".join(prof.get("relevant_keywords") or []),
    ]).lower()

    operator_markers = (
        "retail", "retailer", "retailers", "wholesale", "wholesaler", "wholesalers",
        "distributor", "distributors", "ecommerce", "e-commerce", "fmcg",
        "consumer goods", "store", "stores", "warehouse", "warehouses",
        "inventory", "stock", "replenishment", "stockout", "merchandise",
    )
    software_product_markers = (
        "software", "saas", "ai-powered", "platform", "app", "system",
        "automation", "forecasting", "replenishment", "inventory management",
    )
    targets_physical_operators = any(m in inds_low or m in prod_body for m in operator_markers)
    # Only allow 3PL / software vendor companies if product explicitly sells to 3PLs or software agencies
    targets_3pl_explicitly = any(
        t in str(prof.get("ideal_customer_profile") or "").lower() + " " + str(prof.get("what_it_does") or "").lower()
        for t in ("3pl", "third-party logistics", "freight broker", "logistics provider", "fulfillment provider")
    )
    targets_software_explicitly = bool(
        prof.get("explicit_industries")
        and not any(op in inds_low for op in ("retail", "wholesale", "fmcg", "consumer goods", "ecommerce", "e-commerce", "healthcare", "dental"))
        and any(sw in inds_low for sw in ("software", "saas", "cloud", "developer", "it services"))
    )
    is_inventory_software = bool(
        targets_physical_operators
        and any(sw in prod_body for sw in software_product_markers)
        and any(inv in prod_body for inv in ("inventory", "stock", "stockout", "replenishment", "warehouse"))
        and not targets_software_explicitly
    )
    return {
        "is_operator_target": bool(targets_physical_operators and not targets_software_explicitly),
        "requires_physical_operations": bool(targets_physical_operators and not targets_software_explicitly),
        "is_inventory_software": is_inventory_software,
        "allow_3pl_providers": targets_3pl_explicitly,
        "allow_software_vendors": targets_software_explicitly,
    }


def is_non_target_vendor_or_intermediary(
    company_name: str,
    url_or_domain: str = "",
    overview_or_corpus: str = "",
    product_profile: Optional[Dict[str, Any]] = None,
    schema_types: Optional[List[str]] = None,
    source_urls: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Exclude non-buyer entities dynamically:
      - Inventory/WMS/ERP SaaS vendors
      - 3PL / third-party logistics & on-demand fulfillment service providers
      - Consultants / advisory & implementation agencies
      - Directories, B2B distributor marketplaces & franchise portals
      - Media publishers & trade magazines
    """
    prof = product_profile or {}
    op_flags = _product_targets_operator_buyers(prof)
    name_low = (company_name or "").strip().lower()
    dom = normalize_domain(url_or_domain)
    all_urls = [u for u in ([url_or_domain] + list(source_urls or [])) if u]
    urls_low = " ".join(str(u).lower() for u in all_urls)
    corpus_low = f"{name_low} {dom} {overview_or_corpus or ''}".lower()

    sw_reason = is_software_vendor_for_non_software_buyer(
        company_name=company_name,
        overview_or_corpus=corpus_low,
        product_profile=prof,
        schema_types=schema_types,
    )
    if sw_reason:
        return sw_reason

    irrel_reason = is_irrelevant_service_provider(
        company_name=company_name,
        overview_or_corpus=corpus_low,
        product_profile=prof,
    )
    if irrel_reason:
        return irrel_reason

    # Directories, franchise portals & distributor marketplaces
    portal_url_hit = any(
        m in urls_low
        for m in ("franchiseindia", "/franchise", "/directory/", "/distributors/", "/dealer-network")
    )
    portal_text_markers = (
        "franchise opportunities",
        "franchise portal",
        "franchise directory",
        "start a franchise",
        "business opportunities",
        "find distributors",
        "distributor directory",
        "dealer directory",
        "submit your product",
        "network of direct store delivery distributors",
        "retail distribution portal",
        "b2b marketplace portal",
        "franchise news and business ideas",
    )
    portal_name_hit = (
        ("franchise" in name_low and any(k in corpus_low for k in ("franchise", "franchisor", "franchisee", "portal", "magazine", "opportunities", "business ideas")))
        or ("checkout" in name_low and "distributor" in corpus_low and "network" in corpus_low)
        or any(k in name_low for k in ("directory", "marketplace", "franchise portal"))
    )
    if portal_url_hit or portal_name_hit or any(pm in corpus_low for pm in portal_text_markers):
        return f"Excluded directory/franchise portal/aggregator '{company_name}' (not a direct product-owning buyer)."

    # 3PL / third-party warehousing & logistics service providers (selling storage/fulfillment to other brands)
    if op_flags["is_operator_target"] and not op_flags["allow_3pl_providers"]:
        third_party_logistics_markers = (
            "3pl",
            "third-party logistics",
            "third party logistics",
            "on-demand warehousing",
            "digital warehousing",
            "warehousing partner",
            "fulfillment partner",
            "fulfillment services for",
            "order fulfillment service",
            "ecommerce fulfillment for brands",
            "warehouse network for",
            "design your distribution network",
            "contract logistics",
            "logistics service provider",
            "freight forwarding",
            "freight broker",
            "shipping aggregator",
            "courier aggregator",
            "storage and fulfillment",
        )
        tpl_hits = sum(1 for m in third_party_logistics_markers if m in corpus_low)
        has_retail_or_brand_ownership = any(
            own in corpus_low
            for own in ("our retail stores", "brick-and-mortar stores", "fmcg brand", "consumer brand", "sells groceries", "sells apparel", "exclusive brand outlets")
        )
        is_explicit_logistics_carrier = bool(
            (dom and any(tok in dom for tok in ("logistics", "transport", "freight", "cargo")))
            or re.search(r"\b(?:logistics|transportation|freight|cargo|courier|parcel)\b", name_low)
        )
        if (tpl_hits >= 1 or is_explicit_logistics_carrier) and not has_retail_or_brand_ownership:
            return f"Excluded logistics/3PL/transportation carrier '{company_name}' (provides freight/logistics services rather than buying buyer-side inventory software)."

    # Consultants & advisory firms (unless consulting is explicitly targeted)
    explicit_str = " ".join(prof.get("explicit_industries") or []).lower()
    if not any(c in explicit_str for c in ("consulting", "consultancy", "advisory", "agency")):
        consultant_markers = (
            "consulting firm", "management consulting", "supply chain consulting",
            "retail consulting", "advisory firm", "advisory services",
            "erp implementation partner", "implementation consultancy",
        )
        if any(cm in corpus_low for cm in consultant_markers):
            return f"Excluded consulting/advisory firm '{company_name}' (service provider rather than target buyer)."

    # Publishers / trade media magazines (match strictly against candidate's own domain/schema, never citing articles)
    if dom and is_aggregator_domain(dom):
        return f"Excluded media/aggregator domain '{dom}' ('{company_name}')."
    own_stypes = {str(s).strip().lower() for s in (schema_types or [])}
    if own_stypes & {"newsmediaorganization", "periodical"}:
        return f"Excluded news/periodical publisher '{company_name}' ({dom or 'media schema'})."
    for src_u in all_urls:
        src_dom = normalize_domain(src_u)
        if src_u and dom and src_dom == dom and is_media_or_publication_page(
            src_u, company_name, corpus_low, org_hint=company_name, schema_types=schema_types
        ):
            # Only treat own domain as media publisher if domain/name/schema clearly indicates publication
            is_pub_brand = (
                any(w in name_low for w in _PUBLICATION_NAME_WORDS)
                or any(tok in dom for tok in ("journal", "news", "media", "tv18", "magazine", "times", "herald", "tribune"))
                or bool(own_stypes & {"newsmediaorganization", "newsarticle", "blog", "blogposting", "periodical"})
            )
            if is_pub_brand:
                return f"Excluded media/publication source '{company_name}' ({dom})."

    return None


def assess_operating_buyer_evidence(
    evidence_corpus: str,
    product_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Verify concrete first-party operating evidence (stores, warehouses, physical inventory,
    or wholesale/retail distribution operations) for inventory/merchandise-focused products.
    """
    prof = product_profile or {}
    op_flags = _product_targets_operator_buyers(prof)
    requires_ops = op_flags["is_inventory_software"]
    low = (evidence_corpus or "").lower()
    if not requires_ops:
        return {
            "requires_operating_evidence": False,
            "has_operating_evidence": True,
            "operating_signals": [],
        }

    # Strip non-first-party software/blog/3PL advice phrasing before scanning for operator assets
    cleaned = re.sub(
        r"\b(?:inventory\s+management\s+software|warehouse\s+management\s+(?:system|software)|"
        r"on-demand\s+warehousing|3\s+ways\s+to\s+design\s+your\s+distribution\s+network|"
        r"fulfillment\s+for\s+brands|third-party\s+logistics|franchise\s+opportunities)\b",
        " ",
        low,
    )
    operating_markers = (
        "retail store", "retail stores", "stores across", "outlets", "retail outlets", "showrooms",
        "supermarket", "supermarkets", "hypermarket", "hypermarkets", "dark store", "dark stores",
        "warehouse", "warehouses", "warehousing", "distribution center", "distribution centers",
        "distribution hub", "distribution hubs", "fulfillment center", "fulfillment centers",
        "godown", "godowns", "cold storage", "depots", "depot", "cfa",
        "distribution network", "supply chain", "stocking location", "stocking locations",
        "stocking point", "stocking points", "sales office", "sales offices", "branch offices",
        "channel partner", "channel partners", "ict distribution", "ict distributor",
        "it distribution", "it distributor", "tech distribution", "pan-india distribution",
        "pan india distribution", "authorized distributor", "authorised distributor",
        "regional distributor", "national distributor", "product distribution",
        "distribution business", "distribution partner", "wholesaler", "wholesale",
        "distributor", "distributors", "stockists", "dealers", "dealer network", "resellers",
        "ecommerce", "e-commerce", "d2c brand", "online store", "fmcg",
        "consumer goods", "consumer brand", "merchandise", "skus", "sku",
        "apparel", "footwear", "grocery", "groceries", "stockouts", "replenishment",
        "inventory", "inventory movement", "order fulfillment", "orders served", "stores",
    )
    matched = [
        m for m in operating_markers
        if re.search(rf"\b{re.escape(m)}\b", cleaned)
    ]
    return {
        "requires_operating_evidence": True,
        "has_operating_evidence": len(matched) >= 1,
        "operating_signals": matched[:8],
    }


def evaluate_stage1_candidate_relevance(
    cand: Dict[str, Any],
    cand_corpus: str,
    product_profile: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, int, str]:
    """
    Evaluate Stage 1 candidate relevance, geography alignment, and operating evidence.
    Returns (is_relevant, pre_relevance_score, rejection_reason_or_empty).
    """
    profile = product_profile or {}
    ind_targets = [
        str(x).strip().lower()
        for x in (profile.get("explicit_industries") or profile.get("target_industries") or [])
        if str(x).strip()
    ]
    explicit_inds = bool(profile.get("explicit_industries"))
    ind_terms: List[str] = []
    for ind in ind_targets:
        for tok in _extract_meaningful_terms(ind, min_len=3):
            if tok not in ind_terms:
                ind_terms.append(tok)

    prob_terms: List[str] = []
    for kw in (profile.get("problem_keywords") or []) + (profile.get("relevant_keywords") or []):
        for tok in _extract_meaningful_terms(str(kw), min_len=3):
            if tok not in prob_terms:
                prob_terms.append(tok)
    for feat in (profile.get("main_features") or [])[:4]:
        if isinstance(feat, dict):
            ftext = f"{feat.get('name', '')} {feat.get('headline', '')} {feat.get('target_trigger', '')}"
            for tok in _extract_meaningful_terms(ftext, min_len=3):
                if tok not in prob_terms:
                    prob_terms.append(tok)
    prob_terms = prob_terms[:20]

    geos = [str(g).strip() for g in (profile.get("target_geography") or []) if str(g).strip()]
    size_cfg = _parse_company_size_constraints(str(profile.get("explicit_company_size") or ""))

    dom = str(cand.get("domain") or "").strip().lower()
    urls = [str(u) for u in (cand.get("source_urls") or []) if u]
    evs = cand.get("supporting_evidence") or []
    corpus_low = " ".join([
        str(cand.get("company_name") or cand.get("name") or ""),
        str(cand.get("industry") or cand.get("category") or ""),
        str(cand.get("why_potential_buyer") or ""),
        dom,
        " ".join(f"{e.get('title', '')} {e.get('snippet', '')}" for e in evs if isinstance(e, dict)),
        cand_corpus or "",
    ]).lower()

    score = 0
    if cand.get("org_verified") or cand.get("domain_verified"):
        score += 28
    elif cand.get("has_official_domain") and dom and not is_aggregator_domain(dom):
        score += 18

    if cand.get("discovery_method") == "LIVE_WEB_SEARCH_AND_PAGE_EXTRACTION":
        score += 8
    if cand.get("llm_validated"):
        score += 6
    score += 4 * min(4, len(evs))

    non_agg_urls = [
        u for u in urls
        if not is_aggregator_domain(u) and "news.google.com" not in u.lower()
    ]
    if urls and not non_agg_urls and not cand.get("has_official_domain"):
        score -= 10

    prob_hits = sum(1 for tok in prob_terms if _term_matches_text(tok, corpus_low))
    score += min(35, prob_hits * 10)

    ind_hits = sum(1 for tok in ind_terms if _term_matches_text(tok, corpus_low))
    if ind_hits > 0:
        score += min(20, 12 + ind_hits * 4)
    elif explicit_inds:
        score -= 15

    # Physical inventory / stores / warehouse / retail / distribution operating evidence check
    op_ev = assess_operating_buyer_evidence(corpus_low, profile)
    if op_ev["requires_operating_evidence"]:
        if op_ev["has_operating_evidence"]:
            score += 24
        else:
            score -= 25

    # Geographic fit & foreign-parent mismatch check
    geo_mismatch_msg = None
    geo_hit = not geos
    if geos:
        ev_sources = [{"url": u} for u in urls]
        geo_mismatch_msg = _detect_foreign_or_parent_geo_mismatch(dom, corpus_low, geos, ev_sources)
        if geo_mismatch_msg:
            score -= 35
            geo_hit = False
        else:
            geo_hit = any(
                (
                    _term_matches_text(g.strip().lower(), corpus_low)
                    or g.strip().lower() in dom
                    or (g.strip().lower() == "india" and bool(dom and (dom.endswith(".in") or dom.endswith(".co.in"))))
                    or any(
                        re.search(rf"\b{re.escape(cm)}\b", corpus_low)
                        for cm in _COUNTRY_CITY_AND_LOCALE_MARKERS.get(g.strip().lower(), ())
                    )
                )
                for g in geos
                if g.strip()
            )
            if geo_hit:
                score += 14
            else:
                # Penalize foreign market cues when target geography (e.g. India) is absent
                foreign_country_cues = (
                    "united states", "usa", "florida", "california", "new york", "texas",
                    "nation's largest", "united kingdom", "london", "germany", "berlin", "canada",
                )
                if any(fc in corpus_low for fc in foreign_country_cues):
                    geo_mismatch_msg = f"Foreign geography cue without {', '.join(geos)} alignment."
                    score -= 35

    # Employee size compatibility & enterprise-scale penalty when targeting SMBs (10-500)
    if size_cfg.get("has_constraint") and (size_cfg.get("min_emp") is not None or size_cfg.get("max_emp") is not None):
        counts = _extract_employee_counts(corpus_low)
        min_e = size_cfg.get("min_emp")
        max_e = size_cfg.get("max_emp")
        if counts:
            in_range = any(
                (min_e is None or cnt >= min_e) and (max_e is None or cnt <= max_e)
                for cnt in counts
            )
            if in_range:
                score += 15
            else:
                score -= 40
        elif max_e is not None and max_e <= 1000 and (
            re.search(r"\b(?:[1-9],?\d{3}\+?)\s+(?:stores|outlets|employees|staff)\b", corpus_low)
            or any(g_cue in corpus_low for g_cue in ("fortune 500", "fortune global", "multinational", "tech giant", "worldwide"))
        ):
            score -= 35

    # Target buyer role evidence in Stage 1 snippets (e.g. Head of Supply Chain appointment)
    buyer_roles_low = [str(r).strip().lower() for r in (profile.get("target_buyer_roles") or []) if str(r).strip()]
    for br in buyer_roles_low:
        br_tokens = [tok for tok in re.findall(r"[a-z0-9]{3,}", br) if tok not in {"and", "the", "for", "head", "chief", "officer"}]
        if br in corpus_low or (br_tokens and len(br_tokens) >= 2 and all(t in corpus_low for t in br_tokens)):
            score += 18
            break

    # Determine Stage 1 pre-filtering decision
    if prob_hits == 0 and ind_hits == 0 and not op_ev["has_operating_evidence"]:
        return False, int(score), "Zero verified industry, problem, or capability relevance in Stage 1 evidence."
    if explicit_inds and ind_hits == 0 and not op_ev["has_operating_evidence"]:
        return False, int(score), "Off-industry candidate with zero target industry or operating evidence match."
    if op_ev["requires_operating_evidence"] and not op_ev["has_operating_evidence"] and prob_hits == 0:
        return False, int(score), "Lacks verified physical store, warehouse, or distribution operating evidence."
    if geo_mismatch_msg:
        return False, int(score), geo_mismatch_msg
    return True, int(score), ""


def rank_candidates_by_product_relevance(
    candidates: List[Dict[str, Any]],
    product_profile: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Rank discovered company candidates deterministically by product relevance,
    physical operations evidence, official website ownership, geography, and employee size
    before investing Stage 2 budget in deep research.
    """
    profile = product_profile or {}
    scored: List[Dict[str, Any]] = []
    for cand in candidates or []:
        c = dict(cand)
        _, score, _ = evaluate_stage1_candidate_relevance(c, "", profile)
        c["pre_relevance_score"] = int(score)
        scored.append(c)

    scored.sort(
        key=lambda c: (
            int(c.get("pre_relevance_score", 0)),
            1 if (c.get("org_verified") or c.get("domain_verified")) else 0,
            1 if c.get("has_official_domain") else 0,
            len(c.get("supporting_evidence") or []),
        ),
        reverse=True,
    )
    return scored


def _detect_foreign_or_parent_geo_mismatch(
    raw_domain: str,
    evidence_corpus: str,
    geo_targets: List[str],
    usable_sources: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Detect when evidence points to a foreign subsidiary domain or a global parent
    without verified local operating details in the configured target geography.
    """
    dom = (raw_domain or "").lower()
    src_urls_low = " ".join(str(s.get("url") or "").lower() for s in usable_sources)
    for g in geo_targets:
        g_low = g.strip().lower()
        sig = _GEO_COUNTRY_SIGNATURES.get(g_low)
        if not sig:
            continue
        pos_markers, foreign_markers = sig
        has_local_domain = any(dom.endswith(m) or m in dom for m in pos_markers if m.startswith(".")) or g_low in dom
        has_foreign_domain = any(
            (m.startswith(".") and (dom.endswith(m) or any(f"{m}/" in str(s.get("url") or "").lower() or normalize_domain(str(s.get("url") or "")).endswith(m) for s in usable_sources)))
            or (not m.startswith(".") and dom.endswith(m))
            for m in foreign_markers
        )
        if has_foreign_domain and not has_local_domain:
            return f"Domain '{raw_domain}' indicates a non-{g} foreign entity rather than the {g} operating unit."
        hq_match = re.search(r"headquartered\s+in\s+([a-z][a-z\s]{2,25})", evidence_corpus)
        hq_phrase = hq_match.group(1) if hq_match else ""
        locale_cities = _COUNTRY_CITY_AND_LOCALE_MARKERS.get(g_low, ())
        hq_is_local = bool(hq_phrase and (g_low in hq_phrase or any(cm in hq_phrase for cm in locale_cities)))
        hq_outside = bool(hq_match and not hq_is_local)
        has_global_parent_cue = any(p in evidence_corpus for p in ("global parent", "parent company", "worldwide across"))
        if (
            not has_local_domain
            and (hq_outside or has_global_parent_cue)
            and f"{g_low} operations" not in evidence_corpus
            and f"stores in {g_low}" not in evidence_corpus
            and f"warehouses in {g_low}" not in evidence_corpus
            and f"{g_low} ltd" not in evidence_corpus
            and f"{g_low} limited" not in evidence_corpus
        ):
            if not re.search(rf"\b(?:in|across)\s+{re.escape(g_low)}\b", evidence_corpus) and g_low not in src_urls_low:
                return f"Evidence reflects a global parent without verified {g} operating entity details."
    return None


def _parse_company_size_constraints(size_text: str) -> Dict[str, Any]:
    """Parse numeric employee ranges and SMB/mid-market/enterprise constraints from target_company_size."""
    raw = (size_text or "").strip()
    low = raw.lower()
    min_emp: Optional[int] = None
    max_emp: Optional[int] = None
    range_m = re.search(r"(\d[\d,]*)\s*[-–—to]+\s*(\d[\d,]*)\s*(?:employees|staff|people)?", low)
    if range_m:
        try:
            min_emp = int(range_m.group(1).replace(",", ""))
            max_emp = int(range_m.group(2).replace(",", ""))
        except ValueError:
            min_emp, max_emp = None, None
    elif "smb" in low or "small and medium" in low:
        min_emp, max_emp = 10, 500
    elif "mid-market" in low:
        min_emp, max_emp = 50, 2000
    elif "enterprise" in low and "smb" not in low:
        min_emp, max_emp = 500, None
    return {
        "has_constraint": bool(raw),
        "min_emp": min_emp,
        "max_emp": max_emp,
        "raw": raw,
    }


def _extract_employee_counts(corpus_low: str) -> List[int]:
    """Extract explicitly evidenced employee/headcount numbers from web text."""
    counts: List[int] = []
    for m in re.finditer(
        r"\b(?:over\s+|more\s+than\s+)?(\d{1,3}(?:,\d{3})+|\d{2,6})\s*\+?\s*(?:employees|staff|team members|workforce|associates|full-?time)\b",
        corpus_low,
    ):
        try:
            val = int(m.group(1).replace(",", ""))
            if 2 <= val <= 5_000_000:
                counts.append(val)
        except ValueError:
            continue
    for km in re.finditer(
        r"\b(\d{1,4}(?:\.\d+)?)\s*k\+?\s*(?:employees|staff|team members|workforce|associates)\b",
        corpus_low,
    ):
        try:
            val = int(float(km.group(1)) * 1000)
            if 2 <= val <= 5_000_000:
                counts.append(val)
        except ValueError:
            continue
    return counts
