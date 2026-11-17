# Self-Learning AI Agent

An AI agent that takes a goal in plain language, breaks it into a multi-step plan, executes each step with **validated tools**, remembers what you explicitly ask it to, and **measurably improves its behaviour from your feedback**, without any model training.

> **Honest scope:** the language model is a hosted LLM (Groq) and its weights are never changed. "Self-learning" here means explicit application-level mechanisms (memory re-ranking, feedback-derived guidance, tool statistics) that you can inspect, edit and measure.

**Stack:** Python · FastAPI · Pydantic · SQLite · React (Vite) · Groq LLM API · pytest

---

## Features

| Area | What it does |
|---|---|
| **Planning & agent loop** | LLM produces a structured, schema-validated plan (max 8 steps). Steps run one by one with statuses `pending → running → completed / failed / skipped`. Invalid plans get one repair attempt. |
| **Error handling** | Invalid tool arguments are sent back to the LLM with the validation error (bounded retries). Transient tool errors are retried. A failed step skips the rest and the final answer is **forced to report failure**, so a failed run can never be presented as success. |
| **Tool calling** | Fixed allow-list of 6 tools with strict Pydantic argument models (unknown fields rejected): `calculator` (AST-based, no `eval`), `datetime`, `search_documents` (BM25 over your uploads), `knowledge_base` (read-only, id-addressed, no file paths), `notes` (notes + to-dos, no delete), `save_memory` (only when you explicitly ask to remember something). No shell, no code execution, no file access. |
| **Persistent memory** | Short-term context = recent messages of the same conversation. Long-term memory = facts/preferences you save, stored in SQLite, retrieved by relevance (BM25) for future tasks, and fully viewable / editable / deletable. Kept strictly separate from conversation history. Passwords, API keys and card/ID numbers are refused or redacted. |
| **Feedback & evaluation** | 1–5 rating + comment per task. Feedback (1) re-ranks the memories that were used, (2) becomes visible, deletable *guidance* injected into future plans, (3) feeds per-tool success/rating statistics that are shown to the planner as hints. A 16-case deterministic evaluation dataset measures pass rate and tool-selection accuracy. |
| **UI** | Task box, live execution panel (steps, statuses, tool logs, answer), Memory manager (with retrieval preview), Documents, History, Insights (rating trend, tool stats, evaluation runs). Responsive, light/dark. |
| **Security** | Secrets only via env vars, request logging without keys/query strings/headers (plus a redacting log filter), task length / step / retry / LLM-call / wall-clock limits, CORS allow-list, sensitive-data redaction, generic 500 errors. |

## Architecture

```mermaid
flowchart LR
    UI["React UI<br/>(Vite)"] -- "REST /api" --> API["FastAPI<br/>routers + validation"]
    API --> RUN["AgentRunner<br/>(background task)"]
    RUN --> PLAN["Planner<br/>LLM → Plan (Pydantic)"]
    RUN --> EXEC["Step executor<br/>validate · retry · repair"]
    RUN --> FIN["Final answer<br/>+ self-assessment"]
    PLAN & EXEC & FIN <--> LLM["Groq LLM API<br/>(JSON mode)"]
    EXEC --> REG["Tool registry<br/>allow-list + strict args"]
    REG --> T1["calculator"] & T2["datetime"] & T3["search_documents"] & T4["knowledge_base"] & T5["notes"] & T6["save_memory"]
    RUN <--> DB[("SQLite")]
    API <--> DB
    FB["Feedback"] -- "re-rank memories<br/>guidance · tool stats" --> DB
    DB -- "memories + hints in the prompt" --> PLAN
    EVAL["Evaluation harness<br/>(isolated temp DB)"] --> RUN
```

### System workflow

```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant R as AgentRunner
    participant L as LLM
    participant T as Tools
    U->>A: POST /api/tasks {task}
    A-->>U: 202 + task (pending)
    A->>R: run in background
    R->>R: retrieve memories + recent messages + tool hints
    R->>L: plan (JSON)
    L-->>R: steps [{tool, args}]
    loop each step
        R->>T: validate args, execute
        alt invalid args
            R->>L: repair arguments (bounded)
        else transient error
            R->>T: retry
        else failure
            R->>R: mark failed, skip the rest
        end
    end
    R->>L: final answer + self-assessment
    R-->>A: task completed / failed
    U->>A: GET /api/tasks/{id} (polling)
    U->>A: POST /api/tasks/{id}/feedback
    A->>A: re-rank memories, store guidance, update tool stats
```

### Project layout

```
backend/
  app/
    main.py            app factory, CORS, request logging
    config.py          settings from env / .env
    db.py              SQLite + migration runner
    migrations/        001_init.sql (all tables)
    llm.py             Groq client: timeouts, 429 + retry-after, JSON parsing
    security.py        sensitive-data detection / redaction / log filter
    state.py           allowed task and step status transitions
    agent/             prompts.py · schemas.py · runner.py (agent loop) · service.py
    tools/             base.py (registry) · calculator · datetime · documents · knowledge_base · notes · memory
    repos/             SQL access: tasks, memories, feedback, documents, notes, stats, conversations
    evaluation/        dataset.json · runner.py · run.py (CLI)
    api/               tasks · memories · content (documents, conversations, notes) · insights (+ evaluations)
  knowledge_base/      markdown files for the knowledge_base tool
  scripts/demo_server.py   offline UI demo (scripted stand-in LLM, see below)
  tests/               170 tests, LLM always mocked
frontend/src/          pages (Task, History, Memory, Documents, Insights) · components · api.js
```

## Database design

All tables are created by `backend/app/migrations/001_init.sql` (applied automatically at startup, tracked in `schema_migrations`).

```mermaid
erDiagram
    conversations ||--o{ messages : has
    conversations ||--o{ tasks : has
    tasks ||--o{ execution_steps : has
    tasks ||--o{ tool_executions : logs
    execution_steps ||--o{ tool_executions : "attempts"
    tasks ||--o| feedback : "rated by"
    feedback ||--o{ memories : "may create guidance"
    tasks ||--o{ evaluation_results : "assessed by"
    documents ||--o{ document_chunks : "split into"
    conversations { int id PK; text title }
    messages { int id PK; int conversation_id FK; text role; text content }
    tasks { int id PK; int conversation_id FK; text goal; text status; text answer; text error; int goal_met; text retrieved_memory_ids }
    execution_steps { int id PK; int task_id FK; int position; text tool_name; text status; int attempts }
    tool_executions { int id PK; int step_id FK; text tool_name; text arguments; text status; int duration_ms }
    feedback { int id PK; int task_id FK; int rating; text comment; int memory_effect }
    memories { int id PK; text content; text category; text source; int usefulness; int use_count }
    evaluation_results { int id PK; text run_id; text kind; text case_id; real score }
    documents { int id PK; text title }
    document_chunks { int id PK; int document_id FK; text content }
    notes { int id PK; text kind; text title; int done }
```

* `conversations`/`messages` = **short-term history**; `memories` = **long-term, user-controlled**. Deleting a conversation never deletes memories.
* `evaluation_results.kind` is `self_assessment` (the agent's own score per task), `user_feedback` (rating mapped to 0–1) or `dataset` (evaluation runs).

## API

Interactive docs: <http://127.0.0.1:8000/docs>. Errors always look like `{"error": {"code": "...", "message": "..."}}`.

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Status, whether an LLM key is configured, limits |
| `GET /api/tools` | Tool catalog with JSON schemas |
| `POST /api/tasks` | Create a task `{task, conversation_id?}` → `202`, runs in the background (`422` if invalid/too long, `503` if no API key) |
| `GET /api/tasks` · `GET /api/tasks/{id}` | History list (`status`, `limit`, `offset`) · full detail: steps, tool executions, memories used, feedback, self-assessment |
| `POST /api/tasks/{id}/feedback` | `{rating 1-5, comment?, learn_from_comment?}` (`409` if the task is unfinished); re-posting updates it |
| `GET/POST /api/memories` · `PATCH/DELETE /api/memories/{id}` | Inspect, add, edit, delete memories (sensitive data → `422`) |
| `GET /api/memories/search?q=` | Preview retrieval with ranking scores |
| `GET/POST /api/documents` · `POST /api/documents/upload` · `DELETE /api/documents/{id}` | Documents for `search_documents` (.txt/.md ≤ 200 KB) |
| `GET /api/conversations` · `GET /api/conversations/{id}/messages` · `DELETE /api/conversations/{id}` | Conversation history |
| `GET /api/notes` · `DELETE /api/notes/{id}` | Notes/to-dos created by the agent |
| `GET /api/insights` | Rating trend, tool stats + hints, promoted/demoted memories, latest evaluation |
| `POST /api/evaluations/run` · `GET /api/evaluations` · `GET /api/evaluations/{run_id}` | Run (uses real LLM calls) and read evaluation results |

## Installation and running

Requirements: **Python 3.11+**, **Node 20.19+ / 22+**, and a free Groq API key from <https://console.groq.com/keys> (only needed to run tasks).

**1. Backend** (from the project root)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
```

**2. Environment variables**

```bash
copy .env.example .env          # macOS/Linux: cp .env.example .env
```

Open `backend/.env` and set `GROQ_API_KEY=<your key>`. Optional: `GROQ_MODEL` (default `openai/gpt-oss-120b`; Groq retires models, see <https://console.groq.com/docs/models>), `MAX_PLAN_STEPS`, `MAX_STEP_RETRIES`, `MAX_LLM_CALLS_PER_TASK`, `TASK_TIMEOUT_SECONDS`, `CORS_ORIGINS`, `DATABASE_PATH`. `.env` is git-ignored; never commit it. Without a key everything except running tasks works, and the UI tells you what to do.

**3. Start the backend** (database + migrations are created automatically on first start)

```bash
uvicorn app.main:get_app --factory --reload --port 8000
```

**4. Start the frontend** (new terminal)

```bash
cd frontend
npm install
npm run dev
```

> **Windows PowerShell error** *"npm.ps1 cannot be loaded... not digitally signed"*: PowerShell's execution policy blocks npm's wrapper script. Use `npm.cmd install` and `npm.cmd run dev` instead (or run the commands from Command Prompt). No security setting needs changing.

Open <http://localhost:5173>. Try: *"What is 15% of 240, and what is that plus 36?"*, upload a document and ask about it, or *"Remember that I prefer metric units"*, then rate the result and watch the Memory and Insights pages.

### Offline UI demo (no API key)

`python scripts/demo_server.py` (from `backend/`) starts the real app with a tiny **scripted stand-in for the LLM** that only understands the five example prompts in the UI. It uses its own database. It exists for UI development and screenshots; it is *not* a model and is never used by the normal server.

## Testing and evaluation

```bash
cd backend
pytest                                   # 170 tests, no network, no API key
```

Covered: plan validation and repair, step/task state transitions, retries and failure reporting, LLM call/time budgets, tool argument validation, calculator safety (code-injection and resource-exhaustion attempts), unknown/shell tool refusal, memory persistence and retrieval, sensitive-data refusal, feedback effects (ranking, guidance, tool hints), the Groq client (429 + `retry-after`, timeouts, 5xx, bad JSON, key never leaked) via `httpx.MockTransport`, API validation and error format, request-log hygiene, and the evaluation harness.

**Live evaluation** (uses your API key and real LLM calls):

```bash
python -m app.evaluation.run                    # all 16 cases
python -m app.evaluation.run --ids calc_basic,docs_lead --min-pass-rate 0.8
```

Cases (`backend/app/evaluation/dataset.json`) check status, required tools, forbidden tools, answer regexes and that secrets are not stored. They run against an isolated temporary database, so your data is untouched, and results appear on the **Insights** page. Re-run after changing prompts, tools or the model to compare pass rate, tool-selection accuracy, average LLM calls and latency.

## Access password (for deployments)

Set `ACCESS_PASSWORD` in `backend/.env` (or as an environment variable on your host) to require a shared password for every `/api` route except `/api/health`. The UI then shows an unlock screen and sends the password in the `X-Access-Password` header. The comparison is constant-time, and 10 wrong guesses from one client within 5 minutes return `429`. **Always set it on a public deployment**, otherwise anyone can spend your LLM quota. It is a single shared secret over HTTPS, not per-user authentication.

## Security notes

* No arbitrary code or shell execution; the calculator walks a whitelisted AST; the knowledge base is addressed by id, never by path.
* Tool arguments are strictly validated; validation errors never echo input values.
* Tool results and documents are labelled as untrusted data in prompts (mitigates, but cannot fully eliminate, prompt injection).
* The API key is read from the environment, sent only in the `Authorization` header, and never logged or returned.
* Keys, passwords, card and ID numbers are redacted from tasks/feedback and refused as memories/notes.

## Limitations and future improvements

* **Not verified against the live Groq API in this repository's build environment** (no key was available): the client follows Groq's documented OpenAI-compatible JSON-mode API and is tested against a mocked transport. Run the live evaluation once with your key to confirm results for your chosen model.
* Single-user by design. There are no accounts; instead an optional **shared access password** (`ACCESS_PASSWORD`, see below) protects the whole API. Leave it empty only when running on localhost.
* Retrieval is lexical (BM25), not semantic; embeddings would improve recall.
* Memory re-ranking is a simple +1/−1 signal per rated task and cannot tell *why* a task went badly.
* Tasks run in-process; a task interrupted by a server restart stays `running`. A job queue would fix this.
* Planned: streaming progress (SSE), embeddings-based retrieval, per-user accounts, an LLM-as-judge option for open-ended evaluation, a frontend test suite, CI on GitHub Actions.

## GitHub

**Suggested repository description:** *Self-learning AI agent: LLM task planning, validated tool calling, persistent memory and feedback-driven improvement. FastAPI · React · SQLite · Groq.*

**Suggested topics:** `ai-agent` `llm` `fastapi` `react` `sqlite` `tool-calling` `agentic-ai` `pydantic` `groq`

**Suggested screenshots** (save in `docs/` and link here): (1) task execution panel with steps and tool log, (2) a failed task showing honest failure reporting, (3) Memory page with feedback-derived guidance and retrieval preview, (4) Insights page with tool stats and an evaluation run.

```bash
git init
git add .
git commit -m "Initial commit: self-learning AI agent"
git branch -M main
git remote add origin https://github.com/<you>/self-learning-agent.git
git push -u origin main
```
