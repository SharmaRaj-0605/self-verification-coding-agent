# Veriforge

![Veriforge logo](frontend/assets/logo.webp)

**Forge code. Verify everything.**

Veriforge is a self-verifying, multi-file Python coding agent. It explores a project, recalls relevant memory, creates an adaptive plan, reproduces the issue, generates a minimal patch, verifies the patch, repairs failures, and asks for smart approval before applying risky changes.

![Veriforge UI reference](docs/ui-reference.webp)

## Features

- ZIP upload, GitHub URL and local-project ingestion
- Chat prompt with slash-command-ready workflow: `/fix`, `/explain`, `/test`, `/verify`, `/memory`, `/benchmark`, `/diff`, `/undo`, `/settings`
- Hybrid code retrieval: ripgrep exact search, Python symbol extraction and deterministic hashed-token semantic fallback
- Cheap + strong free-tier Gemini model routing with request tracking
- Mock mode when no Gemini key is configured
- LangGraph-ready agent orchestration and Celery background worker
- Project, episodic and preference memory with keyword recall and secret rejection
- NeMo Guardrails configuration plus deterministic Python safety checks
- Docker sandbox verification with no network by default
- pytest, Ruff, mypy, Bandit, Semgrep, coverage, secret scanning and test-integrity checks
- Maximum five repair attempts with failure classification
- Smart approval before applying patches
- Download patch, download updated project ZIP and generate verification reports
- SWE-bench Lite evaluation: 10-task smoke sample, fixed 25-task sample, metrics and core ablations
- Light premium animated UI with Monaco diff editor
- JWT login endpoints, PostgreSQL/pgvector schemas, Redis/Celery infrastructure and GitHub Actions CI

## Architecture

```text
Browser (HTML/CSS/JavaScript + Monaco)
                │
                ▼
          FastAPI gateway
                │
      ┌─────────┼──────────┬──────────────┐
      ▼         ▼          ▼              ▼
    Agent   Indexing  Verification  Evaluation
      │         │          │              │
      └──── Celery + Redis events ────────┘
                │
       PostgreSQL + pgvector
                │
       Local Docker workspace volume
```

### Services

| Service | Responsibility |
|---|---|
| `api` | Gateway, auth, projects, tasks, SSE events, approvals, downloads, frontend |
| `agent` | LangGraph-ready workflow, model routing, guardrails, memory, patch generation |
| `worker` | Celery background task execution |
| `indexing` | Project indexing, symbols, embeddings, exact and hybrid search |
| `verification` | Allowlisted checks, Docker sandbox runner, secret/test-integrity checks |
| `evaluation` | SWE-bench Lite sample, metrics and ablations |
| `postgres` | PostgreSQL with pgvector and schema-per-service tables |
| `redis` | Celery broker, cache and event transport |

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
├── SPEC.md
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

Without a Gemini key, Veriforge runs in transparent mock mode. It still exercises ingestion, retrieval, planning, patch creation, verification, approval and reporting, but model-generated code fixes require a key.

### Run tests without Docker

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall shared services tests
```

## Configuration

Copy `.env.example` to `.env`:

```env
GEMINI_API_KEY=
LLM_CHEAP_MODEL=gemini-3.5-flash-lite
LLM_STRONG_MODEL=gemini-3.8-flash
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
DATABASE_URL=postgresql+psycopg://veriforge:veriforge@postgres:5432/veriforge
REDIS_URL=redis://redis:6379/0
JWT_SECRET=change-me
LANGSMITH_API_KEY=
MAX_REPAIR_ATTEMPTS=5
MAX_PROJECT_MB=100
SANDBOX_IMAGE=veriforge-verification:latest
```

Defaults use Gemini free-tier models: Flash-Lite for cheap tasks and Flash for strong coding/repair tasks. Free-tier limits are per project and can change; check Google AI Studio before large benchmark runs. The provider is OpenAI-compatible, so `LLM_BASE_URL`, `LLM_API_KEY` and model names can be changed for Groq, OpenRouter or OpenAI.

## Main API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Gateway health and mock-mode status |
| `POST` | `/api/auth/login` | Create access and refresh JWTs |
| `GET` | `/api/projects` | List projects |
| `POST` | `/api/projects` | Add GitHub or local project |
| `POST` | `/api/projects/upload` | Upload ZIP project |
| `DELETE` | `/api/projects/{id}` | Hard-delete project and memory |
| `POST` | `/api/tasks` | Create and run an agent task |
| `GET` | `/api/tasks/{id}` | Task, events, patch and verification |
| `GET` | `/api/tasks/{id}/events` | Server-Sent Events stream |
| `POST` | `/api/tasks/{id}/approve` | Apply approved patch |
| `GET` | `/api/tasks/{id}/patch` | Download `.patch` |
| `GET` | `/api/tasks/{id}/report` | Verification report |
| `GET` | `/api/projects/{id}/download` | Download project ZIP |
| `POST` | `/api/memory` | Add memory |
| `GET` | `/api/memory/{project_id}` | List project memory |

## Agent workflow

```text
Understand task
→ redact secrets and check prompt injection
→ recall project/session/episodic memory
→ hybrid codebase retrieval
→ adaptive plan
→ baseline/reproduction checks
→ minimal patch
→ guardrail and patch-size checks
→ full verification
→ repair up to five attempts
→ smart approval
→ apply / download / report
→ save outcome to episodic memory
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
- Raw logs/traces should expire after 30 days; projects and memory remain until user deletion.

## Evaluation

The evaluation service provides:

- 10-task SWE-bench Lite smoke sample
- fixed 25-task stratified sample placeholder
- resolved rate
- first-attempt and repair-success rates
- average attempts
- regressions
- requests per solved task
- failure classes
- ablations: no repair loop, no hybrid retrieval, no memory

Before publishing results, replace placeholder sample IDs with the exact fixed SWE-bench Lite task IDs used in the study. The agent must never see the gold patch or hidden test patch. Report subset results honestly; do not present them as a full SWE-bench Lite score.

## Development notes

- Code is intentionally concise: standard library first, dependencies only where they remove real complexity.
- Python is supported deeply first; JavaScript/TypeScript support is a later phase.
- GitHub pull-request creation requires GitHub OAuth/token integration and is intentionally not faked.
- Mutation testing, cloud deployment and local-model comparison are later phases.
- The JSON store supports local/demo mode; PostgreSQL/pgvector schemas are included, but full database-backed persistence is not yet wired into every service.
- Celery infrastructure is included; the current UI task path runs through the agent service synchronously.
- API routes are intended for local/trusted use; production deployment still needs enforced authentication, HTTPS and rate limiting.

## Roadmap

1. Replace placeholder benchmark IDs with the final fixed SWE-bench Lite sample.
2. Add GitHub OAuth and pull-request creation.
3. Add Gemini embedding calls within free-tier limits.
4. Add mutation testing and generated edge-case tests.
5. Add JavaScript/TypeScript language support.
6. Compare free Gemini models with a local RTX 3050 model.
7. Deploy the microservices to cloud infrastructure.

## Licence

No licence has been added yet. All rights reserved unless a licence file is added.
