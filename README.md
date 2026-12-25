<p align="center">
  <img src="assets/salesagentic-logo.png" alt="SalesAgentic AI Logo" width="112" height="112" />
</p>

<h1 align="center">SalesAgentic AI</h1>

<p align="center">
  <strong>Autonomous B2B sales research that verifies real buyers, drafts grounded outreach, and waits for human approval.</strong>
</p>

<p align="center">
  <a href="https://github.com/KRE8ECH/Sales-Agentic-Ai-">GitHub Repository</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#deployment">Deployment</a> ·
  <a href="#demo-walkthrough">Demo Walkthrough</a>
</p>

---

## Overview

**SalesAgentic AI** is a stateful, multi-agent B2B sales intelligence and outreach platform built in **Python** with **SQLite**, **live web search & SSRF-safe webpage fetching**, **local RAG ranking**, and **multi-provider LLM orchestration** (`NVIDIA NIM`, `Google Gemini`, `FreeLLMAPI`, and `Local Ollama`).

You configure your product, ideal customer profile (ICP), target industries, geography, company size, buyer roles, and capability pillars. SalesAgentic AI discovers candidate companies from live web sources, verifies websites and decision-makers against original source URLs, scores buyer fit with explicit qualification and rejection reasons, drafts personalized 4-touch sequences, and holds every message in **Awaiting Approval** until a human authorizes dispatch.

### Key Principles

- **Evidence before outreach:** Preserves original source URLs and blocks snippet-only, stale, conflicting, or mismatched claims from qualified drafts.
- **No fabricated leads or fake metrics:** Unverified companies and people are routed to Manual Review or rejected — never silently marked qualified. All dashboard analytics come directly from live SQLite records.
- **Mandatory human approval:** Touches cannot transition to `SENT` until pre-approval safety checks pass and a human approves.
- **Secret protection:** API keys stay server-side (environment variables or SQLite) and are never returned to the browser or written to logs.

---

## Architecture

```text
[Product & ICP Settings]
          │
          ▼
[1. Live Company Discovery & Search] ──> (DuckDuckGo / Bing News RSS / Google News RSS / Reference Lookup)
          │
          ▼
[2. Safe Web Fetcher & RAG Engine]   ──> (SSRF-safe HTTP fetch, boilerplate cleanup, chunk ranking, source URLs)
          │
          ▼
[3. Entity & Role Verification Gate] ──> (Qualified | Manual Review | Rejected + evidence-backed reasons)
          │
          ▼
[4. Multi-Touch Sequence Planner]    ──> (Day 0 Email → Day 3 LinkedIn → Day 7 Email → Day 12 Email)
          │
          ▼
[5. Grounded Message Drafter]        ──> (Enforces configured sender/company/product + verified facts only)
          │
          ▼
[6. Human Approval Gate]             ──> (Mandatory pre-approval validation → Gmail / mailto dispatch)
          │
          ▼
[7. Reply Classifier & Next-Step Engine]
   ├─ INTERESTED       → ESCALATE_TO_HUMAN
   ├─ OBJECTION        → ESCALATE_TO_HUMAN (budget/competitor/wrong person) or CONTINUE_SEQUENCE
   ├─ OUT_OF_OFFICE    → PAUSE (until return date)
   ├─ NOT_INTERESTED   → STOP (opt-out)
   └─ NO_REPLY         → CONTINUE_SEQUENCE (up to Touch 4) → COMPLETED
```

### Core Modules

| Module | Responsibility |
|---|---|
| `sales_agent/search/product_intelligence.py` | Extracts product profile, ICP targeting rules, capability pillars, and buyer-role matching logic. |
| `sales_agent/search/duckduckgo.py` | Multi-backend live web search with timeout budgets, caching, URL normalization, and noise filtering. |
| `sales_agent/search/web_fetcher.py` | SSRF-safe webpage fetcher (private IP & redirect guards, byte limits, text sanitization). |
| `sales_agent/search/rag_engine.py` | Ranks and deduplicates evidence chunks inside untrusted-content boundaries. |
| `sales_agent/search/discovery.py` | Product-driven company discovery, decision-maker extraction, and buyer-fit scoring. |
| `sales_agent/verification.py` | Person/company/role verification, news freshness/conflict checks, email validation, and draft safety checks. |
| `sales_agent/agents/research_agent.py` | Builds structured Lead Research Dossiers with original source citations. |
| `sales_agent/agents/sequence_planner.py` | Defines the 4-touch cadence across email and LinkedIn. |
| `sales_agent/agents/drafting_agent.py` | Generates grounded outreach enforcing configured product, sender, and company details. |
| `sales_agent/agents/reply_classifier.py` | Classifies inbound replies into `INTERESTED`, `NOT_INTERESTED`, `OBJECTION`, `OUT_OF_OFFICE`, `NO_REPLY`. |
| `sales_agent/agents/decision_agent.py` | Adaptive next-step state machine with full reasoning audit logs. |
| `sales_agent/llm/ollama_client.py` | Multi-provider LLM client with secret redaction, fallback routing, cooldowns, and health checks. |
| `sales_agent/db.py` | Persistent SQLite database (`leads`, `touches`, `replies`, `decision_logs`, `settings`, `discovery_runs`, `discovery_candidates`) plus aggregated analytics. |
| `sales_agent/web_ui.py` | Zero-framework HTTP server + responsive web dashboard, security headers, input validation, and `/health` endpoint. |
| `sales_agent/cli.py` | Interactive terminal CLI and headless `--discover` / `--discover-review` commands. |

---

## Features

1. **Product & ICP Configuration:** Configure product name, description, problems solved, ICP, target industries, geography, company size, buyer roles, excluded entities, minimum fit threshold, capability pillars, and LLM provider keys.
2. **Autonomous & Single-Company Discovery:** Run product-driven discovery (`discover`) across live web sources or investigate any specific company.
3. **Source & Decision-Maker Verification:** Rejects generic noise, preserves original URLs, flags conflicting or missing roles, and routes unverified prospects to Manual Review.
4. **Grounded RAG Dossiers & Multi-Touch Sequences:** Drafts 4 distinct touchpoints referencing verified facts or falling back cleanly to a neutral introduction when evidence is unavailable.
5. **Inline Email Validation & Human Approval Gate:** Edit/save prospect emails directly in the sequence view (`/api/lead-email`), validate format before dispatch, and open approved drafts in Gmail or default mail client (`mailto:`).
6. **Pipeline CRM & Filtering:** Filter leads by state (`All`, `Awaiting approval`, `In sequence`, `Escalated`, `Paused`, `Stopped`) and search by name, company, or role.
7. **Live SQLite Analytics & Audit Trail:** Full-database conversion funnel, status distribution, feature attribution counts, latest discovery run summary, and timestamped decision logs.
8. **Chat & Command Console:** Natural language commands (`discover`, `discover --review`, `Research <Company>`, `Research <Name> at <Company>, <Role>`) plus strategy Q&A.
9. **Multi-Provider Health & Fallbacks:** Supports NVIDIA NIM, Google Gemini, FreeLLMAPI (OpenAI-compatible), and Local Ollama with automatic fallback and secret redaction.

---

## Quick Start

### 1. Install Dependencies

Python 3.9+ (Python 3.11 recommended for cloud deployment):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy the template and add at least one LLM key (optional if running local Ollama):

```bash
cp .env.example .env
```

Supported providers:

| Provider | Environment Variables | Notes |
|---|---|---|
| **NVIDIA NIM** | `NVIDIA_API_KEY`, `NVIDIA_MODEL` | Fast cloud inference (`nvidia/nemotron-3.5-lightning-30b-a3b` default) |
| **Google Gemini** | `GEMINI_API_KEY`, `GEMINI_MODEL` | Structured JSON support (`gemini-3.8-flash` default) |
| **FreeLLMAPI** | `FREELLMAPI_BASE_URL`, `FREELLMAPI_API_KEY`, `FREELLMAPI_MODEL` | OpenAI-compatible API; set `LLM_PROVIDER=freellmapi` to prioritize |
| **Local Ollama** | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local runtime at `http://localhost:11434` |

> Never commit `.env` or API keys. `.env` and `*.db` files are already gitignored.

### 3. Launch the Web Dashboard

```bash
python main.py --web --port 8000
```

Open [http://localhost:8000](http://localhost:8000).

### 4. CLI & Headless Commands

```bash
python main.py                    # Interactive CLI
python main.py --discover --limit 5   # Run autonomous discovery from saved settings
python main.py --discover-review      # Review latest discovery run & manual queue
```

---

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health`, `/api/health` | Cloud deployment health check (`200 OK`). |
| `GET` | `/assets/logo.png` | Serves square SalesAgentic AI brand logo. |
| `GET` | `/api/status` | Active LLM provider, model, connection state, and fallback reason. |
| `GET` / `POST` | `/api/settings` | Load (secrets stripped) and validate/save product, ICP, and provider settings. |
| `POST` | `/api/match-product` | Live web product-to-company matching for the active product profile. |
| `POST` | `/api/discover` | Single-company overview and decision-maker discovery. |
| `POST` | `/api/autonomous-discover` | Full product-driven autonomous discovery run persisted to SQLite. |
| `GET` | `/api/discovery-runs` | Inspect latest or specific discovery run with qualified/review/rejected candidates. |
| `POST` | `/api/promote-candidate` | Promote a manual-review candidate after human review. |
| `GET` / `POST` | `/api/leads` | List leads or onboard a new lead with research and Touch #1 draft. |
| `GET` | `/api/lead?id=<id>` | Full dossier, touches, replies, and email validation (`404` if missing). |
| `POST` | `/api/lead-email` | Validate and save a prospect's email address. |
| `POST` | `/api/approve-touch` | Run pre-approval safety checks and mark touch `SENT`. |
| `POST` | `/api/reply` | Classify inbound reply and execute adaptive next-step transition. |
| `POST` | `/api/advance` | Advance sequence cadence on no-reply timeout. |
| `GET` | `/api/kpis` | Aggregated SQLite funnel, status breakdown, feature attribution, and recent stream. |
| `GET` | `/api/logs` | Reasoning audit trail across all stages. |
| `POST` | `/api/chat` | Execute structured commands or conversational sales strategy queries. |

---

## Testing

Run the automated test suite (isolated temp databases — does not touch your live `outreach_pipeline.db`):

```bash
PYTHONPATH=. python3 tests/test_hackathon_polish_regression.py
PYTHONPATH=. python3 tests/test_autonomous_product_discovery.py
PYTHONPATH=. python3 tests/test_company_discovery.py
PYTHONPATH=. python3 tests/test_freellmapi_and_settings.py
PYTHONPATH=. python3 tests/test_universal_prospect_research.py
PYTHONPATH=. python3 tests/test_upgraded_discovery_research.py
PYTHONPATH=. python3 tests/test_extraction_verification.py
PYTHONPATH=. python3 tests/test_transparency_scenarios.py
PYTHONPATH=. python3 tests/test_pipeline.py
```

---

## Deployment

### Railway

1. Connect `https://github.com/KRE8ECH/Sales-Agentic-Ai-` in [railway.app](https://railway.app).
2. Railway reads `railway.json` (`startCommand: python main.py --web`, `healthcheckPath: /health`).
3. Add a **persistent Volume** (e.g. mounted at `/data`) and set `DB_PATH=/data/outreach_pipeline.db` so SQLite data persists across redeploys.
4. Configure `NVIDIA_API_KEY` and/or `GEMINI_API_KEY` (and optional `LLM_PROVIDER=auto`) in Railway environment variables.

### Render

1. Create a Web Service from `https://github.com/KRE8ECH/Sales-Agentic-Ai-` in [render.com](https://render.com).
2. Render detects `render.yaml` (`healthCheckPath: /health`).
3. Set `NVIDIA_API_KEY` and/or `GEMINI_API_KEY` in Render's Environment tab.
4. For persistent SQLite storage on Render, upgrade from `free` to a Starter instance, attach a persistent disk (e.g. `/var/data`), and set `DB_PATH=/var/data/outreach_pipeline.db`.

> Note: A local Ollama instance or loopback FreeLLMAPI daemon (`127.0.0.1:31415`) is not reachable from cloud containers. Always configure at least one cloud API key (`NVIDIA_API_KEY` or `GEMINI_API_KEY`) or a publicly reachable HTTPS endpoint for cloud deployments.

---

## Demo Walkthrough

1. **Overview Tab:** Show the workflow stages, active LLM status badge in the sidebar, and click **Find Matching Buyers** to demonstrate live web discovery driven by your configured product.
2. **Product Settings Tab:** Show the saved product name, ICP, target industries, geography, buyer roles, capability pillars, and LLM provider selector (confirming API keys are masked and never returned to the browser).
3. **Company Discovery Tab:** Run **Autonomous Product Discovery** or enter a real company (e.g. `NVIDIA`) to inspect verified executive profiles and clickable source URLs.
4. **Chat & Console Tab:** Run `Research <Company>` or `discover --review` to show natural-language command execution.
5. **RAG Dossier & Sequence Tab:** Open a lead, verify source links, update/validate the prospect's email inline, inspect grounded Touch #1 draft, and click **Approve & Send** to enforce the human approval gate.
6. **Reply Simulation & Adaptive Routing:** Simulate an `INTERESTED` reply and show automatic `ESCALATE_TO_HUMAN` transition.
7. **Pipeline Analytics & Decision Logs:** Confirm funnel metrics, status breakdown, and every autonomous/human reasoning entry update live from SQLite.

See [`SUBMISSION_CRAFTORA.md`](SUBMISSION_CRAFTORA.md) for the full Craftora submission copy and 2–3 minute demo video script.
