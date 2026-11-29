# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

An open-source, non-commercial **mobile AI coding agent**. A user chats with it
like any AI chat app ("add a login screen", "fix this bug"); it clones a real
GitHub repo into an isolated sandbox, edits and runs the code, streams every
step back, and shows a diff that is **only** committed and pushed after the user
explicitly approves. **BYOK** — the user brings their own model provider key and
their own GitHub PAT; nothing is bundled and the service never meters or bills
inference.

The repo has two parts:

- **`backend/`** — the substantive work. Python 3.12+ / FastAPI, fully async.
  Almost all development happens here.
- **root (`lib/`, `android/`, `ios/`, …)** — the Flutter mobile client.
  Secondary; the backend is the source of truth for behavior.

**Read `backend/README.md` first** — it is thorough and current (architecture
table, env vars, API map, design notes, Definition-of-Done status).

## Commands

All backend commands run from `backend/`:

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate     macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

| Task | Command |
|---|---|
| Run the full test suite (hermetic — no network/keys) | `pytest -q` |
| Run one test file | `pytest tests/test_tools.py -q` |
| Run one test | `pytest tests/test_security_hardening.py::test_clone_leaves_no_token_in_git_config` |
| End-to-end flow test | `pytest tests/test_integration_e2e.py -q` |
| Apply DB migrations | `alembic upgrade head` |
| New migration (autogenerate) | `alembic revision --autogenerate -m "msg"` |
| Check models vs. migrations | `alembic check` (also enforced by `tests/test_migrations.py`) |
| Docker provider, real-daemon tier | `pytest tests/test_docker_provider.py -q` (skips without a daemon) |
| Live Docker smoke | `SANDBOX_PROVIDER=docker python -m harness.docker_smoke` |
| Run the API server | `uvicorn app.main:app --port 8000` (interactive docs at `/docs`) |

`pytest` is configured with `asyncio_mode = "auto"` (in `pyproject.toml`), so
`async def test_*` functions need no `@pytest.mark.asyncio` marker. There is no
ruff/mypy config — pytest is the only gate.

**Offline demo (exercises the whole flow with zero external deps):**

```bash
python -m harness.demo_setup     # creates a local bare git repo, prints env vars
# start server with the printed MODEL_ROUTER=mock SANDBOX_PROVIDER=local … vars
python -m harness.cli --attach-demo-image   # drives the full flow, ends with [DONE]
```

**Flutter client** (from repo root): `flutter pub get`, `flutter run`,
`flutter test`, `flutter analyze` (lints via `analysis_options.yaml`).

`dart run tool/agent_smoke.dart [baseUrl]` drives the **real client code**
(`lib/agent/*`) against a live backend on the Dart VM — same `dart:io` networking
and SSE parsing an Android/iOS build uses, minus the GUI. It covers auth → BYOK →
session → attachment upload → streamed tool events → diff → approve, so it is the
fastest way to check a client change against the actual API.

## Architecture — the parts that span multiple files

The agent flow is: **API route → agent loop → tools → sandbox**, with the
**database + git as the durable source of truth** and the sandbox as disposable
scratch space. The seams below are the load-bearing design; understand them
before changing behavior.

### Everything is provider-selected from config (`app/config.py`)

`Settings` is the single source of truth for every tunable, mirrored in
`.env.example`. Three axes swap implementations by env var with no code change:

- `MODEL_ROUTER` — `litellm` (real BYOK calls) vs `mock` (deterministic offline agent)
- `SANDBOX_PROVIDER` — `e2b` (prod micro-VMs) vs `docker` (prod, self-hosted, one
  container per session) vs `local` (in-process, dev/CI only)
- `STORAGE_PROVIDER` — `s3`/MinIO vs `local`

`validate_production_security()` fails startup fast on insecure prod config
(default JWT secret, or `SANDBOX_PROVIDER=local`). The local provider is **never**
an isolation boundary and is rejected in production in two places (config
validation *and* `get_sandbox_provider()`).

### Sandbox seam (`app/sandbox/`) — the extension point for new backends

`base.py` defines the abstraction the entire tool layer targets:

- `Sandbox` — `run(command, timeout, env)`, `write_file`, `read_file`, `exists`,
  `list_dir`, `close`. Every method takes paths **relative to the sandbox root**;
  the tools layer is responsible for jailing user paths first.
- `SandboxProvider` — `create(workdir, metadata)` and optional
  `connect(sandbox_id, workdir)` for reconnect-on-resume (default returns `None` →
  caller recreates).

Three implementations: `local.py` (host temp dir, portable Python file ops, shells
out via bash), `e2b.py` (E2B async SDK, lazily imported), and `docker.py` (one
container per session via the blocking docker SDK, every call offloaded with
`asyncio.to_thread`; commands wrapped in coreutils `timeout`; file I/O via tar
archives). `get_sandbox_provider()` in `app/sandbox/__init__.py` selects between
them. **A new provider implements only this interface**: the tools, agent loop,
and manager all speak solely to `Sandbox`/`SandboxProvider`, so the *only* other
touch points are one branch in `get_sandbox_provider()` and a `SANDBOX_PROVIDER`
value (keep the heavy SDK import lazy, as e2b.py and docker.py do).
`tests/test_docker_provider.py` is the template for a provider's own test: a
fake-SDK tier that always runs, plus a real-backend tier that `skipif`s cleanly
and includes the on-disk git-auth assertion below.

### Git auth must never touch disk/argv/URL (`app/services/github.py`)

This is a fixed security finding (HIGH-1) and every git-touching path must follow
it. The PAT is passed to git **only** through the subprocess environment:

- `remote_url(repo)` returns a **token-free** `https://github.com/owner/repo.git`.
- `auth_env(token)` returns `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_0`/`GIT_CONFIG_VALUE_0`
  env vars injecting an `http.<host>.extraheader` Authorization header.
- `Sandbox.run(..., env=auth)` is how clone/push authenticate. The token never
  appears in the URL, in `.git/config` on disk, or in the process arg list.
- `authenticated_clone_url()` is deliberately a hard error — it used to embed the
  PAT in the URL.

The proof that this holds is `tests/test_security_hardening.py::test_clone_leaves_no_token_in_git_config`,
which does a **real clone and reads `.git/config` off disk** asserting the token
is absent. Any new sandbox provider must pass this same on-disk assertion.

### Sandboxes are ephemeral; DB + git are truth (`app/services/sandbox_manager.py`)

`SessionSandboxManager.acquire()` returns a ready sandbox: reuse in-process →
reconnect by id → else full recreate (new sandbox, clone at `last_commit_sha`,
checkout branch, **re-apply pending unapproved diffs** from the `diffs` table).
Losing a sandbox only costs a re-clone, never correctness — verified in
`tests/test_resume.py`. Clone/push go through `remote_url()` + `auth_env()`, and
git stderr is scrubbed of the token before surfacing.

### Approval-gated commit — the agent can never auto-commit (`app/tools/builtin.py`)

Seven tools, but only a subset are `AUTONOMOUS = {read_file, write_file,
list_dir, run_shell, git_diff}`. `write_file` records a proposed diff (before/after)
via an injected `record_diff` recorder instead of committing. `git_commit` /
`git_push` are excluded from the autonomous set and execute **only** through
`POST /sessions/{id}/approve`. This "never auto-commit" invariant is core — do not
add commit/push into the autonomous path.

**Scope of an approved commit.** `git_commit` *requires* a `paths` argument (the
approved `diffs` rows, passed by the approve route) and commits only those paths:
`git -c core.hooksPath=/dev/null --literal-pathspecs add -- <paths>` then
`commit --only -- <paths>`. Three things are load-bearing and must not be
loosened: no `git add -A` on the commit path (it committed `run_shell` debris —
the bug this replaced), hooks disabled (a `pre-commit` hook can stage extra files
into the commit, and `run_shell` can write one), and `--literal-pathspecs` (a
filename like `[ab].txt` would otherwise act as a glob). `_tool_git_diff`'s
`git add -A -N` is intent-to-add only, so new files appear in the diff — that one
is correct and stays. `tests/test_approval_scope.py` fails on every one of these
if reverted.

### Tool provider seam (`app/tools/base.py`, `registry.py`) — MCP-ready

The agent loop (`app/agent/loop.py`) never calls concrete tools; it talks to
`ToolProvider`s through a `ToolRegistry`. `BuiltinToolProvider` is one provider
conforming to the `ToolProvider` protocol (`specs()` / `invoke()` / `handles()`).
An MCP-backed provider could register alongside it without touching the loop. The
seam exists; MCP itself is intentionally not built.

### Other cross-cutting invariants

- **Path jail** (`app/security/paths.py`): every tool path is normalized and
  confined to the session workdir before hitting the sandbox — defense in depth,
  independent of sandbox isolation. Traversal is rejected.
- **Reconnect-safe SSE**: the agent runs as a background task independent of any
  subscriber; every event is persisted with a monotonic per-session sequence, so a
  dropped mobile connection never kills a run and the client replays with
  `Last-Event-ID`.
- **Bounded external calls**: LLM, E2B, GitHub, and storage calls each have an
  explicit timeout and bounded retry/backoff — no call can hang a session.
- **No secrets in logs/errors**: structlog redacts known-sensitive keys; PATs are
  stripped from git error output; command strings are kept out of timeout messages
  because they can carry auth headers.

## Working in this repo

- The test suite is fully hermetic (SQLite, in-process sandbox, local storage, a
  real local git repo, a scripted fake model router). Keep new tests network-free
  and provider-key-free; follow the existing fakes in `tests/conftest.py`.
- Secrets live in `backend/.env` (gitignored, real keys have lived there). Only
  `backend/.env.example` is tracked. Never commit `.env`, `.venv/`, `*.db`, or
  local storage dirs — both the root and `backend/.gitignore` guard these.
- In `development`/`test` the app creates tables on boot for convenience;
  production relies on Alembic migrations only. Every model change therefore
  needs an autogenerated, reviewed migration; `tests/test_migrations.py` fails
  when models and migrations drift.
