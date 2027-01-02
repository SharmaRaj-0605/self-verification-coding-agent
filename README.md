# Veriforge

![Veriforge logo](frontend/assets/logo.webp)

**Forge code. Verify everything.**

Veriforge is a self-verifying, multi-file Python coding agent. A LangGraph workflow explores a project, recalls relevant memory, runs baseline checks, generates a minimal patch, verifies the patch, repairs failures (up to five attempts), and requires explicit confirmation before applying risky changes.

## Features

- ZIP upload, GitHub URL and local-project ingestion
- Chat prompt with slash commands: `/fix`, `/test`, `/verify`, `/memory`, `/runs`
- Hybrid code retrieval: ripgrep keyword search, Tree-sitter symbol extraction and semantic embeddings (local `minishlab/potion-base-8M`, 256-dim, stored in pgvector)
- Free-tier Gemini model with request tracking
- Mock mode when no Gemini key is configured
- LangGraph agent workflow (prepare → attempt → conditional repair loop → finish); tasks dispatched through Celery + Redis to a background worker
- Persistent project memory (keyword recall; PostgreSQL in Compose, JSON file locally)
- Deterministic guardrails: secret redaction, prompt-injection flagging, patch size/path/secret checks
- Docker sandbox verification with no network by default
- pytest, Ruff, mypy, Bandit, Semgrep, coverage, secret scanning and test-integrity checks
- Maximum five repair attempts with failure classification
- Smart approval: unverified patches cannot be applied; risky patches need explicit confirmation
- Download patch, download updated project ZIP and generate verification reports
- Evaluation service records every run (attempts, resolved, failure class) and computes run metrics/ablations
- Light premium animated UI with Monaco diff editor
- Optional HTTP Basic auth, PostgreSQL/pgvector persistence, Redis broker and GitHub Actions CI

## Architecture

```text
Browser (HTML/CSS/JavaScript + Monaco diff editor)
                │
                ▼
          FastAPI gateway ──dispatch──▶ Redis ──▶ Celery worker (agent)
                │                                      │
                │                          ┌───────────┼────────────┐
                │                          ▼           ▼            ▼
                │                       Indexing  Verification  Evaluation
                │                          │           │            │
                └──────────────▶ PostgreSQL + pgvector ◀───────────┘
                                           │
                                  Docker workspace volume
```

### Services

| Service | Responsibility |
|---|---|
| `api` | Gateway, optional Basic auth, projects, tasks (Celery dispatch), SSE events, approvals, downloads, frontend |
| `agent` | LangGraph workflow, guardrails, memory, patch generation |
| `worker` | Celery background task execution |
| `indexing` | Tree-sitter symbols, semantic embeddings, pgvector chunk store, hybrid search |
| `verification` | Allowlisted checks, Docker sandbox runner, secret/test-integrity checks |
| `evaluation` | Records run outcomes; run metrics and ablations |
| `postgres` | PostgreSQL + pgvector: projects, tasks, memories, code chunks, run records |
| `redis` | Celery broker |

## Repository structure

```text
.
├── frontend/                 # Light premium UI
├── services/
│   ├── api/                  # FastAPI gateway
│   ├── agent/                # Agent, memory, guardrails, Celery tasks
│   ├── indexing/             # Code intelligence
│   ├── verification/         # Sandbox and checks
│   └── evaluation/           # Benchmark metrics
├── shared/veriforge_shared/  # Config, models, security, store
├── infra/postgres/           # pgvector + schemas
├── examples/demo_project/    # Small Python demo
├── tests/                    # Dependency-light unit tests
├── docker-compose.yml
└── README.md
```

## Quick start

### Requirements

- Docker and Docker Compose
- Optional: free Gemini API key from Google AI Studio

### Run with Docker

```bash
cp .env.example .env
# Add GEMINI_API_KEY to .env if available. Never commit .env.
docker compose up --build
```

Open:

- Veriforge UI: <http://localhost:8000>
- API docs: <http://localhost:8000/docs>
- Evaluation service: <http://localhost:8004/docs>

Without a Gemini key, Veriforge runs in transparent mock mode. It still exercises ingestion, retrieval, patch creation (a report patch), verification, approval and reporting, but model-generated code fixes require a key. If Redis is unreachable, the gateway falls back to calling the agent synchronously and records that in the task events; without `DATABASE_URL`, state is kept in a JSON file instead of PostgreSQL.

### Run tests without Docker

```bash
pip install -r services/agent/requirements.txt -r services/api/requirements.txt -r services/indexing/requirements.txt -r services/evaluation/requirements.txt httpx
python3 -m unittest discover -s tests -v
python3 -m compileall shared services tests
```

## Configuration

Copy `.env.example` to `.env`:

```env
GEMINI_API_KEY=
LLM_STRONG_MODEL=gemini-3.8-flash
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
DATABASE_URL=
REDIS_URL=redis://redis:6379/0
VERIFY_DOCKER=true
MAX_REPAIR_ATTEMPTS=5
MAX_PROJECT_MB=100
SANDBOX_IMAGE=veriforge-verification:latest
WORKSPACE_VOLUME=veriforge-workspace
VERIFORGE_USERNAME=
VERIFORGE_PASSWORD=
```

The default model is Gemini Flash on the free tier; limits are per project and can change. The provider is OpenAI-compatible, so `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_STRONG_MODEL` can be changed for Groq, OpenRouter or OpenAI. Docker Compose sets `DATABASE_URL` and `REDIS_URL` for the services itself; the empty `DATABASE_URL` above is for running without Compose (JSON store).

## Main API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Gateway health and mock-mode status |
| `GET` | `/api/projects` | List projects |
| `POST` | `/api/projects` | Add GitHub or local project |
| `POST` | `/api/projects/upload` | Upload ZIP project |
| `DELETE` | `/api/projects/{id}` | Hard-delete project and memory |
| `POST` | `/api/tasks` | Create a task and dispatch it to the Celery worker |
| `GET` | `/api/tasks/{id}` | Task, events, patch and verification |
| `GET` | `/api/tasks/{id}/events` | Server-Sent Events stream |
| `POST` | `/api/tasks/{id}/approve` | Apply a verified patch (`{"confirm": true}` required if risky) |
| `GET` | `/api/tasks/{id}/patch` | Download `.patch` |
| `GET` | `/api/tasks/{id}/report` | Verification report |
| `GET` | `/api/projects/{id}/download` | Download project ZIP |
| `POST` | `/api/memory` | Add memory |
| `GET` | `/api/memory/{project_id}` | List project memory |

## Agent workflow

```text
LangGraph: prepare
→ redact secrets and check prompt injection
→ recall project memory
→ hybrid codebase retrieval (ripgrep + Tree-sitter + pgvector embeddings)
→ baseline checks
LangGraph: attempt (loops while verification fails, max five attempts)
→ minimal patch → guardrail checks → git apply --check → full verification
LangGraph: finish
→ smart approval (risky patches need confirmation)
→ apply / download / report
→ save outcome to memory and evaluation service
```

## Security model

- Repository text is treated as untrusted data, never as instructions.
- Secrets are redacted before model calls, logs, traces and memory.
- Patches containing secrets, path traversal or excessive changes are blocked.
- ZIP extraction uses strict workspace path checks.
- Verification commands are allowlisted.
- Verification runs each allowlisted check in a separate sandbox container with no network, CPU/memory/process limits, a read-only root filesystem, dropped Linux capabilities and only the task workspace mounted. The Docker socket is available only to the verification service, never to the sandbox container.
- Test files are hashed so the agent cannot silently weaken tests.
- Risky actions require approval.
- Projects, tasks and memory remain until user deletion.

## Evaluation

After every task, the agent posts the outcome (attempts, resolved or not, failure class,
model requests) to the evaluation service, which stores it in PostgreSQL
(`evaluation.runs`) or a JSONL file locally. `GET /runs` on the evaluation service
(port 8004) lists recorded runs; `POST /metrics` and `POST /ablations` compute
resolved rate, first-attempt and repair-success rates, average attempts, regressions,
requests per solved task and failure-class counts from run records you supply.

## Development notes

- Code is intentionally concise: standard library first, dependencies only where they remove real complexity.
- Python is supported deeply first; JavaScript/TypeScript support is a later phase.
- GitHub pull-request creation requires GitHub OAuth/token integration and is intentionally not faked.
- Mutation testing, cloud deployment and local-model comparison are later phases.
- In Docker Compose, projects/tasks/memories/code chunks/run records persist in PostgreSQL + pgvector. Without `DATABASE_URL` (local demo), a JSON file store is used instead and retrieval scores embeddings in memory.

## Roadmap

1. Add GitHub OAuth and pull-request creation.
2. Add JavaScript/TypeScript language support.
3. Compare free Gemini models with a local RTX 3050 model.
4. Deploy the microservices to cloud infrastructure.

## Licence

Add a licence before public release.
