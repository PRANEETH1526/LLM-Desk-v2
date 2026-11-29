# Mobile AI Coding Agent — Backend

Backend for a coding assistant that lives on a phone. A user chats with it like
any AI chat app ("add a login screen", "fix this bug"), and unlike a normal
chatbot it clones a real GitHub repo into an isolated sandbox, edits and runs the
code, streams every step back, and shows a diff that is **only** committed and
pushed once the user explicitly approves.

This directory is the backend; the Flutter mobile client lives at the repo root
and talks to it purely over the API below. Everything is exposed as a clean
async API plus a functional CLI test harness that exercises the whole flow end
to end.

---

## Contents

- [Architecture](#architecture)
- [Quick start (offline demo, ~5 min)](#quick-start-offline-demo-5-min)
- [Running the test suite](#running-the-test-suite)
- [Real setup (BYOK: your keys, your repo)](#real-setup-byok-your-keys-your-repo)
- [Environment variables](#environment-variables)
- [Database & migrations](#database--migrations)
- [API overview](#api-overview)
- [Deploying to Fly.io](#deploying-to-flyio)
- [Design notes & assumptions](#design-notes--assumptions)
- [Definition of Done — status](#definition-of-done--status)

---

## Architecture

| Component | Implementation |
|---|---|
| API layer | FastAPI, fully async |
| Auth | JWT bearer, email + password (bcrypt) |
| Credential store | Encrypted-at-rest (Fernet) BYOK LLM keys + GitHub PAT, per user |
| Model router | LiteLLM **SDK mode** — provider/model/key chosen per session, nothing hardcoded |
| Model providers | Pluggable adapters (OpenAI, Anthropic, Gemini, Groq, Mistral, DeepSeek, OpenRouter, Ollama, any OpenAI-compatible endpoint): key-format detection, live validation, model discovery stored per connection |
| Sandbox orchestrator | E2B micro-VMs (`SANDBOX_PROVIDER=e2b`) or one Docker container per session (`docker`, self-hosted) in prod; an in-process local sandbox for tests/offline dev |
| Core tools | Plain function-calling tools: `read_file`, `write_file`, `list_dir`, `run_shell`, `git_diff`, `git_commit`, `git_push` |
| Chat/session layer | Persisted sessions, messages, tool-call events; one SSE stream per session with `Last-Event-ID` reconnect. Separate repo-free chat threads (`/chat`) for plain conversation |
| Attachments | S3-compatible object storage (MinIO in dev) via pre-signed uploads; images passed to the model as multimodal input |
| Database | Postgres (asyncpg) in prod, SQLite (aiosqlite) in dev/test; SQLAlchemy 2.0 + Alembic |

**Tool provider seam (MCP-ready).** The agent loop only talks to
`ToolProvider`s via a `ToolRegistry` (`app/tools/`). The built-in tools are one
provider; an MCP-backed provider could be registered later with a single line
and **no change to the agent loop**. The seam is built; the MCP feature is not
(intentionally out of scope).

```
app/
  config.py          logging.py         main.py            # settings, structured logs, app factory
  security/          crypto · jwt · passwords · paths      # Fernet, JWT, bcrypt, sandbox path-jail
  db/                base.py · models.py                   # async engine, SQLAlchemy 2.0 models
  api/routes/        auth · credentials · providers · sessions · messages · chat · attachments · health
  services/          credentials · model_router · github · storage · events · sandbox_manager · rate_limit
  services/providers/ registry.py · base.py · adapters/    # model-provider detection, validation, discovery
  sandbox/           base.py · local.py · e2b.py · docker.py  # Sandbox abstraction + three providers
  tools/             base.py · builtin.py · registry.py    # ToolProvider protocol + built-in tools
  agent/             loop.py                               # model <-> tool cycle, streams events
alembic/             migrations
harness/             demo_setup.py · cli.py · docker_smoke.py  # offline demo, end-to-end CLI, live Docker smoke
tests/               unit + integration (mock LLM/E2B/Docker SDK, real git/storage)
```

---

## Quick start (offline demo, ~5 min)

Runs the **entire flow with zero external dependencies** — no LLM key, no E2B, no
GitHub, no S3. Uses a deterministic mock agent (`MODEL_ROUTER=mock`), the local
sandbox, local storage, and a local bare git repo as the "remote".

> Requires Python 3.12+ and `git` on PATH. (Developed/verified on 3.12–3.14.)

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate       macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

**1. Create the demo repo and print the server command:**

```bash
python -m harness.demo_setup
```

**2. Start the backend in demo mode** (copy the `DEMO_REPO_URL` it printed):

```bash
ENVIRONMENT=development MODEL_ROUTER=mock SANDBOX_PROVIDER=local STORAGE_PROVIDER=local \
DATABASE_URL="sqlite+aiosqlite:///./dev.db" \
DEMO_REPO_URL="file:///…/remote.git" \
JWT_SECRET_KEY="a-long-random-string" \
uvicorn app.main:app --port 8000
```

PowerShell equivalent:

```powershell
$env:ENVIRONMENT="development"; $env:MODEL_ROUTER="mock"; $env:SANDBOX_PROVIDER="local"
$env:STORAGE_PROVIDER="local"; $env:DATABASE_URL="sqlite+aiosqlite:///./dev.db"
$env:DEMO_REPO_URL="file:///…/remote.git"; $env:JWT_SECRET_KEY="a-long-random-string"
uvicorn app.main:app --port 8000
```

**3. In another terminal, run the harness:**

```bash
python -m harness.cli --attach-demo-image
```

You will see it: check health → register → store encrypted BYOK keys → start a
session (sandbox created, repo cloned) → upload an image → send a message →
stream the agent's tool-call events over SSE → print the proposed diff →
approve → commit + push → destroy + resume. It ends with
`[DONE] Full flow completed successfully.`

---

## Running the test suite

```bash
cd backend
pip install -r requirements.txt
pytest -q
```

The suite is **hermetic**: it uses SQLite, an in-process sandbox, local storage,
a real local git repo, and a scripted fake model router — no network, no E2B, no
real provider keys. It covers every tool, every endpoint, error paths, and a full
end-to-end integration test (`tests/test_integration_e2e.py`) that walks the
entire Definition of Done. Current status: **122 tests, all passing**. Three of
them (in `tests/test_docker_provider.py`) need a running Docker daemon and skip
cleanly without one.

**Docker sandbox provider.** With Docker running, `pytest tests/test_docker_provider.py -q`
runs the real-container tier, including the check that the PAT never lands in
the container's `.git/config`. `python -m harness.docker_smoke` (with
`SANDBOX_PROVIDER=docker`) drives the real tools against a live container:
edit → `run_shell` → diff → commit → push → teardown.

---

## Real setup (BYOK: your keys, your repo)

To run against a real provider and a real GitHub repo:

1. Start MinIO + Postgres (optional but recommended): `docker compose up -d`
   then create the bucket (compose does this automatically).
2. Configure `.env` (copy `.env.example`): set `SANDBOX_PROVIDER=e2b` +
   `E2B_API_KEY` (or `SANDBOX_PROVIDER=docker` on a host with a Docker daemon),
   `STORAGE_PROVIDER=s3` + `S3_*`, `DATABASE_URL` (Postgres),
   `SECRET_ENCRYPTION_KEY`, `JWT_SECRET_KEY`, and unset `MODEL_ROUTER`/`DEMO_REPO_URL`.
3. `alembic upgrade head` then `uvicorn app.main:app`.
4. Drive it with the harness using your own values:

```bash
python -m harness.cli \
  --provider anthropic --model claude-3-5-sonnet \
  --repo your-org/your-repo \
  --llm-key "sk-ant-…" --github-token "ghp_…" \
  --message "Add a docstring to the main function"
```

The GitHub token needs `repo` scope (clone + push). BYOK means **you** pay the
provider; this service never meters or bills inference.

---

## Environment variables

Every variable is documented in [`.env.example`](.env.example). Highlights:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://…` (prod) or `sqlite+aiosqlite:///./dev.db` (dev) |
| `SECRET_ENCRYPTION_KEY` | Fernet key for encrypting BYOK secrets — **required in production** |
| `JWT_SECRET_KEY` | JWT signing key |
| `SANDBOX_PROVIDER` | `e2b` (prod, micro-VMs), `docker` (prod, self-hosted, one container per session), or `local` (dev/CI only; rejected in production) |
| `E2B_API_KEY` | E2B key when using the `e2b` provider |
| `SANDBOX_DOCKER_IMAGE` / `SANDBOX_DOCKER_NETWORK` / `SANDBOX_DOCKER_MEM_LIMIT` / `SANDBOX_DOCKER_PIDS_LIMIT` / `SANDBOX_DOCKER_CPUS` | Docker provider image (default `python:3.12-slim`; git is installed on first use if missing) and per-container limits |
| `STORAGE_PROVIDER` | `s3` (AWS/MinIO) or `local` (dev) |
| `S3_ENDPOINT_URL` / `S3_BUCKET` / `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | Object storage |
| `MODEL_ROUTER` | `litellm` (real BYOK) or `mock` (offline demo) |
| `DEMO_REPO_URL` | Local repo for offline demo (never set in prod) |
| `RATE_LIMIT_SESSIONS_PER_HOUR` / `RATE_LIMIT_SANDBOXES_PER_HOUR` / `RATE_LIMIT_MESSAGES_PER_HOUR` | Per-user rate limits (the message limit covers agent messages and `/chat` turns) |

Generate a Fernet key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---

## Database & migrations

SQLAlchemy 2.0 models live in `app/db/models.py`; Alembic is configured to read
`DATABASE_URL` from the environment (`alembic/env.py`).

```bash
alembic upgrade head                              # apply migrations
alembic revision --autogenerate -m "describe it"  # create a new migration
alembic downgrade -1                              # roll back one
```

In `development`/`test` the app also creates tables on boot for convenience;
production relies on migrations only. Because dev/test never exercise the
migrations, `tests/test_migrations.py` runs `alembic upgrade head` on an empty
database and then `alembic check`; a model change without a matching migration
fails the suite.

---

## API overview

| Method & path | Description |
|---|---|
| `POST /auth/register` · `POST /auth/login` · `GET /auth/me` | Auth (returns JWT) |
| `POST /credentials` · `GET /credentials` · `DELETE /credentials/{id}` · `POST /credentials/{id}/validate` | BYOK keys (secret never returned) |
| `GET /providers/catalog` · `POST /providers/detect` · `POST /providers/validate` | Provider shortcuts, key-format auto-detection, live key check + model discovery |
| `POST /providers/connect` · `GET /providers` · `GET /providers/{id}/models` · `DELETE /providers/{id}` | Connected model providers: key stored encrypted, discovered models stored with the connection, live re-fetch on demand |
| `POST /chat` · `GET /chat/threads` · `GET /chat/threads/{id}` | Plain repo-free chat: one turn per request (full reply, not streamed); threads persisted for History |
| `POST /sessions` · `GET /sessions` · `GET /sessions/{id}` | Sessions (create = sandbox + clone) |
| `GET /sessions/{id}/diffs` | Proposed / applied diffs |
| `POST /sessions/{id}/approve` | **Approval-gated** commit (+ push) — the only path that commits |
| `GET /sessions/{id}/sandbox` · `POST /sessions/{id}/resume` · `POST /sessions/{id}/close` | Sandbox lifecycle |
| `POST /sessions/{id}/messages` | Send a message (starts the agent as a background task) |
| `GET /sessions/{id}/messages` | Transcript |
| `GET /sessions/{id}/events` | **SSE** stream; supports `Last-Event-ID` (header or `?last_event_id_q=`) |
| `POST /attachments` → upload → `POST /attachments/{id}/complete` | Attachments. The upload target is a pre-signed object-storage URL in production (`direct: true`, no `Authorization` header — the signature is the credential) or this backend's `PUT /attachments/blob/{key}` in local dev (`direct: false`, bearer token required). `complete` verifies the object really landed |
| `GET /healthz` · `GET /readyz` | Liveness / readiness |

Interactive docs at `/docs` when the server is running.

---

## Deploying to Fly.io

A `Dockerfile` and `fly.toml` are included. The container runs
`alembic upgrade head` then `uvicorn` on boot, runs as a non-root user, and has a
`/healthz` healthcheck.

```bash
fly launch --no-deploy            # or `fly apps create <name>` and edit fly.toml
fly secrets set \
  DATABASE_URL="postgresql+asyncpg://…" \
  SECRET_ENCRYPTION_KEY="$(python -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')" \
  JWT_SECRET_KEY="…" \
  E2B_API_KEY="…" \
  S3_ENDPOINT_URL="…" S3_BUCKET="…" S3_ACCESS_KEY_ID="…" S3_SECRET_ACCESS_KEY="…"
fly deploy
```

Use Fly Postgres (or any managed Postgres) for `DATABASE_URL` and Tigris/S3 for
storage. Single deployable service — no Kubernetes, no multi-region.

---

## Design notes & assumptions

- **Never auto-commit.** The model is only given the read/edit/run tools
  autonomously; `git_commit` / `git_push` execute **only** through
  `POST /sessions/{id}/approve` after explicit user approval. `write_file`
  records a pending `diffs` row (before/after); approval commits them.
- **An approved commit contains only reviewed files.** `git_commit` requires the
  approved paths and stages exactly those (`--literal-pathspecs add -- <paths>`
  then `commit --only`), so build artifacts left by `run_shell`, editor backups,
  and files the agent staged itself stay out of the commit. Repository hooks are
  disabled for that commit (`core.hooksPath` aimed at a non-directory), because a
  `pre-commit` hook can `git add` extra files into the commit being created and
  `run_shell` can install one. `write_file` also refuses to write inside `.git`.
  Pinned by `tests/test_approval_scope.py`, including an end-to-end check of the
  pushed commit.
- **Sandboxes are disposable.** The database + git are the source of truth. On
  resume the backend recreates a sandbox, re-clones at the last commit, and
  re-applies any pending (unapproved) diffs — verified in `tests/test_resume.py`.
- **Reconnect-safe streaming.** Every SSE event is persisted with a monotonic
  per-session sequence, and the agent runs as a background task independent of
  any subscriber, so a dropped mobile connection never kills a run; the client
  replays missed events with `Last-Event-ID`.
- **Defense in depth on paths.** Even though sandboxes are isolated, every file
  path a tool touches is normalized and confined to the session workdir
  (`app/security/paths.py`); traversal attempts are rejected.
- **Resilient external calls.** LLM, E2B, GitHub, and storage calls each have an
  explicit timeout and bounded retry/backoff, with failures surfaced to the
  client as an `error` SSE event or a clear HTTP status — no call can hang a
  session indefinitely.
- **No secrets in logs.** Structured logging (structlog) redacts known-sensitive
  keys and PATs are stripped from any git error output.
- **Assumption — bcrypt over passlib.** bcrypt is used directly (passwords are
  SHA-256 pre-hashed to dodge the 72-byte limit) for reliability on newer Python.
- **Assumption — multimodal images inlined.** Image attachments are passed to the
  model as base64 `data:` URIs rather than remote URLs, so it works for any
  provider without requiring a publicly reachable object-store URL.
- **Assumption — single-process scope.** The event fan-out and sandbox cache are
  in-process (matches the "single deployable service" scope). The durable pieces
  (DB event log, `sandbox_runs`) already make horizontal scale-out a Redis swap,
  not a redesign.
- **Local sandbox is dev/CI only.** It is not an isolation boundary and is never
  selected in production (use `e2b` or `docker`). It exists so the suite and the
  offline demo run without E2B or Docker.
- **Docker isolation is a container, not a VM.** Session containers share the
  host kernel, so they run with `no-new-privileges`, `NET_RAW` dropped, and
  memory/pid/CPU caps. Untrusted multi-tenant use would need gVisor/Kata or
  rootless Docker on top.

---

## Definition of Done — status

- [x] A user can register and log in
- [x] A user can add an LLM provider key and a GitHub PAT, both stored encrypted
- [x] A user can start a session against a real repo (sandbox created, repo cloned)
- [x] A user can send a message and receive a streamed response
- [x] The agent can read/edit files and run shell commands in the sandbox, visible as tool-call events in the transcript
- [x] The agent can produce a diff, and the user can approve it to commit and push to GitHub
- [x] A session can be resumed after its sandbox is destroyed on idle timeout, with pending diffs reapplied
- [x] Attachments (image/file) can be uploaded and referenced in a message —
      end to end, including from the Flutter client's Code tab (photo library,
      camera, or file); images reach the model as inlined multimodal input
- [x] The full test suite passes (122 tests), and the README + harness let a new developer run the entire flow locally in minutes
