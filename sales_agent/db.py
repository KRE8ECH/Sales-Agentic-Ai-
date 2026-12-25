import sqlite3
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
from urllib.parse import urlparse
from sales_agent.config import config

DEMO_LEADS_DATA = {
    "founder": {
        "name": "Alex Rivera",
        "company": "KiteFlow AI",
        "role": "Founder & CEO",
        "email": "alex@kiteflow.ai",
        "industry": "Developer Tools & AI",
        "dossier": {
            "company_overview": "KiteFlow AI builds autonomous QA and regression testing agents for high-velocity software engineering teams.",
            "search_status": "DEMO_REALISTIC_CONTEXT",
            "search_warning": None,
            "facts": [
                {
                    "fact": "Raised $4.2M Seed funding led by Amplify Partners in January 2025 to scale autonomous test execution.",
                    "source_url": "https://techcrunch.com/2025/01/kiteflow-seed",
                    "source_title": "TechCrunch: KiteFlow AI Secures $4.2M Seed"
                },
                {
                    "fact": "Surpassed 12,000 GitHub stars and 50 enterprise pilots within 4 months of releasing their open-source SDK.",
                    "source_url": "https://github.com/kiteflow-ai/agent-sdk",
                    "source_title": "GitHub: KiteFlow Open Source Agent SDK"
                },
                {
                    "fact": "Keynote speaker at AI Engineer World's Fair on multi-agent test evaluation and deterministic LLM CI/CD.",
                    "source_url": "https://ai.engineer/talks/alex-rivera",
                    "source_title": "AI Engineer World's Fair 2025 Session Roster"
                },
                {
                    "fact": "Currently expanding founding engineering and solutions architecture teams in San Francisco and remotely.",
                    "source_url": "https://kiteflow.ai/careers",
                    "source_title": "KiteFlow AI Careers Portal"
                }
            ],
            "role_priorities": [
                "Acquiring high-intent engineering leads and enterprise design partners.",
                "Balancing product engineering roadmap with founder-led sales outreach."
            ],
            "potential_pain_points": [
                "Limited bandwidth to manually personalize outreach to prospective CTOs and VP Eng prospects.",
                "High noise-to-signal ratio from generic cold inbound."
            ],
            "tailored_hooks": [
                "Congratulating on the $4.2M Amplify Partners seed round and explosive GitHub momentum.",
                "Connecting on scaling outbound enterprise developer relationships without hiring an army of SDRs."
            ],
            "confidence_score": 0.95
        }
    },
    "hr": {
        "name": "Maya Patel",
        "company": "Lumina Health",
        "role": "Chief People Officer",
        "email": "maya.patel@luminahealth.com",
        "industry": "HealthTech & Digital Health",
        "dossier": {
            "company_overview": "Lumina Health provides digital healthcare operations and tele-health infrastructure across hospitals and clinics.",
            "search_status": "DEMO_REALISTIC_CONTEXT",
            "search_warning": None,
            "facts": [
                {
                    "fact": "Scaled distributed organization from 140 to 380 employees across 12 countries over the past 14 months.",
                    "source_url": "https://luminahealth.com/press/global-growth",
                    "source_title": "Lumina Press: Scaling Global Workforce"
                },
                {
                    "fact": "Named among Top 50 Healthcare HR Leaders 2024 for pioneering transparent remote compensation and mobility tracks.",
                    "source_url": "https://healthcare-executive.org/top-hr-leaders",
                    "source_title": "Healthcare Executive: 2024 HR Leaders"
                },
                {
                    "fact": "Partnered with premier medical networks to launch clinician wellness and retention programs.",
                    "source_url": "https://luminahealth.com/news/clinical-partnerships",
                    "source_title": "Lumina Health Newsroom"
                },
                {
                    "fact": "Rolling out unified engineering and clinical hiring standards for upcoming Q3 expansion.",
                    "source_url": "https://linkedin.com/pulse/lumina-talent-scaling",
                    "source_title": "LinkedIn Pulse: Talent Scaling at Lumina"
                }
            ],
            "role_priorities": [
                "Accelerating technical and clinical recruitment while maintaining high hiring bar.",
                "Reducing recruiter manual workload and improving candidate outreach conversion."
            ],
            "potential_pain_points": [
                "Recruiters spending hours writing repetitive cold candidate emails.",
                "Maintaining authentic communication at rapid scale."
            ],
            "tailored_hooks": [
                "Acknowledging the recent 140 to 380 employee scaling milestone.",
                "Discussing how automated yet authentic outreach reduces recruiter coordination fatigue."
            ],
            "confidence_score": 0.95
        }
    },
    "cto": {
        "name": "Marcus Sterling",
        "company": "Apex Payments",
        "role": "Chief Technology Officer",
        "email": "marcus.sterling@apexpayments.io",
        "industry": "Fintech & Payments Infrastructure",
        "dossier": {
            "company_overview": "Apex Payments builds high-throughput, low-latency transaction processing APIs and multi-currency ledgers.",
            "search_status": "DEMO_REALISTIC_CONTEXT",
            "search_warning": None,
            "facts": [
                {
                    "fact": "Completed zero-downtime multi-region cloud migration processing 45M daily transactions at sub-15ms latency.",
                    "source_url": "https://apexpayments.io/engineering/ledger-architecture",
                    "source_title": "Apex Engineering Blog: Zero Downtime Ledger"
                },
                {
                    "fact": "Achieved Level 1 PCI-DSS and SOC 2 Type II re-certification across AWS and GCP infrastructure.",
                    "source_url": "https://apexpayments.io/security/compliance-2025",
                    "source_title": "Apex Security & Compliance Report"
                },
                {
                    "fact": "Open-sourced high-throughput event streaming connector for Kafka and Apache Flink with over 2,000 forks.",
                    "source_url": "https://github.com/apexpayments/flink-kafka-connector",
                    "source_title": "GitHub: Apex Flink Kafka Connector"
                },
                {
                    "fact": "Announced direct settlement API integration with major international banking rails.",
                    "source_url": "https://fintechnews.com/apex-stripe-integration",
                    "source_title": "FinTech News: Apex Payments International Rail Expansion"
                }
            ],
            "role_priorities": [
                "Ensuring 99.999% system uptime and sub-15ms transaction execution under high load.",
                "Automating infrastructure operations and evaluating mission-critical technology partners."
            ],
            "potential_pain_points": [
                "Inundated with generic, spammy sales emails that show zero understanding of payments architecture.",
                "Strict compliance and vendor vetting requirements."
            ],
            "tailored_hooks": [
                "Commending their zero-downtime ledger migration architecture.",
                "Reaching out with zero fluff, acknowledging their 45M daily transaction scale."
            ],
            "confidence_score": 0.95
        }
    }
}

DEFAULT_PRODUCT_FEATURES = [
    {
        "id": "feat_rag_recon",
        "name": "Autonomous RAG Market Recon",
        "headline": "Real-Time Company & Leadership Intelligence",
        "description": "Scrapes DuckDuckGo live web search to verify executive leadership, recent funding milestones, and product announcements before outreach.",
        "target_trigger": "Companies scaling AI infrastructure, launching hardware, or expanding leadership teams.",
        "pitch_angle": "Cite verified public news with 100% accuracy to establish instant executive credibility."
    },
    {
        "id": "feat_direct_email",
        "name": "1-Click Direct Email Dispatch",
        "headline": "Native Gmail & Mailto Workflow Without API Keys",
        "description": "Instant handoff to Gmail Compose or local mail client with pre-filled verified prospect addresses, tailored subject lines, and formatted copy.",
        "target_trigger": "High-velocity sales teams, founders, and SDRs tired of SMTP setup hurdles and deliverability penalties.",
        "pitch_angle": "Empower your team to review and dispatch outreach in 1-click directly from their authentic inbox with high deliverability."
    },
    {
        "id": "feat_crm_state_machine",
        "name": "Finite State Pipeline Governance",
        "headline": "Zero-Loss Lead Progression & Compliance Tracking",
        "description": "Strict state transitions (Discovered → Researched → Drafted → Approved → In Sequence → Converted) preventing duplicate touches.",
        "target_trigger": "Enterprise teams losing track of prospect touchpoints or requiring strict human authorization before sending.",
        "pitch_angle": "Gain total audit transparency with an immutable reasoning trail and mandatory human authorization checkpoints for every touch."
    },
    {
        "id": "feat_cadence_sequencer",
        "name": "Multi-Touch Cadence Sequencer",
        "headline": "Omnichannel Email & LinkedIn Cadence Scheduling",
        "description": "Orchestrates multi-day follow-up touches (Observation, Light Engagement, Case Study Proof, Polite Breakup) with adaptive delay controls.",
        "target_trigger": "B2B SaaS companies with multi-stakeholder deals requiring persistent, respectful multi-week follow-up.",
        "pitch_angle": "Keep prospects engaged across 4 progressive touches without manual tracking."
    }
]

def invalidate_discovery_caches() -> None:
    """
    Clear search and page caches whenever product settings change.

    Cached queries/pages were produced for the previous product & ICP configuration, so
    reusing them would carry stale settings into a new discovery run.
    """
    try:
        from sales_agent.search.duckduckgo import DuckDuckGoSearchTool

        DuckDuckGoSearchTool.clear_cache()
    except Exception:
        pass
    try:
        from sales_agent.search.web_fetcher import SafeWebFetcher

        SafeWebFetcher.clear_cache()
    except Exception:
        pass


class Database:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.db_path
        self.init_db()

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
        except Exception:
            pass
        return conn

    def init_db(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("PRAGMA journal_mode = WAL")
            except Exception:
                pass
            
            # Settings Table for "My Product"
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """)

            # Leads Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT,
                company TEXT NOT NULL,
                role TEXT,
                linkedin_url TEXT,
                industry TEXT,
                status TEXT DEFAULT 'NEW',
                current_touch INTEGER DEFAULT 0,
                next_touch_date TEXT,
                research_dossier TEXT,
                created_at TEXT,
                updated_at TEXT
            )
            """)

            # Sequence Touches Table (default AWAITING_APPROVAL)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS touches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                touch_number INTEGER NOT NULL,
                channel TEXT NOT NULL,
                subject TEXT,
                content TEXT NOT NULL,
                researched_evidence_used TEXT,
                status TEXT DEFAULT 'AWAITING_APPROVAL',
                sent_at TEXT,
                created_at TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads (id)
            )
            """)

            # Inbound Replies Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                in_response_to_touch INTEGER,
                reply_text TEXT NOT NULL,
                classification TEXT,
                confidence REAL,
                sentiment TEXT,
                extracted_intent TEXT,
                received_at TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads (id)
            )
            """)

            # Decision Audit Logs Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS decision_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                stage TEXT NOT NULL,
                decision TEXT NOT NULL,
                reasoning TEXT NOT NULL,
                metadata_json TEXT,
                timestamp TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads (id)
            )
            """)

            # Autonomous Discovery Runs Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS discovery_runs (
                run_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                product_name TEXT,
                settings_snapshot_json TEXT,
                queries_json TEXT,
                search_results_retrieved INTEGER DEFAULT 0,
                unique_companies_discovered INTEGER DEFAULT 0,
                companies_researched INTEGER DEFAULT 0,
                companies_discovered INTEGER DEFAULT 0,
                decision_makers_identified INTEGER DEFAULT 0,
                qualified_added INTEGER DEFAULT 0,
                manual_review_count INTEGER DEFAULT 0,
                rejected_count INTEGER DEFAULT 0,
                duplicates_skipped INTEGER DEFAULT 0,
                drafts_created INTEGER DEFAULT 0,
                llm_status TEXT DEFAULT '',
                warnings_json TEXT,
                created_at TEXT,
                completed_at TEXT
            )
            """)

            # Autonomous Discovery Evaluated Candidates Table (QUALIFIED / MANUAL_REVIEW / REJECTED / DUPLICATE_SKIPPED)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS discovery_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                company_name TEXT NOT NULL,
                domain TEXT,
                website TEXT,
                industry TEXT,
                geography TEXT,
                company_size TEXT,
                prospect_name TEXT,
                prospect_role TEXT,
                email TEXT,
                email_status TEXT DEFAULT 'NOT_PROVIDED',
                linkedin_url TEXT,
                qualification_status TEXT NOT NULL,
                decision_reason TEXT,
                fit_score INTEGER DEFAULT 0,
                company_fit_score INTEGER DEFAULT 0,
                decision_maker_fit_score INTEGER DEFAULT 0,
                overall_qualification_score INTEGER DEFAULT 0,
                score_breakdown_json TEXT,
                verification_json TEXT,
                evidence_json TEXT,
                source_urls_json TEXT,
                provenance_json TEXT,
                lead_id INTEGER,
                touch_id INTEGER,
                created_at TEXT
            )
            """)

            # Discovery Work Items: persists every selected company before sequential research.
            # This is deliberately separate from discovery_candidates, which only contains
            # completed qualification decisions.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS discovery_work_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                company_key TEXT NOT NULL,
                company_name TEXT NOT NULL,
                domain TEXT,
                source_url TEXT,
                source_provider TEXT,
                source_type TEXT,
                stage_status TEXT NOT NULL,
                qualification_status TEXT,
                candidate_id INTEGER,
                failure_reason TEXT,
                created_at TEXT,
                updated_at TEXT,
                started_at TEXT,
                completed_at TEXT,
                UNIQUE(run_id, company_key)
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_discovery_work_items_run_stage
            ON discovery_work_items(run_id, stage_status, id)
            """)

            # Idempotent non-destructive schema migrations for existing SQLite databases
            cursor.execute("PRAGMA table_info(leads)")
            existing_lead_cols = {row[1] for row in cursor.fetchall()}
            migration_cols = [
                ("email_status", "TEXT DEFAULT 'NOT_PROVIDED'"),
                ("discovery_run_id", "TEXT"),
                ("fit_score", "INTEGER"),
                ("qualification_status", "TEXT"),
                ("product_settings_snapshot", "TEXT"),
                ("discovery_source_urls", "TEXT"),
            ]
            for col_name, col_def in migration_cols:
                if col_name not in existing_lead_cols:
                    cursor.execute(f"ALTER TABLE leads ADD COLUMN {col_name} {col_def}")

            cursor.execute("PRAGMA table_info(discovery_runs)")
            existing_run_cols = {row[1] for row in cursor.fetchall()}
            run_migration_cols = [
                ("search_results_retrieved", "INTEGER DEFAULT 0"),
                ("unique_companies_discovered", "INTEGER DEFAULT 0"),
                ("companies_researched", "INTEGER DEFAULT 0"),
                ("llm_status", "TEXT DEFAULT ''"),
            ]
            for col_name, col_def in run_migration_cols:
                if col_name not in existing_run_cols:
                    cursor.execute(f"ALTER TABLE discovery_runs ADD COLUMN {col_name} {col_def}")

            cursor.execute("PRAGMA table_info(discovery_candidates)")
            existing_cand_cols = {row[1] for row in cursor.fetchall()}
            cand_migration_cols = [
                ("company_fit_score", "INTEGER DEFAULT 0"),
                ("decision_maker_fit_score", "INTEGER DEFAULT 0"),
                ("overall_qualification_score", "INTEGER DEFAULT 0"),
            ]
            for col_name, col_def in cand_migration_cols:
                if col_name not in existing_cand_cols:
                    cursor.execute(f"ALTER TABLE discovery_candidates ADD COLUMN {col_name} {col_def}")

            # Set default product settings if not existing
            cursor.execute("SELECT COUNT(*) FROM settings")
            if cursor.fetchone()[0] == 0:
                defaults = [
                    ("product_name", "OutreachIQ"),
                    ("what_it_does", "AI assistant that researches enterprise leads and drafts personalized multi-touch sequences"),
                    ("product_description", "AI assistant that researches enterprise leads and drafts personalized multi-touch sequences"),
                    ("sender_name", "Alex Rivera"),
                    ("company_name", "NextGen Solutions"),
                    ("calendly_link", "https://cal.com/nextgen/demo"),
                    ("product_features", json.dumps(DEFAULT_PRODUCT_FEATURES)),
                    ("problems_solved", ""),
                    ("ideal_customer_profile", ""),
                    ("target_industries", ""),
                    ("target_geography", ""),
                    ("target_company_size", ""),
                    ("target_buyer_roles", ""),
                    ("excluded_entities", ""),
                    ("excluded_industries", ""),
                    ("excluded_companies", ""),
                    ("relevant_keywords", ""),
                    ("min_fit_score", "60"),
                    ("gemini_model", "gemini-3.8-flash"),
                ]
                cursor.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", defaults)

            conn.commit()

    # Product Settings operations
    def get_product_settings(self) -> Dict[str, Any]:
        from sales_agent.search.product_intelligence import sanitize_product_features

        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT key, value FROM settings")
            rows = cursor.fetchall()
            raw_db = {row["key"]: row["value"] for row in rows}
            settings = {
                "product_name": "OutreachIQ",
                "what_it_does": "AI assistant that researches enterprise leads and drafts personalized multi-touch sequences",
                "product_description": "AI assistant that researches enterprise leads and drafts personalized multi-touch sequences",
                "sender_name": "Alex Rivera",
                "company_name": "NextGen Solutions",
                "calendly_link": "",
                "problems_solved": "",
                "ideal_customer_profile": "",
                "target_industries": "",
                "target_geography": "",
                "target_company_size": "",
                "target_buyer_roles": "",
                "excluded_entities": "",
                "excluded_industries": "",
                "excluded_companies": "",
                "relevant_keywords": "",
                "min_fit_score": "60",
                "gemini_model": "gemini-3.8-flash",
            }
            for k, v in raw_db.items():
                settings[k] = v
            # Keep product_description and what_it_does synchronized cleanly
            if settings.get("what_it_does") and not settings.get("product_description"):
                settings["product_description"] = settings["what_it_does"]
            elif settings.get("product_description") and not settings.get("what_it_does"):
                settings["what_it_does"] = settings["product_description"]
            try:
                settings["min_fit_score"] = str(max(0, min(100, int(str(settings.get("min_fit_score", "60")).strip() or 60))))
            except Exception:
                settings["min_fit_score"] = "60"
            if str(settings.get("gemini_model") or "").strip() == "gemini-2.0-flash":
                settings["gemini_model"] = "gemini-3.8-flash"

            raw_feats = raw_db.get("product_features") if "product_features" in raw_db else None
            cleaned_feats, _, _ = sanitize_product_features(
                settings,
                raw_feats,
                default_features=DEFAULT_PRODUCT_FEATURES,
            )
            settings["product_features"] = json.dumps(cleaned_feats)
            return settings

    def save_product_settings(self, settings: Dict[str, Any]):
        from sales_agent.search.product_intelligence import (
            is_default_outreachiq_product,
            sanitize_product_features,
        )

        normalized = dict(settings or {})
        if "product_description" in normalized and "what_it_does" not in normalized:
            normalized["what_it_does"] = normalized["product_description"]
        elif "what_it_does" in normalized and "product_description" not in normalized:
            normalized["product_description"] = normalized["what_it_does"]
        if "min_fit_score" in normalized:
            try:
                normalized["min_fit_score"] = max(0, min(100, int(str(normalized["min_fit_score"]).strip() or 60)))
            except Exception:
                normalized["min_fit_score"] = 60

        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT key, value FROM settings")
            existing_db = {row["key"]: row["value"] for row in cursor.fetchall()}

            merged_preview = {**existing_db, **{k: (json.dumps(v) if isinstance(v, (list, dict)) else str(v if v is not None else "")) for k, v in normalized.items()}}
            old_name = str(existing_db.get("product_name") or "").strip().lower()
            new_name_supplied = "product_name" in normalized
            new_name = str(normalized.get("product_name") or "").strip().lower() if new_name_supplied else old_name
            name_changed = bool(new_name_supplied and old_name and new_name and new_name != old_name)

            if "product_features" in normalized:
                cleaned_feats, _, _ = sanitize_product_features(
                    merged_preview,
                    normalized["product_features"],
                    default_features=DEFAULT_PRODUCT_FEATURES,
                )
                normalized["product_features"] = json.dumps(cleaned_feats)
            else:
                if name_changed and not is_default_outreachiq_product(merged_preview):
                    # Changing product name without supplying features never retains previous product's defaults/pillars
                    normalized["product_features"] = "[]"
                elif "product_features" in existing_db and not is_default_outreachiq_product(merged_preview):
                    cleaned_feats, _, _ = sanitize_product_features(
                        merged_preview,
                        existing_db.get("product_features"),
                        default_features=DEFAULT_PRODUCT_FEATURES,
                    )
                    normalized["product_features"] = json.dumps(cleaned_feats)

            for k, v in normalized.items():
                if isinstance(v, (list, dict)):
                    val_str = json.dumps(v)
                else:
                    val_str = str(v if v is not None else "")
                cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, val_str))
            conn.commit()

        # Product settings changed: previous search/page cache entries belong to the old ICP.
        invalidate_discovery_caches()

    # Lead operations
    def create_lead(
        self,
        name: str,
        company: str,
        role: str = "",
        email: str = "",
        linkedin_url: str = "",
        industry: str = "",
        email_status: Optional[str] = None,
        discovery_run_id: Optional[str] = None,
        fit_score: Optional[int] = None,
        qualification_status: Optional[str] = None,
        product_settings_snapshot: Optional[Dict[str, Any]] = None,
        discovery_source_urls: Optional[List[str]] = None,
    ) -> int:
        from sales_agent.verification import validate_email_address
        ev = validate_email_address(email)
        resolved_email = ev["email"]
        resolved_email_status = email_status or ev["status"]
        now = datetime.utcnow().isoformat()
        snap_str = json.dumps(product_settings_snapshot, ensure_ascii=False) if product_settings_snapshot else None
        urls_str = json.dumps(discovery_source_urls, ensure_ascii=False) if discovery_source_urls else None

        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO leads (
                    name, email, email_status, company, role, linkedin_url, industry,
                    status, current_touch, discovery_run_id, fit_score,
                    qualification_status, product_settings_snapshot, discovery_source_urls,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'NEW', 0, ?, ?, ?, ?, ?, ?, ?)
            """, (
                name, resolved_email, resolved_email_status, company, role,
                linkedin_url, industry, discovery_run_id, fit_score,
                qualification_status, snap_str, urls_str, now, now
            ))
            conn.commit()
            return cursor.lastrowid

    def get_lead(self, lead_id: int) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
            row = cursor.fetchone()
            if row:
                lead = dict(row)
                if lead["research_dossier"]:
                    try:
                        lead["research_dossier"] = json.loads(lead["research_dossier"])
                    except Exception:
                        pass
                return lead
            return None

    def list_leads(self) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM leads ORDER BY updated_at DESC")
            rows = cursor.fetchall()
            results = []
            for row in rows:
                lead = dict(row)
                if lead["research_dossier"]:
                    try:
                        lead["research_dossier"] = json.loads(lead["research_dossier"])
                    except Exception:
                        pass
                results.append(lead)
            return results

    def update_lead_status(self, lead_id: int, status: str, current_touch: Optional[int] = None, next_touch_date: Optional[str] = None):
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if current_touch is not None:
                cursor.execute("""
                    UPDATE leads 
                    SET status = ?, current_touch = ?, next_touch_date = ?, updated_at = ?
                    WHERE id = ?
                """, (status, current_touch, next_touch_date, now, lead_id))
            else:
                cursor.execute("""
                    UPDATE leads 
                    SET status = ?, next_touch_date = COALESCE(?, next_touch_date), updated_at = ?
                    WHERE id = ?
                """, (status, next_touch_date, now, lead_id))
            conn.commit()

    def save_research_dossier(self, lead_id: int, dossier: Dict[str, Any]):
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE leads 
                SET research_dossier = ?, status = 'DRAFT_PENDING', updated_at = ?
                WHERE id = ?
            """, (json.dumps(dossier, ensure_ascii=False), now, lead_id))
            conn.commit()

    # Touch operations
    def save_touch(self, lead_id: int, touch_number: int, channel: str, subject: str, content: str, evidence: str) -> int:
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO touches (lead_id, touch_number, channel, subject, content, researched_evidence_used, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'AWAITING_APPROVAL', ?)
            """, (lead_id, touch_number, channel, subject, content, evidence, now))
            conn.commit()
            return cursor.lastrowid

    def update_lead_email(self, lead_id: int, email: str) -> Dict[str, Any]:
        """Update a lead's email address without inventing or auto-correcting."""
        from sales_agent.verification import validate_email_address
        ev = validate_email_address(email)
        if ev["status"] == "INVALID":
            raise ValueError(f"Invalid email address '{ev['email']}': {ev['reason']}")
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE leads SET email = ?, email_status = ?, updated_at = ? WHERE id = ?",
                (ev["email"], ev["status"], now, lead_id),
            )
            conn.commit()
        return ev

    def find_duplicate_lead(
        self,
        name: str,
        company: str,
        email: str = "",
        domain: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Detect whether a prospect already exists in leads:
          1. Exact match by valid normalized email when provided.
          2. Normalized person name + normalized company name (or company domain) when email is absent.
        Never mutates existing leads.
        """
        from sales_agent.search.product_intelligence import normalize_company_name, normalize_domain
        from sales_agent.verification import validate_email_address

        ev = validate_email_address(email)
        target_email = ev["email"].lower() if ev["is_valid"] else ""
        target_name_clean = " ".join((name or "").lower().split())
        for prefix in ("dr. ", "dr ", "mr. ", "mr ", "ms. ", "ms ", "mrs. ", "mrs ", "prof. ", "prof "):
            if target_name_clean.startswith(prefix):
                target_name_clean = target_name_clean[len(prefix):].strip()
        target_comp_norm = normalize_company_name(company or "")
        target_dom = normalize_domain(domain or "")

        for existing in self.list_leads():
            ex_email = (existing.get("email") or "").strip().lower()
            if target_email and ex_email and target_email == ex_email:
                return existing

            ex_name = " ".join((existing.get("name") or "").lower().split())
            for prefix in ("dr. ", "dr ", "mr. ", "mr ", "ms. ", "ms ", "mrs. ", "mrs ", "prof. ", "prof "):
                if ex_name.startswith(prefix):
                    ex_name = ex_name[len(prefix):].strip()

            if not (target_name_clean and ex_name and target_name_clean == ex_name):
                continue

            ex_comp_norm = normalize_company_name(existing.get("company") or "")
            if target_comp_norm and ex_comp_norm and (
                target_comp_norm == ex_comp_norm
                or (len(target_comp_norm) >= 4 and len(ex_comp_norm) >= 4 and (target_comp_norm in ex_comp_norm or ex_comp_norm in target_comp_norm))
            ):
                return existing

            if target_dom:
                ex_dossier = existing.get("research_dossier")
                ex_dom = ""
                if isinstance(ex_dossier, dict):
                    ex_dom = normalize_domain(ex_dossier.get("domain") or ex_dossier.get("website") or "")
                if ex_dom and target_dom == ex_dom:
                    return existing
        return None

    # Discovery Run & Candidate Tracking
    def create_discovery_run(
        self,
        run_id: str,
        product_name: str,
        settings_snapshot: Dict[str, Any],
        queries: List[str],
    ) -> None:
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO discovery_runs (
                    run_id, status, product_name, settings_snapshot_json, queries_json, created_at
                ) VALUES (?, 'RUNNING', ?, ?, ?, ?)
            """, (
                run_id,
                product_name,
                json.dumps(settings_snapshot or {}, ensure_ascii=False),
                json.dumps(queries or [], ensure_ascii=False),
                now,
            ))
            conn.commit()

    def complete_discovery_run(
        self,
        run_id: str,
        status: str,
        counts: Dict[str, Any],
        warnings: Optional[List[str]] = None,
    ) -> None:
        now = datetime.utcnow().isoformat()
        unique_cnt = int(
            counts.get("unique_companies_discovered", counts.get("companies_discovered", 0)) or 0
        )
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE discovery_runs
                SET status = ?,
                    search_results_retrieved = ?,
                    unique_companies_discovered = ?,
                    companies_researched = ?,
                    companies_discovered = ?,
                    decision_makers_identified = ?,
                    qualified_added = ?,
                    manual_review_count = ?,
                    rejected_count = ?,
                    duplicates_skipped = ?,
                    drafts_created = ?,
                    llm_status = ?,
                    warnings_json = ?,
                    completed_at = ?
                WHERE run_id = ?
            """, (
                status,
                int(counts.get("search_results_retrieved", 0) or 0),
                unique_cnt,
                int(counts.get("companies_researched", unique_cnt) or 0),
                unique_cnt,
                int(counts.get("decision_makers_identified", 0) or 0),
                int(counts.get("qualified_added", 0) or 0),
                int(counts.get("manual_review_count", 0) or 0),
                int(counts.get("rejected_count", 0) or 0),
                int(counts.get("duplicates_skipped", 0) or 0),
                int(counts.get("drafts_created", 0) or 0),
                str(counts.get("llm_status", "") or ""),
                json.dumps(warnings or [], ensure_ascii=False),
                now,
                run_id,
            ))
            conn.commit()

    def add_discovery_candidate(self, candidate: Dict[str, Any]) -> int:
        now = datetime.utcnow().isoformat()
        fit_val = int(candidate.get("fit_score", 0) or 0)
        comp_fit = int(candidate.get("company_fit_score", fit_val) or 0)
        dm_fit = int(candidate.get("decision_maker_fit_score", 0) or 0)
        overall_fit = int(candidate.get("overall_qualification_score", fit_val) or 0)
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO discovery_candidates (
                    run_id, company_name, domain, website, industry, geography, company_size,
                    prospect_name, prospect_role, email, email_status, linkedin_url,
                    qualification_status, decision_reason, fit_score,
                    company_fit_score, decision_maker_fit_score, overall_qualification_score,
                    score_breakdown_json, verification_json, evidence_json,
                    source_urls_json, provenance_json, lead_id, touch_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                candidate.get("run_id", ""),
                candidate.get("company_name", ""),
                candidate.get("domain", ""),
                candidate.get("website", ""),
                candidate.get("industry", ""),
                candidate.get("geography", ""),
                candidate.get("company_size", ""),
                candidate.get("prospect_name", ""),
                candidate.get("prospect_role", ""),
                candidate.get("email", "NOT_PROVIDED") or "NOT_PROVIDED",
                candidate.get("email_status", "NOT_PROVIDED"),
                candidate.get("linkedin_url", ""),
                candidate.get("qualification_status", "MANUAL_REVIEW"),
                candidate.get("decision_reason", ""),
                fit_val,
                comp_fit,
                dm_fit,
                overall_fit,
                json.dumps(candidate.get("score_breakdown", {}), ensure_ascii=False),
                json.dumps(candidate.get("verification", {}), ensure_ascii=False),
                json.dumps(candidate.get("evidence", {}), ensure_ascii=False),
                json.dumps(candidate.get("source_urls", []), ensure_ascii=False),
                json.dumps(candidate.get("provenance", {}), ensure_ascii=False),
                candidate.get("lead_id"),
                candidate.get("touch_id"),
                now,
            ))
            conn.commit()
            return cursor.lastrowid

    # Discovery work items: one row per selected company, persisted before research starts.
    WORK_ITEM_STAGES = {
        "DISCOVERED",
        "RESEARCHING",
        "RESEARCHED",
        "FAILED",
        "INTERRUPTED",
    }

    @staticmethod
    def _normalize_work_domain(value: Any) -> str:
        raw = str(value or "").strip().lower()
        if not raw:
            return ""
        if "://" in raw:
            try:
                raw = (urlparse(raw).hostname or "").lower()
            except Exception:
                raw = ""
        if raw.startswith("www."):
            raw = raw[4:]
        return raw.rstrip(".")

    @classmethod
    def discovery_work_identity(cls, company_name: Any, domain: Any = "") -> str:
        """Return the stable normalized key for a company work item."""
        name = " ".join(str(company_name or "").strip().lower().split())
        dom = cls._normalize_work_domain(domain)
        return f"{name}|{dom}" if dom else name

    def create_discovery_work_items(
        self,
        run_id: str,
        items: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Persist selected company identities as DISCOVERED before research begins.

        Uses INSERT OR IGNORE on (run_id, company_key), so retries and duplicate
        source candidates are non-destructive and idempotent.
        """
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            for item in items or []:
                company_name = str(item.get("company_name") or item.get("name") or "").strip()
                if not company_name:
                    continue
                domain = self._normalize_work_domain(item.get("domain") or item.get("website") or "")
                source_urls = item.get("source_urls") or []
                source_url = str(item.get("source_url") or (source_urls[0] if source_urls else "") or "").strip()
                if not domain and source_url:
                    domain = self._normalize_work_domain(source_url)
                company_key = self.discovery_work_identity(company_name, domain)
                cursor.execute("""
                    INSERT OR IGNORE INTO discovery_work_items (
                        run_id, company_key, company_name, domain, source_url,
                        source_provider, source_type, stage_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'DISCOVERED', ?, ?)
                """, (
                    run_id,
                    company_key,
                    company_name,
                    domain,
                    source_url,
                    str(item.get("source_provider") or ""),
                    str(item.get("source_type") or ""),
                    now,
                    now,
                ))
            conn.commit()
            cursor.execute(
                "SELECT * FROM discovery_work_items WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_discovery_work_items(self, run_id: str) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM discovery_work_items WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_discovery_work_item(self, work_item_id: int) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM discovery_work_items WHERE id = ?", (int(work_item_id),))
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_discovery_work_item(
        self,
        work_item_id: int,
        stage_status: str,
        failure_reason: Optional[str] = None,
        candidate_id: Optional[int] = None,
        qualification_status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Move one work item through its lifecycle without touching candidate rows."""
        status = str(stage_status or "").strip().upper()
        if status not in self.WORK_ITEM_STAGES:
            raise ValueError(f"Unsupported discovery work-item stage '{stage_status}'.")
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM discovery_work_items WHERE id = ?", (int(work_item_id),))
            existing = cursor.fetchone()
            if not existing:
                return None
            started_at = existing["started_at"]
            if status == "RESEARCHING" and not started_at:
                started_at = now
            completed_at = existing["completed_at"]
            if status in {"RESEARCHED", "FAILED", "INTERRUPTED"}:
                completed_at = completed_at or now
            cursor.execute("""
                UPDATE discovery_work_items
                SET stage_status = ?,
                    failure_reason = ?,
                    candidate_id = COALESCE(?, candidate_id),
                    qualification_status = COALESCE(?, qualification_status),
                    updated_at = ?,
                    started_at = ?,
                    completed_at = ?
                WHERE id = ?
            """, (
                status,
                failure_reason,
                candidate_id,
                qualification_status,
                now,
                started_at,
                completed_at,
                int(work_item_id),
            ))
            conn.commit()
            cursor.execute("SELECT * FROM discovery_work_items WHERE id = ?", (int(work_item_id),))
            return dict(cursor.fetchone())

    def mark_discovery_work_items_interrupted(self, run_id: str, reason: str = "Discovery run interrupted") -> List[Dict[str, Any]]:
        """Mark only actively-researching items INTERRUPTED; unstarted items stay DISCOVERED."""
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE discovery_work_items
                SET stage_status = 'INTERRUPTED',
                    failure_reason = ?,
                    updated_at = ?,
                    completed_at = COALESCE(completed_at, ?)
                WHERE run_id = ? AND stage_status = 'RESEARCHING'
            """, (reason, now, now, run_id))
            conn.commit()
            cursor.execute(
                "SELECT * FROM discovery_work_items WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def mark_discovery_work_items_failed(self, run_id: str, reason: str) -> List[Dict[str, Any]]:
        """Mark actively-researching items FAILED when the run raises a non-interrupt error."""
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE discovery_work_items
                SET stage_status = 'FAILED',
                    failure_reason = ?,
                    updated_at = ?,
                    completed_at = COALESCE(completed_at, ?)
                WHERE run_id = ? AND stage_status = 'RESEARCHING'
            """, (reason, now, now, run_id))
            conn.commit()
            cursor.execute(
                "SELECT * FROM discovery_work_items WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def _hydrate_discovery_run(self, row: Any) -> Dict[str, Any]:
        item = dict(row)
        for jf, default in (
            ("settings_snapshot_json", {}),
            ("queries_json", []),
            ("warnings_json", []),
        ):
            raw = item.get(jf)
            key = jf[:-5]
            try:
                item[key] = json.loads(raw) if raw else default
            except Exception:
                item[key] = default
        legacy_comp = int(item.get("companies_discovered") or 0)
        if (item.get("unique_companies_discovered") or 0) == 0 and legacy_comp > 0:
            item["unique_companies_discovered"] = legacy_comp
        else:
            item["unique_companies_discovered"] = int(item.get("unique_companies_discovered") or 0)
        if (item.get("companies_researched") or 0) == 0 and legacy_comp > 0:
            item["companies_researched"] = legacy_comp
        else:
            item["companies_researched"] = int(item.get("companies_researched") or 0)
        item["search_results_retrieved"] = int(item.get("search_results_retrieved") or 0)
        item["llm_status"] = item.get("llm_status") or ""
        return item

    def _hydrate_discovery_candidate(self, row: Any) -> Dict[str, Any]:
        item = dict(row)
        for jf, default in (
            ("score_breakdown_json", {}),
            ("verification_json", {}),
            ("evidence_json", {}),
            ("source_urls_json", []),
            ("provenance_json", {}),
        ):
            raw = item.get(jf)
            key = jf[:-5]
            try:
                item[key] = json.loads(raw) if raw else default
            except Exception:
                item[key] = default
        sep = item.get("score_breakdown", {}).get("separated_scores") or {}
        if item.get("company_fit_score") is None or (item.get("company_fit_score") == 0 and sep.get("company_fit_score")):
            item["company_fit_score"] = int(sep.get("company_fit_score", item.get("fit_score") or 0) or 0)
        if item.get("decision_maker_fit_score") is None:
            item["decision_maker_fit_score"] = int(sep.get("decision_maker_fit_score", 0) or 0)
        if item.get("overall_qualification_score") is None or (item.get("overall_qualification_score") == 0 and item.get("fit_score")):
            item["overall_qualification_score"] = int(sep.get("overall_qualification_score", item.get("fit_score") or 0) or 0)
        return item

    def get_discovery_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        clean_id = (run_id or "").strip()
        if not clean_id:
            return None
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM discovery_runs WHERE run_id = ?", (clean_id,))
            row = cursor.fetchone()
            return self._hydrate_discovery_run(row) if row else None

    def get_latest_discovery_run(self, completed_only: bool = True) -> Optional[Dict[str, Any]]:
        """
        Return the most recently completed discovery run using reliable timestamp ordering
        with a stable rowid tie-breaker. Falls back to latest row only if completed_only=False.
        """
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if completed_only:
                cursor.execute(
                    """
                    SELECT * FROM discovery_runs
                    WHERE UPPER(COALESCE(status, '')) NOT IN ('RUNNING', 'MANUAL_QUEUE')
                    ORDER BY COALESCE(NULLIF(completed_at, ''), created_at) DESC,
                             created_at DESC,
                             rowid DESC
                    LIMIT 1
                    """
                )
            else:
                cursor.execute(
                    """
                    SELECT * FROM discovery_runs
                    ORDER BY COALESCE(NULLIF(completed_at, ''), created_at) DESC,
                             created_at DESC,
                             rowid DESC
                    LIMIT 1
                    """
                )
            row = cursor.fetchone()
            return self._hydrate_discovery_run(row) if row else None

    def list_discovery_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM discovery_runs
                ORDER BY COALESCE(NULLIF(completed_at, ''), created_at) DESC,
                         created_at DESC,
                         rowid DESC
                LIMIT ?
                """,
                (int(limit),),
            )
            return [self._hydrate_discovery_run(r) for r in cursor.fetchall()]

    def get_discovery_candidates(
        self,
        run_id: Optional[str] = None,
        qualification_status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if qualification_status is not None:
            clauses.append("qualification_status = ?")
            params.append(qualification_status)
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT * FROM discovery_candidates{where_sql} ORDER BY id DESC LIMIT ?",
                (*params, int(limit)),
            )
            return [self._hydrate_discovery_candidate(r) for r in cursor.fetchall()]

    def get_discovery_candidate_by_identity(
        self,
        company_name: str,
        prospect_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve the most recent persisted discovery candidate for a company/prospect identity."""
        def _norm(value: Any) -> str:
            return " ".join(str(value or "").strip().lower().split())

        cn = _norm(company_name)
        if not cn:
            return None
        pn = _norm(prospect_name)
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM discovery_candidates ORDER BY id DESC")
            for row in cursor.fetchall():
                item = dict(row)
                if _norm(item.get("company_name")) != cn:
                    continue
                if pn and _norm(item.get("prospect_name")) != pn:
                    continue
                return self._hydrate_discovery_candidate(row)
        return None

    def get_discovery_candidate(self, candidate_id: int) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM discovery_candidates WHERE id = ?", (candidate_id,))
            row = cursor.fetchone()
            return self._hydrate_discovery_candidate(row) if row else None

    def mark_candidate_promoted(self, candidate_id: int, lead_id: int, touch_id: Optional[int] = None) -> None:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE discovery_candidates
                SET qualification_status = 'QUALIFIED',
                    decision_reason = COALESCE(decision_reason, '') || ' [Promoted via manual review]',
                    lead_id = ?,
                    touch_id = ?
                WHERE id = ?
            """, (lead_id, touch_id, candidate_id))
            conn.commit()

    def validate_touch_approval(self, touch_id: int) -> Dict[str, Any]:
        """Run pre-approval safety validation without changing database state."""
        from sales_agent.verification import validate_touch_for_approval
        touch = self.get_touch(touch_id)
        if not touch:
            raise ValueError(f"Touch #{touch_id} not found.")
        lead = self.get_lead(touch["lead_id"])
        if not lead:
            raise ValueError(f"Lead #{touch['lead_id']} not found.")
        settings = self.get_product_settings()
        return validate_touch_for_approval(
            lead=lead,
            touch=touch,
            dossier=lead.get("research_dossier") if isinstance(lead.get("research_dossier"), dict) else {},
            settings=settings,
        )

    def approve_and_send_touch(self, touch_id: int) -> Dict[str, Any]:
        """Human approval action: validates safety gates before marking touch SENT."""
        from sales_agent.verification import validate_touch_for_approval
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM touches WHERE id = ?", (touch_id,))
            touch_row = cursor.fetchone()
            if not touch_row:
                raise ValueError(f"Touch #{touch_id} not found.")
            touch = dict(touch_row)

        lead = self.get_lead(touch["lead_id"])
        if not lead:
            raise ValueError(f"Lead #{touch['lead_id']} not found.")
        settings = self.get_product_settings()
        validation = validate_touch_for_approval(
            lead=lead,
            touch=touch,
            dossier=lead.get("research_dossier") if isinstance(lead.get("research_dossier"), dict) else {},
            settings=settings,
        )
        if not validation.get("approved_to_send"):
            reason = "; ".join(validation.get("critical_failures") or ["Pre-approval validation failed."])
            self.log_decision(
                lead_id=touch["lead_id"],
                stage="APPROVAL",
                decision="APPROVAL_BLOCKED",
                reasoning=f"Blocked approval for Touch #{touch['touch_number']}: {reason}",
                metadata={"touch_id": touch_id, "validation": validation},
            )
            raise ValueError(f"Approval blocked: {reason}")

        with self.get_connection() as conn:
            cursor = conn.cursor()
            # Update touch status
            cursor.execute("""
                UPDATE touches SET status = 'SENT', sent_at = ? WHERE id = ?
            """, (now, touch_id))

            # Update lead state
            cursor.execute("""
                UPDATE leads SET status = 'IN_SEQUENCE', current_touch = ?, updated_at = ? WHERE id = ?
            """, (touch["touch_number"], now, touch["lead_id"]))

            conn.commit()

            touch["status"] = "SENT"
            touch["sent_at"] = now
            touch["validation"] = validation

        # Log human approval in audit logs
        self.log_decision(
            lead_id=touch["lead_id"],
            stage="APPROVAL",
            decision="TOUCH_APPROVED_AND_SENT",
            reasoning=f"Human user approved Touch #{touch['touch_number']} ({touch['channel'].upper()}) after passing all pre-approval safety checks. Simulated dispatch recorded.",
            metadata={"touch_id": touch_id, "subject": touch.get("subject", ""), "validation_status": validation.get("status")}
        )

        return touch

    def get_touch(self, touch_id: int) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM touches WHERE id = ?", (touch_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_touches_for_lead(self, lead_id: int) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM touches WHERE lead_id = ? ORDER BY touch_number ASC", (lead_id,))
            return [dict(row) for row in cursor.fetchall()]

    # Reply operations
    def record_reply(self, lead_id: int, reply_text: str, in_response_to: int, classification: str, confidence: float, sentiment: str, intent: str) -> int:
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO replies (lead_id, in_response_to_touch, reply_text, classification, confidence, sentiment, extracted_intent, received_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (lead_id, in_response_to, reply_text, classification, confidence, sentiment, intent, now))
            conn.commit()
            return cursor.lastrowid

    def get_replies_for_lead(self, lead_id: int) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM replies WHERE lead_id = ? ORDER BY received_at ASC", (lead_id,))
            return [dict(row) for row in cursor.fetchall()]

    # Decision Log operations
    def log_decision(self, lead_id: int, stage: str, decision: str, reasoning: str, metadata: Optional[Dict[str, Any]] = None):
        now = datetime.utcnow().isoformat()
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO decision_logs (lead_id, stage, decision, reasoning, metadata_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (lead_id, stage, decision, reasoning, meta_str, now))
            conn.commit()

    def get_decision_logs(self, lead_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if lead_id:
                cursor.execute("SELECT * FROM decision_logs WHERE lead_id = ? ORDER BY timestamp DESC", (lead_id,))
            else:
                cursor.execute("SELECT * FROM decision_logs ORDER BY timestamp DESC")
            rows = cursor.fetchall()
            logs = []
            for row in rows:
                item = dict(row)
                if item["metadata_json"]:
                    try:
                        item["metadata_json"] = json.loads(item["metadata_json"])
                    except Exception:
                        pass
                logs.append(item)
            return logs

    def get_discovery_run_diagnostics(self, run_id: str) -> Dict[str, Any]:
        """Return the structured diagnostics persisted with a discovery run.

        Discovery runs store their structured-provider diagnostics in the AUTONOMOUS_DISCOVERY
        decision log (metadata_json). This reads them back so review/retrieval can report
        partial provider failures instead of exposing only the run row. Older runs have no such
        log entry and simply return an empty dict; nothing is fabricated.
        """
        clean_id = (run_id or "").strip()
        if not clean_id:
            return {}
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT metadata_json FROM decision_logs WHERE stage = ? AND decision LIKE ? "
                "ORDER BY id DESC LIMIT 200",
                ("AUTONOMOUS_DISCOVERY", "DISCOVERY_RUN_%"),
            )
            rows = cursor.fetchall()
        for row in rows:
            raw = dict(row).get("metadata_json")
            if not raw:
                continue
            try:
                meta = json.loads(raw)
            except Exception:
                continue
            if not isinstance(meta, dict) or str(meta.get("run_id") or "") != clean_id:
                continue
            diag = meta.get("diagnostics")
            return dict(diag) if isinstance(diag, dict) else {}
        return {}

    def get_analytics_summary(self) -> Dict[str, Any]:
        """Compute accurate pipeline, funnel, status, and discovery analytics across all SQLite rows without N+1 queries."""
        leads = self.list_leads()
        count = len(leads)
        settings = self.get_product_settings()
        active_prod_name = (settings.get("product_name") or "Configured Product").strip()

        touches_by_lead: Dict[int, List[Dict[str, Any]]] = {}
        replies_by_lead: Dict[int, List[Dict[str, Any]]] = {}
        all_touches_count = 0
        sent_count = 0
        awaiting_count = 0
        reply_count = 0
        discovery_runs_count = 0
        latest_run = None

        with self.get_connection() as conn:
            cur = conn.cursor()
            for row in cur.execute("SELECT id, lead_id, touch_number, channel, status, sent_at FROM touches ORDER BY touch_number ASC, id ASC"):
                d = dict(row)
                all_touches_count += 1
                if d.get("status") == "SENT":
                    sent_count += 1
                elif d.get("status") == "AWAITING_APPROVAL":
                    awaiting_count += 1
                touches_by_lead.setdefault(int(d["lead_id"]), []).append(d)

            for row in cur.execute("SELECT id, lead_id, classification, sentiment, received_at FROM replies ORDER BY id ASC"):
                d = dict(row)
                reply_count += 1
                replies_by_lead.setdefault(int(d["lead_id"]), []).append(d)

            discovery_runs_count = cur.execute("SELECT COUNT(*) FROM discovery_runs").fetchone()[0]
            lr = cur.execute("SELECT * FROM discovery_runs ORDER BY rowid DESC LIMIT 1").fetchone()
            if lr:
                latest_run = self._hydrate_discovery_run(lr)

        status_counts: Dict[str, int] = {}
        feature_counts: Dict[str, int] = {}
        drafted_lead_count = 0
        sent_lead_count = 0
        replied_lead_count = 0
        escalated_count = 0
        stream_rows: List[Dict[str, Any]] = []

        for l in leads:
            lid = int(l["id"])
            st = str(l.get("status") or "NEW").upper()
            status_counts[st] = status_counts.get(st, 0) + 1
            if st in ("ESCALATED", "WON"):
                escalated_count += 1

            l_touches = touches_by_lead.get(lid, [])
            l_replies = replies_by_lead.get(lid, [])
            if l_touches:
                drafted_lead_count += 1
            if any(t.get("status") == "SENT" for t in l_touches) or st in ("IN_SEQUENCE", "ESCALATED", "WON", "PAUSED", "COMPLETED"):
                sent_lead_count += 1
            if l_replies:
                replied_lead_count += 1

            dossier = l.get("research_dossier") if isinstance(l.get("research_dossier"), dict) else {}
            ff = dossier.get("feature_fit") if isinstance(dossier.get("feature_fit"), dict) else {}
            matched_feat = ff.get("matched_feature") if isinstance(ff.get("matched_feature"), dict) else {}
            feature_name = str(ff.get("feature") or ff.get("name") or matched_feat.get("name") or "").strip()
            if feature_name:
                feature_counts[feature_name] = feature_counts.get(feature_name, 0) + 1

            raw_fit = ff.get("fit_score")
            if raw_fit is None:
                raw_fit = dossier.get("fit_score")
            if raw_fit is None:
                raw_fit = l.get("fit_score")
            try:
                fit_pct = f"{int(round(float(raw_fit)))}%" if raw_fit is not None and str(raw_fit).strip() != "" else "—"
            except Exception:
                fit_pct = "—"

            if len(stream_rows) < 25:
                latest_touch = l_touches[-1] if l_touches else None
                touch_status = latest_touch.get("status", "NONE") if latest_touch else "NONE"
                latest_reply = l_replies[-1] if l_replies else None
                reply_class = latest_reply.get("classification", "") if latest_reply else ""
                stream_rows.append({
                    "lead_id": lid,
                    "name": l.get("name", ""),
                    "role": l.get("role", ""),
                    "company": l.get("company", ""),
                    "feature": feature_name or active_prod_name,
                    "fit": fit_pct,
                    "cadence": f"Touch #{max(int(l.get('current_touch') or 0), len(l_touches))} / 4",
                    "touch_status": touch_status,
                    "lead_status": st,
                    "reply_status": reply_class or ("PENDING_REPLY" if touch_status == "SENT" else "DRAFT_HOLD"),
                })

        reply_rate = f"{round((reply_count / sent_count) * 100, 1)}%" if sent_count > 0 else "0.0%"
        conversion_rate = f"{round((escalated_count / count) * 100, 1)}%" if count > 0 else "0.0%"

        feature_attribution = [
            {"name": k, "leads_count": v}
            for k, v in sorted(feature_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
        ]

        return {
            "total_leads": count,
            "total_touches": all_touches_count,
            "sent_count": sent_count,
            "awaiting_count": awaiting_count,
            "reply_count": reply_count,
            "escalated_count": escalated_count,
            "researched_lead_count": count,
            "drafted_lead_count": drafted_lead_count,
            "sent_lead_count": sent_lead_count,
            "replied_lead_count": replied_lead_count,
            "reply_rate": reply_rate,
            "conversion_rate": conversion_rate,
            "status_counts": status_counts,
            "feature_attribution": feature_attribution,
            "discovery_runs_count": discovery_runs_count,
            "latest_discovery_run": {
                "run_id": latest_run.get("run_id"),
                "status": latest_run.get("status"),
                "qualified_added": latest_run.get("qualified_added", 0),
                "manual_review_count": latest_run.get("manual_review_count", 0),
                "rejected_count": latest_run.get("rejected_count", 0),
                "unique_companies_discovered": latest_run.get("unique_companies_discovered", 0),
            } if latest_run else None,
            "stream_rows": stream_rows,
            "lead_count": count,
        }


    # Demo lead creation
    def create_demo_lead(self, demo_type: str = "founder") -> int:
        demo = DEMO_LEADS_DATA.get(demo_type.lower()) or DEMO_LEADS_DATA["founder"]
        lead_id = self.create_lead(
            name=demo["name"],
            company=demo["company"],
            role=demo["role"],
            email=demo["email"],
            industry=demo["industry"]
        )
        self.save_research_dossier(lead_id, demo["dossier"])
        return lead_id
