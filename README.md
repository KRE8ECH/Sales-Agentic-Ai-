# Personalized Multi-Touch Sales Outreach Agent (Track D)

An autonomous, stateful Multi-Agent AI system built in **Python** using **Local Ollama LLM** and **DuckDuckGo RAG Web Search**.

Designed to prospect, personalize, listen, and adaptively route outbound sales communications across email and LinkedIn channels with high precision, grounded research, and transparent audit logging.

---

## 🎯 Architecture Overview & Problem Statement Mapping

This implementation maps directly to the **Track D - Sales, Growth & Revenue Agents (Advanced)** specification:

```
[Target Lead] ──> [1. DuckDuckGo Web Search & RAG] ──> [Lead Research Dossier]
                                                               │
                                                               ▼
[5. Adaptive Next-Step Agent] <── [4. Reply Classifier] <── [2. Sequence Planner & 3. Personalized Drafter]
  ├─ CONTINUE (Advance Cadence)         ▲                      │
  ├─ PAUSE (Out of Office)              │                      ▼
  ├─ ESCALATE (Interested / Objection)  └──────── [Simulated Multi-Touch Outreach (Email & LinkedIn)]
  └─ STOP (Unsubscribe / Max Touches)
                                                               │
                                                               ▼
                                              [Persistent SQLite State & Audit Logs]
```

### 1. Per-Lead Research Agent (`sales_agent/agents/research_agent.py`)
- Executes multi-angle live queries on **DuckDuckGo** for company news, leadership moves, product launches, and strategic priorities.
- Uses a local **RAG engine** (`rag_engine.py`) to chunk, score, and rank the most relevant public context snippets.
- Synthesizes a structured **Lead Research Dossier** with verifiable source citations, company overview, recent events, and custom conversational hooks.

### 2. Multi-Touch Sequence Planner (`sales_agent/agents/sequence_planner.py`)
- Implements a standardized 4-touch outreach schedule spanning 12 days with escalating intent:
  - **Touch 1 (Day 1 - Email)**: Researched Observation & Relevance Hook.
  - **Touch 2 (Day 3 - LinkedIn)**: Insight & Light Engagement.
  - **Touch 3 (Day 7 - Email)**: Social Proof, ROI, & Case Study.
  - **Touch 4 (Day 12 - Email)**: Polite Breakup & Low-Friction Meeting Invite.

### 3. Personalized Message-Drafting Agent (`sales_agent/agents/drafting_agent.py`)
- References specific research points from the dossier (never generic templates).
- Adapts copy to channel formatting constraints (concise, high-impact emails vs. punchy LinkedIn notes).
- Explicitly logs `researched_evidence_used` for complete transparency and compliance.

### 4. Reply-Classification Agent (`sales_agent/agents/reply_classifier.py`)
- Evaluates inbound prospect messages and classifies them into:
  - `INTERESTED`: Positive buying signals, meeting requests, demo interest.
  - `NOT_INTERESTED`: Explicit rejection or unsubscribe request.
  - `OBJECTION`: Categorized into Subtypes (`TIMING`, `BUDGET`, `COMPETITOR`, `WRONG_PERSON`).
  - `OUT_OF_OFFICE`: Detects autoresponder and extracts return dates.
  - `NO_REPLY`: Cadence elapsed without interaction.

### 5. Adaptive Next-Step Decision Engine (`sales_agent/agents/decision_agent.py`)
- **`ESCALATE_TO_HUMAN`**: Instantly halts bots when a lead expresses interest or raises a nuanced objection, notifying sales reps to prepare a high-touch proposal or demo.
- **`PAUSE`**: Snoozes sequence until prospect returns from out-of-office vacation.
- **`STOP`**: Respects unsubscribes or ends sequence after Touch 4 without response.
- **`CONTINUE_SEQUENCE`**: Advances cadence and drafts next touchpoint.

### 6. State Machine & Persistent Audit Logs (`sales_agent/db.py`)
- Persisted locally in SQLite (`outreach_pipeline.db`).
- Records complete conversation states, touch status, incoming messages, and **transparent decision reasoning logs** (`Timestamp`, `Stage`, `Decision`, `Reasoning`).

---

## 🚀 Quick Start Guide

### 1. Requirements & Environment
The project runs on standard Python 3.9+. Dependencies are already installed in `.venv`.

To activate the virtual environment:
```bash
source .venv/bin/activate
```

*(Optional if installing on a new machine)*:
```bash
pip install -r requirements.txt
```

---

### 2. Local Ollama Setup
Ensure Ollama is running on your machine:
```bash
ollama serve
```

Pull your preferred model (e.g. `llama3`, `mistral`, `qwen2.5`, `llama3.2`):
```bash
ollama pull llama3
```

> **Note**: The system is built with resilient fallback heuristics. If Ollama is offline or starting up, the agents remain functional and continue pipeline execution without crashing.

---

### 3. Launching the Agent

You have two interfaces available:

#### Option A: Interactive Web UI & Dashboard (Recommended)
Launch the browser UI:
```bash
python main.py --web
```
Or specify a custom port / model:
```bash
python main.py --web --port 8000 --model llama3
```
Open **[http://localhost:8000](http://localhost:8000)** in your browser:
- 💬 **Agent Chatbot**: Natural language lead research and command execution.
- 👥 **Pipeline Kanban**: Real-time state machine tracking each lead across touches.
- 🔍 **RAG Dossier & Sequence Viewer**: Inspect DuckDuckGo web citations and generated drafts.
- 📥 **Reply Simulator**: Send test prospect replies and watch the agent classify and route.
- 📜 **Decision Logs**: Transparent reasoning audit table.

---

#### Option B: Interactive Rich Terminal CLI
Launch the terminal chatbot:
```bash
python main.py
```

Available CLI commands:
- `add`: Prospect a new lead (runs DuckDuckGo search + RAG + Sequence Plan + Touch 1).
- `leads` or `list`: Display all active leads and their current state machine status.
- `show <lead_id>`: Inspect the research dossier, touch drafts, and replies for a lead.
- `reply <lead_id>`: Simulate an inbound prospect reply (test Interested, Objection, OOO).
- `advance <lead_id>`: Advance sequence cadence (simulates no-reply timeout).
- `logs <lead_id>`: View the step-by-step decision reasoning audit logs.
- `models`: Check local Ollama connection and installed models.
- Type any question: The conversational AI assistant answers sales strategy questions.

---

## 🤖 LLM Provider Configuration (NVIDIA NIM / FreeLLMAPI / Gemini / Ollama)

The agent supports four LLM backends via `OllamaClient` (`sales_agent/llm/ollama_client.py`):

| Provider | Env Variables | Notes |
|---|---|---|
| **NVIDIA NIM** (Default cloud) | `NVIDIA_API_KEY`, `NVIDIA_MODEL` | Priority 1 when key is set; also configurable in Settings UI |
| **Google Gemini** | `GEMINI_API_KEY`, `GEMINI_MODEL` | Priority 2 when key is set; also configurable in Settings UI |
| **Local Ollama** (Default local) | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Run `ollama serve` locally (`http://localhost:11434`) |
| **FreeLLMAPI** (OpenAI-compatible) | `FREELLMAPI_BASE_URL`, `FREELLMAPI_API_KEY`, `FREELLMAPI_MODEL` | Set `LLM_PROVIDER=freellmapi` to make FreeLLMAPI primary, or leave `LLM_PROVIDER=auto` to use it as fallback |

See `.env.example` for copy-pasteable environment configuration (local `.env` is loaded safely without overwriting existing OS environment variables and is gitignored).

Get a free NVIDIA NIM API key at [build.nvidia.com](https://build.nvidia.com). Default model: `nvidia/nemotron-3.5-lightning-30b-a3b` (override via `NVIDIA_MODEL`; automatically resolves an active model if a configured model returns HTTP 404/410).

For FreeLLMAPI, default configuration uses:
- `FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1`
- `FREELLMAPI_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free`

The active provider and model are shown in the **Status badge** in the Web UI header.

### 🌐 Networking Notes for FreeLLMAPI (Docker / Railway / Render)
- **Local macOS / Linux host:** `FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1` reaches the local FreeLLMAPI daemon directly (loopback requests bypass `HTTP_PROXY`/`HTTPS_PROXY` automatically).
- **Inside Docker Desktop (Mac/Windows):** `127.0.0.1` inside a container points to the container itself, not the Mac host. Set `FREELLMAPI_BASE_URL=http://host.docker.internal:31415/v1` (on Linux Docker, add `--add-host=host.docker.internal:host-gateway`).
- **On Railway / Render / Cloud deployments:** A daemon bound to `127.0.0.1:31415` on your local laptop is NOT reachable from cloud containers. Either set `FREELLMAPI_BASE_URL` to a publicly reachable HTTPS endpoint/tunnel exposing FreeLLMAPI, or use `NVIDIA_API_KEY` / `GEMINI_API_KEY` on cloud deployments.

---

## 🚢 Cloud Deployment

### Railway (Recommended — zero config)
1. Push this repo to GitHub
2. Go to [railway.app](https://railway.app) → New Project → Deploy from GitHub repo
3. Railway auto-detects Python and uses `railway.json` to start the server
4. Add `NVIDIA_API_KEY` or `GEMINI_API_KEY` in Railway's Environment Variables dashboard
5. Your app is live at the Railway-generated URL

### Render (Free tier)
1. Go to [render.com](https://render.com) → New Web Service → Connect GitHub repo
2. `render.yaml` is auto-detected — no manual config needed
3. Add `NVIDIA_API_KEY` or `GEMINI_API_KEY` in Render's Environment section
4. Deploy and open your Render URL

> **Note:** Local Ollama is not available on cloud deployments. Set at least one cloud API key (`NVIDIA_API_KEY` or `GEMINI_API_KEY`) as an environment variable in your cloud dashboard before deploying.

---

## 🧪 Automated Pipeline Verification Test

To verify the end-to-end multi-agent pipeline in automated headless mode:
```bash
python tests/test_pipeline.py
# Run all test suites:
python3 tests/test_pipeline.py && python3 tests/test_chatbot_commands.py && \
  python3 tests/test_company_discovery.py && python3 tests/test_extraction_verification.py && \
  python3 tests/test_transparency_scenarios.py
```
This tests:
1. Lead Onboarding & DuckDuckGo RAG search
2. Sequence Planning & Touch #1 Drafting
3. `INTERESTED` classification & `ESCALATE_TO_HUMAN` decision
4. `OUT_OF_OFFICE` classification & `PAUSE` decision
5. `NOT_INTERESTED` classification & `STOP` decision
6. SQLite state persistence and audit trail logging
