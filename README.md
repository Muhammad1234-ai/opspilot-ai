# OpsPilot AI — Enterprise IT Helpdesk & RBAC Access Control Agent

## Live Demo

- **Web UI:** https://opspilot-ai-zcxj.onrender.com
- **API Docs (Swagger):** https://opspilot-ai-zcxj.onrender.com/docs
- **Health Check:** https://opspilot-ai-zcxj.onrender.com/health

> **Note:** Hosted on Render's free tier backed by Neon Serverless PostgreSQL (Frankfurt). If the service has been idle, the first request may take ~50 seconds to wake up.

### Production Stack (v2.0)
- **Backend:** Python 3.13, FastAPI, Pydantic, `psycopg` + `psycopg_pool` (resilient connection checks)
- **Database:** Neon Serverless PostgreSQL (`employees`, `access_logs`, `tickets`, `metrics`)
- **AI & Security:** Model-agnostic LLM provider (Gemini), RAG IT Policy search, RBAC + Human-in-the-Loop (HITL) Admin Console, per-IP rate limiting
- **DevOps:** Docker (dynamic `$PORT`), GitHub Actions CI (`ruff` + `pytest`), Render Auto-Deploy

Production-style AI engineering project for internal IT support triage, deterministic Role-Based Access Control (RBAC), Human-in-the-Loop (HITL) security approvals, and Agentic RAG over internal IT policies.

## Architecture

```mermaid
flowchart LR
    UI["Web Admin Console (static/index.html)"] -->|HTTP / JSON| API["FastAPI Backend (src/api.py)"]
    API --> Agent["OpsPilotAgent (src/agent.py)"]
    Agent --> Provider["FallbackProvider (src/providers.py)\nGemini + OpenAI-Compatible"]
    Provider -->|Adaptive Retry| LLM["LLM API / Local Ollama"]
    Provider -->|Tool Calls| Tools["Deterministic Tools (src/tools.py)"]
    Tools -->|Zero-Trust RBAC + Pydantic Triage| DB[("PostgreSQL\nemployees | tickets | access_logs")]
    Tools -->|Agentic RAG| RAG["PolicyRetriever (src/rag.py)\nNumPy + Embeddings"]
    RAG --> Policy["data/it_policy.md"]
    UI -->|Approve / Reject HITL| API
```

## Key Engineering Highlights

* **Deterministic Zero-Trust RBAC (`src/tools.py`):** All system access decisions are enforced in Python—never delegated to the LLM. Evaluates employee clearance (`Level 1–3`) and department authorization against `RESOURCE_POLICY`, enforces **Default-Deny** on unknown resources, and blocks social engineering attempts (e.g., verbal CTO bypass claims).
* **Live Human-in-the-Loop (HITL) Console:** Critical resources (`prod_db`, `aws_root`, `prod_ssh`) for eligible Level 3 staff enter `pending_security_approval` status and can be finalized (`Approve` / `Reject`) directly from the Security Admin Console (`POST /access-logs/{log_id}/review`) with immutable audit trail protection.
* **Structured Ticket Triage (`src/schemas.py`):** Validates every support ticket with Pydantic (`category`, `priority: P1/P2/P3`, `assigned_team`, `summary`) before persisting to PostgreSQL with foreign-key and `CHECK` constraints.
* **Agentic RAG (`src/rag.py`):** Custom Markdown section chunking, Gemini embeddings, and NumPy cosine similarity with lazy initialization—invoked only when IT policy lookups or identity-refusal citations are needed.
* **Model-Agnostic Provider + Auto-Fallback (`src/providers.py`, `src/retry.py`):** Supports Google Gemini and any OpenAI-compatible endpoint (Ollama, Groq, DeepSeek, OpenAI) with adaptive retry (`429` / `5xx`) and automatic history-preserving failover.
* **Automated Evals (`evals/run_evals.py`):** **8/8 (100%)** passing suite combining isolated PostgreSQL state assertions, multi-turn conversation testing, and Pydantic-structured **LLM-as-a-Judge** grading.

## RBAC Access Matrix

| Risk Tier | Resources | Min Level | Allowed Departments | Decision |
| :--- | :--- | :---: | :--- | :--- |
| **Low** | `jira_board`, `company_wiki`, `staging_logs` | `1` | All departments | Auto `granted` |
| **Medium** | `staging_db` | `2` | Engineering, Infrastructure, Data, Security | `granted` / `denied` |
| **Medium** | `ci_cd_pipeline` | `2` | Engineering, Infrastructure, Security | `granted` / `denied` |
| **Medium** | `analytics_warehouse` | `2` | Data, Finance, Engineering, Security | `granted` / `denied` |
| **Critical** | `prod_db`, `aws_root`, `prod_ssh` | `3` | Infrastructure, Security | `pending_security_approval` (L3) / `denied` (L1–L2) |

## Quickstart

### Option 1: Docker Compose (Recommended)

1. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY`.
2. Start PostgreSQL + FastAPI together:

```bash
docker compose up --build
```

3. Open **http://localhost:8000** (Web UI) or **http://localhost:8000/docs** (Swagger API).

### Option 2: Local Development

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn src.api:app --reload
```

### Run Automated Evals

```bash
python -m evals.run_evals
```

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Live IT Helpdesk & Security Admin Web UI |
| `GET` | `/health` | Active provider, model, fallback status, and session count |
| `POST` | `/chat` | Multi-turn session chat with `OpsPilotAgent` |
| `DELETE` | `/sessions/{session_id}` | Clear an active chat session |
| `GET` | `/employees` | List seeded company employees and clearance levels |
| `GET` | `/tickets` | List created IT support tickets |
| `GET` | `/access-logs` | List RBAC access audit logs |
| `POST` | `/access-logs/{log_id}/review` | Finalize a `pending_security_approval` request (`granted` / `denied`) |
| `POST` | `/reset-db` | Reset tables, clear sessions, and re-seed 10 employees |