# Craftora Hackathon Submission Kit — SalesAgentic AI

## 1. Project Name
**SalesAgentic AI**

## 2. Tagline (16 words · 112 characters)
`Autonomous B2B sales research that verifies real buyers, drafts grounded outreach, and waits for human approval.`

## 3. Logo Asset
- **File:** `assets/salesagentic-logo.png`
- **Format:** Square 1024×1024 PNG (812 KB, well under the 5 MB limit)
- **Design:** Minimal deep forest teal (`#1a3a3a`) icon featuring a warm cream (`#fffaf0`) chevron-checkmark, soft mint (`#a4d4c5`) radar arc, and ochre-gold (`#e8b94a`) signal node.

## 4. Verified Links
- **GitHub Repository:** `https://github.com/KRE8ECH/Sales-Agentic-Ai-`
- **Production Deployment URL:** _Pending manual deployment (see checklist in final report — Railway/Render CLI not installed in this environment and push requires owner permission)._

---

## 5. Craftora Project Description (Ready to Paste)

**SalesAgentic AI** is an autonomous B2B sales intelligence and outreach platform designed to replace generic cold-email blasts and hallucinated AI research with verified, source-cited prospecting and mandatory human approval.

Teams configure their product, ideal customer profile (ICP), target industries, geography, company size, buyer roles, excluded entities, and capability pillars. From there, a coordinated multi-agent Python backend executes the entire workflow:

- **Live Web Company Discovery:** Discovers candidate companies dynamically from live web search backends (DuckDuckGo, Bing News RSS, Google News RSS, and company reference lookups) with strict timeout budgets, caching, and noise filtering.
- **SSRF-Safe Webpage Fetching & Local RAG:** Safely fetches public pages (blocking private IPs, oversized payloads, and bad redirects), strips boilerplate, and ranks evidence chunks while keeping original source URLs attached.
- **Entity, Role & Evidence Verification:** Verifies company identity, website ownership, executive roles, and news freshness/conflicts. Unverified, mismatched, or unsupported prospects are routed to a Manual Review queue or rejected — never falsely marked qualified.
- **Grounded 4-Touch Sequence Generation:** Plans and drafts progressive email and LinkedIn sequences (observation hook, role insight, workflow value, polite breakup) strictly grounded in configured product/sender details and verified facts.
- **Mandatory Human Approval Gate:** Every draft stays in `AWAITING_APPROVAL` until pre-approval safety checks pass and a human authorizes dispatch. Users can validate and edit prospect emails inline, then launch approved messages in Gmail or their default mail client.
- **Adaptive Reply Classification & Audit Trail:** Classifies inbound replies (`INTERESTED`, `OBJECTION`, `OUT_OF_OFFICE`, `NOT_INTERESTED`, `NO_REPLY`), automatically escalating positive buying intent, pausing out-of-office leads, and honoring opt-outs — logging every decision in SQLite.
- **Multi-Provider LLM Orchestration:** Supports NVIDIA NIM, Google Gemini, FreeLLMAPI (OpenAI-compatible), and Local Ollama with automatic failover, cooldowns, and secret redaction.

**Tech Stack:** Python 3.11, SQLite (persistent state machine & analytics), DuckDuckGo / News RSS search, SSRF-safe HTTP fetcher, local RAG ranking, multi-provider LLM client (NVIDIA NIM / Gemini / FreeLLMAPI / Ollama), responsive HTML/CSS/JS SaaS dashboard with zero frontend build bloat.

**What Makes It Different:** SalesAgentic AI treats trust as a first-class engineering constraint — preserving source URLs, enforcing pre-approval checks, never inventing leads or fake metrics, and logging every agent decision transparently.

---

## 6. Demo Video Recording Plan (2 min 45 sec)

| Timestamp | Segment | On-Screen Action | What to Emphasize |
|---|---|---|---|
| `0:00–0:20` | **Hook & Problem** | Show Overview tab with live LLM status badge and clean sidebar. | Most AI outbound tools spam generic copy and hallucinate facts. SalesAgentic AI verifies real buyers first and requires human approval before sending. |
| `0:20–0:45` | **Product & ICP Setup** | Open **Product settings**, scroll through product description, ICP, target industries, geography, buyer roles, min fit score, capability pillars, and LLM provider selector. | Everything runs dynamically from your saved configuration — and API keys stay masked on the server, never exposed to the browser. |
| `0:45–1:25` | **Live Discovery & Verification** | Open **Company discovery**, run **Research NVIDIA** (and/or trigger **Autonomous Product Discovery** / **Review Runs**). Click a verified source URL. | Real-time retrieval with entity verification, original clickable source links, and explicit Qualified / Manual Review / Rejected gating. |
| `1:25–1:55` | **Grounded Sequence & Human Approval** | Open a lead in **RAG dossier and sequence**. Show verified facts, inline email validation/save, Touch #1 draft, then click **Approve & Send**. | Zero fabricated claims; configured sender/product enforced. Every touch stays held until safety checks pass and a human approves. |
| `1:55–2:20` | **Adaptive Reply Routing** | Click **Simulate inbound reply** → enter `"Yes, let's schedule a 15-minute demo next week."` Show automatic `INTERESTED` → `ESCALATE_TO_HUMAN`. | State machine halts automated follow-ups immediately when buying intent appears. |
| `2:20–2:45` | **Analytics, Audit Logs & Close** | Open **Pipeline analytics** (real SQLite funnel, status breakdown, discovery summary) and **Decision logs**. Return briefly to Overview. | Real database telemetry, full reasoning audit trail, ready for production with `/health`, Railway/Render configs, and persistent SQLite volume. |

---

## 7. Spoken Demo Walkthrough Script (~2:40 read)

> "Most AI sales tools optimize for volume — blasting generic messages built on hallucinated research. **SalesAgentic AI** takes the opposite approach: autonomous B2B research that verifies real buyers, drafts grounded outreach, and waits for human approval.
>
> Here in **Product settings**, I enter what my product does, my ideal customer profile, target industries, geography, buyer roles, and minimum buyer-fit score. I can also choose my LLM provider — NVIDIA NIM, Google Gemini, FreeLLMAPI, or local Ollama — with all API keys kept server-side and never sent back to the browser.
>
> Next, in **Company discovery**, I can either run autonomous product-driven discovery or investigate a specific company like **NVIDIA**. Behind the scenes, SalesAgentic AI queries live web search, fetches public pages safely, ranks evidence with a local RAG engine, and verifies decision-makers against original source URLs. If a prospect is unverified, stale, or mismatched, it's routed to Manual Review or rejected — never fabricated as qualified.
>
> Selecting a lead opens the **RAG dossier and sequence** view. Every claim links back to its source URL. I can add or validate the prospect's email inline, review the personalized draft that strictly enforces my configured product and sender details, and click **Approve & Send** to authorize dispatch into Gmail or my mail client.
>
> When a prospect replies, SalesAgentic AI classifies the intent and adapts automatically. Simulating a positive demo reply immediately classifies it as `INTERESTED` and escalates the lead to a human rep so automation never talks over a warm buyer.
>
> Finally, **Pipeline analytics** and **Decision logs** give complete visibility straight from SQLite — real funnel counts, status breakdowns, feature attribution, and an audit trail of every autonomous and human decision.
>
> That's **SalesAgentic AI** — verifiable, human-in-the-loop sales intelligence built for real B2B teams."
