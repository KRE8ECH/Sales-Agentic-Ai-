# SalesAgentic AI

> **Autonomous B2B Sales Intelligence & Outreach Platform**  
> Live Web RAG Reconnaissance &bull; Dynamic Product-to-Buyer Fit &bull; Mandatory Human Approval Gate

---

## The Problem
Generic outbound automation breaks down in three ways:
1. **Mass Spray & Pray:** Teams send identical pitch templates to thousands of contacts without checking relevance or buyer fit.
2. **AI Hallucinations:** Unconstrained LLM tools invent statistics, customer numbers, and unverified operational claims.
3. **Feature Blindness:** Products solve distinct problems for different buyers, yet generic tools pitch one static message to every company.

---

## The SalesAgentic AI Solution

### 1. Live Web RAG Reconnaissance
- Discovers companies and public decision-makers from live search sources (DuckDuckGo, Bing/Google News RSS, and corporate lookups).
- Fetches public pages safely (with SSRF protections) and ranks evidence chunks into a structured dossier.
- **Source-Cited Research:** Messages reference verified facts with preserved clickable source URLs, or fall back to a neutral introduction when evidence is unavailable.

### 2. Product-Driven Buyer Matching & Qualification
- Configure your product, ICP, target industries, geography, company size, buyer roles, excluded entities, minimum fit threshold, and capability pillars.
- Evaluates discovered companies and decision-makers against those criteria with explicit qualification and rejection reasons.
- Routes unverified, stale, conflicting, or mismatched candidates to Manual Review instead of silently marking them qualified.

### 3. Human Authorization & 1-Click Dispatch
- Every generated touch is strictly held in `AWAITING_APPROVAL` and checked by pre-approval safety validation.
- Approved messages can be launched directly in Gmail or your default mail client (`mailto:`) without storing SMTP passwords.

### 4. Pipeline Analytics & Audit Logs
- Live SQLite pipeline tracking across researched leads, touches drafted/sent, inbound replies, and human escalations.
- Feature attribution counts and latest discovery run summaries computed directly from SQLite records.
- Complete timestamped `decision_logs` audit trail across every stage.

---

## Technical Architecture
- **Backend:** Python 3.9+ (3.11 recommended for cloud deploy), SQLite persistent state machine, SSRF-safe web fetcher, local RAG ranker, and entity/role verification engine.
- **LLM Engine:** Multi-provider orchestration supporting NVIDIA NIM, Google Gemini, FreeLLMAPI (OpenAI-compatible), and Local Ollama with automatic fallback and secret redaction.
- **Frontend:** Responsive HTML/CSS/JS dashboard with interactive workflow walkthrough, live command console, pipeline filters, and SQLite analytics.
