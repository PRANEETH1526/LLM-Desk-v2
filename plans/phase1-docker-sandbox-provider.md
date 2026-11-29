# Phase 1 — Docker Sandbox Provider

**Goal:** Add a third `SandboxProvider` (`SANDBOX_PROVIDER=docker`) that runs one
isolated Docker container per session, alongside the existing `local` and `e2b`
providers — reusing the entire tool/agent surface unchanged. This is the
provider that Phase 2 (Oracle Cloud Always Free) will run in production.

**Non-goals (this phase):** Oracle Cloud deployment, VM provisioning, any change
to tools, the agent loop, routes, DB models, or the git-auth pattern itself.
Docker is added as a *drop-in provider behind the existing seam*.

---

## Phase 0 — Documentation Discovery (DONE — findings below)

**Sources consulted**
- `backend/app/sandbox/base.py` — the `Sandbox` / `SandboxProvider` ABCs (the contract).
- `backend/app/sandbox/local.py` — thread-offload pattern for blocking IO; `_LIVE` reconnect registry; path re-confinement.
- `backend/app/sandbox/e2b.py` — lazy-import pattern, `create`/`connect`, timeout→`SandboxTimeout` mapping, env-not-argv secret passing.
- `backend/app/services/sandbox_manager.py` — how `create()` + `run(..., env=auth)` are used (`_clone_and_prepare`).
- `backend/app/services/github.py` — `remote_url()` (token-free) + `auth_env()` (HIGH-1) — MUST be reused verbatim.
- `backend/app/config.py` — `Settings`, `get_sandbox_provider()` selection, `validate_production_security()`.
- `backend/tests/test_security_hardening.py::test_clone_leaves_no_token_in_git_config` — the on-disk proof to mirror.
- `backend/tests/test_e2b_provider.py` — provider-test template (fake SDK via monkeypatch + real-SDK guard that skips when absent).
- docker-py stable docs: <https://docker-py.readthedocs.io/en/stable/containers.html> — signatures verified below.

**Allowed docker-py APIs (verified against stable docs — do NOT invent others)**
| Call | Signature / return | Notes |
|---|---|---|
| `docker.from_env()` | → `DockerClient` | Reads `DOCKER_HOST` etc. Wrap the whole call in a thread; it does I/O. |
| `client.containers.run(image, command=None, **kwargs)` | → `Container` when `detach=True` | Use `detach=True`. Start with a long-lived `command` (e.g. `["sleep", "infinity"]`) so the container stays up between exec calls. |
| `client.containers.get(id_or_name)` | → `Container` | Reconnect path; raises `docker.errors.NotFound` if gone. |
| `client.images.get(name)` / `client.images.pull(name)` | → `Image` | Pull-if-missing on first create. |
| `container.exec_run(cmd, environment=None, workdir=None, demux=False, ...)` | → `ExecResult(exit_code, output)` | `exit_code` is int (None only when `stream`/`socket`). With `demux=True`, `output` is `(stdout_bytes, stderr_bytes)`. **No per-exec timeout param exists.** |
| `container.put_archive(path, data)` | → `bool` | `data` is a **tar** byte stream; `path` is the *destination directory*. |
| `container.get_archive(path)` | → `(tar_stream, stat)` | Reassemble chunks into a tar, extract the single member. Raises `NotFound` if path missing. |
| `container.reload()` / `container.status` | refresh attrs / `"running"`, `"exited"`, … | Use after `get()` to confirm liveness for `connect()`. |
| `container.stop(timeout=...)` / `container.remove(force=True)` / `container.kill()` | teardown | `close()` should stop+remove (force) and be idempotent. |

**Anti-patterns to AVOID (these do NOT exist / will break):**
- ❌ A `timeout=` kwarg on `exec_run` — Docker's exec API has no timeout. Enforce it ourselves (see below).
- ❌ Calling blocking docker-py methods directly inside `async def` — they block the event loop. **Every** docker-py call goes through `asyncio.to_thread(...)`.
- ❌ Passing the PAT on the command line or writing it to `.git/config`. Reuse `github.auth_env()` and pass via `exec_run(environment=...)` only.
- ❌ `put_archive` with raw file bytes — it requires a tar archive.
- ❌ Assuming `command`/`workdir` shell semantics: `exec_run(cmd)` execs directly. For shell features (pipes, `&&`, our `timeout` prefix) wrap as `["/bin/sh", "-lc", command]`.

**Environment facts (this machine)**
- Docker Desktop **installed** (client v29.6.1) but the **daemon is not running** right now → the real provider test and the `/run` session require the user to start Docker Desktop first.
- `docker` (docker-py) SDK is **NOT installed** in `.venv` → add to `requirements.txt` and install.
- Python 3.14.5; existing suite hermetic (SQLite/local sandbox/local storage).

---

## Design decisions (locked with the user)

1. **Exec model:** docker-py SDK, one long-lived container per session; `run_shell` → `exec_run`; file I/O → tar `put_archive`/`get_archive`; secrets via `exec_run(environment=...)` only.
2. **Base image:** pinned generic dev image, configurable via new `SANDBOX_DOCKER_IMAGE` setting with a sensible default. Proposed default: **`python:3.12-slim`** + `git` ensured at container start (slim images lack git). To avoid an `apt-get` on every create, the default flow is: try `git --version`; if missing, `apt-get update && apt-get install -y --no-install-recommends git`. Document that operators can point `SANDBOX_DOCKER_IMAGE` at a prebaked image with git+runtimes to skip this. (A dedicated Dockerfile for a prebaked image is optional and can come in Phase 2.)
3. **Timeout enforcement:** wrap shell commands as `timeout <n> /bin/sh -lc '<command>'` (coreutils `timeout` is present in debian-based images) for real in-container process termination, AND wrap the blocking thread call in `asyncio.wait_for` as a backstop → raise `SandboxTimeout`.
4. **Isolation hardening (container ≠ VM):** create with `cap_drop=["ALL"]`, `security_opt=["no-new-privileges"]`, `pids_limit`, `mem_limit`, and a non-root user where the image allows. Network stays enabled (git clone/push need it). Document the shared-kernel caveat in the module docstring.
5. **Production posture:** `docker` is a *valid production provider* (unlike `local`). `get_sandbox_provider()` adds a `docker` branch with no prod block; `validate_production_security()` is unchanged (still only rejects `local`).

---

## Phase 1.1 — Config + dependency wiring

**What to implement**
1. `backend/requirements.txt`: add `docker>=7.1  # sandbox orchestrator — imported lazily` under "External integrations".
2. `backend/app/config.py` — add settings near the E2B block:
   ```python
   # --- Sandbox (Docker) ---
   sandbox_docker_image: str = Field(default="python:3.12-slim")
   sandbox_docker_network: str = Field(default="bridge")
   sandbox_docker_mem_limit: str = Field(default="1g")
   sandbox_docker_pids_limit: int = Field(default=512)
   sandbox_docker_cpus: float = Field(default=1.0)
   ```
3. `backend/app/sandbox/base.py::get_sandbox_provider()` — add before the final `raise`:
   ```python
   if provider == "docker":
       from app.sandbox.docker import DockerSandboxProvider
       return DockerSandboxProvider()
   ```
   (No production guard — Docker is allowed in prod. Keep the import lazy.)
4. `backend/.env.example` — document the new `SANDBOX_DOCKER_*` vars mirroring the E2B section's style.

**Verification**
- `grep -n "sandbox_docker_image" app/config.py` returns the field.
- `grep -n 'provider == "docker"' app/sandbox/base.py` returns the branch.
- `.venv/Scripts/python -c "import docker"` succeeds after `pip install -r requirements.txt`.

**Anti-pattern guard:** do not import `docker` at module top level in `base.py` — only inside the branch.

---

## Phase 1.2 — `backend/app/sandbox/docker.py` (the provider)

Copy the *shape* of `e2b.py` (lazy import, `_abs`, `run`/`write_file`/`read_file`/`exists`/`list_dir`/`close`, provider `create`/`connect`) and the *thread-offload discipline* of `local.py`. Concretely:

**Module docstring:** state that this is a real production provider; that container isolation shares the host kernel (unlike E2B micro-VMs), hence the hardening flags; and that all docker-py calls are offloaded to threads because the SDK is blocking.

**`_import_docker()`** — lazy import mirroring `e2b._import_e2b()`, raising `SandboxError` with an install hint if `docker` is missing.

**`class DockerSandbox(Sandbox)`**
- `__init__(self, client, container, workdir)` — store; `self.id = container.id`.
- `_abs(rel_path)` — `posixpath.normpath(posixpath.join(self._workdir, rel_path))` (identical to e2b).
- `async def run(command, timeout=None, env=None)`:
  - `timeout = timeout or settings.sandbox_op_timeout_seconds`.
  - Build `wrapped = f"timeout {int(timeout)} /bin/sh -lc {shlex.quote(command)}"` → `cmd = ["/bin/sh", "-lc", wrapped]` (or exec `timeout` directly).
  - `def _exec(): return self._container.exec_run(cmd, environment=env or None, workdir=self._workdir, demux=True)`.
  - `exit_code, (out, err) = await asyncio.wait_for(asyncio.to_thread(_exec), timeout=timeout + buffer)`.
  - Map `timeout`'s 124 exit code (or `asyncio.TimeoutError`) → `raise SandboxTimeout("Command timed out after {timeout}s")` — **never include `command`** (MED-4 parity).
  - Return `CommandResult(exit_code, out.decode(...,'replace'), err.decode(...,'replace'))`.
- `async def write_file(rel_path, content)`: build an in-memory tar (`tarfile`) with one member named `basename(rel_path)` and the UTF-8 bytes; `mkdir -p` the parent dir via `run`; `await asyncio.to_thread(self._container.put_archive, parent_dir, tar_bytes)`. Re-confine `rel_path` under workdir first (belt-and-suspenders like local).
- `async def read_file(rel_path)`: `stream, _ = await asyncio.to_thread(self._container.get_archive, abs_path)`; reassemble chunks → tar → extract single member → decode. Map `docker.errors.NotFound` → `SandboxError(f"File not found: {rel_path}")`.
- `async def exists(rel_path)`: `run("test -e {shlex.quote(abs)}")`, return `result.exit_code == 0`.
- `async def list_dir(rel_path=".")`: `run` a small `find`/`ls -A -p` or `for` loop that prints `name\ttype`; parse into `DirEntry`. (Prefer a deterministic `sh` one-liner over parsing `ls`.)
- `async def close()`: idempotent stop+remove; swallow `NotFound`. Offload to thread.

**`class DockerSandboxProvider(SandboxProvider)`**
- `async def create(self, *, workdir, metadata=None)`:
  - `client = await asyncio.to_thread(docker.from_env)`; on failure raise `SandboxError` (daemon down).
  - Pull image if absent: `to_thread(client.images.get, image)` except `NotFound` → `to_thread(client.images.pull, image)`.
  - `container = await to_thread(lambda: client.containers.run(image, command=["sleep","infinity"], detach=True, working_dir=workdir, network=settings.sandbox_docker_network, mem_limit=..., pids_limit=..., cap_drop=["ALL"], security_opt=["no-new-privileges"], labels={"app":"mobile-coding-agent", **({"session_id": metadata["session_id"]} if metadata else {})}))`.
  - Wrap as `DockerSandbox`; `await sbx.run(f"mkdir -p {shlex.quote(workdir)}")`; ensure git present (try `git --version`; if non-zero, `apt-get` install). Return sbx.
  - On any exception after container creation, best-effort `close()` then re-raise (mirror manager's create-then-clone try/except).
- `async def connect(self, sandbox_id, *, workdir)`:
  - `container = await to_thread(client.containers.get, sandbox_id)`; `await to_thread(container.reload)`; if `container.status != "running"` → `None`. Wrap + return. Any exception → `return None` (same deliberate fallback as e2b: manager recreates).

**Verification**
- `grep -n "asyncio.to_thread" app/sandbox/docker.py` — every docker-py call is offloaded (no bare blocking call in an `async def`).
- `grep -n "timeout " app/sandbox/docker.py` — command wrapping present; `grep -n "command" app/sandbox/docker.py` shows the command is NOT interpolated into any `SandboxTimeout` message.
- Static import check: `.venv/Scripts/python -c "import ast; ast.parse(open('app/sandbox/docker.py').read())"`.

**Anti-pattern guards**
- ❌ No PAT in argv/URL/config (reuse github helpers; auth only via `run(env=...)`).
- ❌ No blocking docker call outside a thread.
- ❌ No `command` text in timeout exceptions.

---

## Phase 1.3 — Tests (`backend/tests/test_docker_provider.py`)

Two tiers, mirroring `test_e2b_provider.py`'s split so the **suite stays hermetic**:

**Tier A — daemon-free (always run):**
- Monkeypatch `_import_docker` with a fake client/container (fake `exec_run`, `put_archive`, `get_archive`, `get`, `reload`, `status`) and assert:
  - `connect()` wraps a running container; returns `DockerSandbox` with the right id.
  - `connect()` returns `None` when `get`/`reload` raises or `status != "running"`.
  - `run()` wraps the command in a `timeout … sh -lc` form and passes `env` through as `environment=` (assert the fake received it), and that a simulated 124/timeout maps to `SandboxTimeout` **without** the command text.
  - `create()` raises `SandboxError` when `docker.from_env` raises (daemon down).

**Tier B — real daemon (skips cleanly when absent):**
- Guard at top:
  ```python
  def _docker_available():
      try:
          import docker
          docker.from_env().ping()
          return True
      except Exception:
          return False
  pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker daemon not available")
  ```
- `test_docker_roundtrip`: create → write_file → read_file (assert equal) → run `echo`/`exit-code` → list_dir → close (assert container gone via `containers.get` raising `NotFound`).
- **`test_clone_leaves_no_token_in_git_config`** — the load-bearing security proof, mirroring `test_security_hardening.py`: use the `git_remote` fixture as a local bare repo, monkeypatch `github.remote_url` → that path, drive `SessionSandboxManager._clone_and_prepare(sbx, session, TOKEN)` with the Docker sandbox, then `sbx.read_file(".git/config")` **off the container's disk** and assert the TOKEN and `x-access-token` are absent and the `url =` line has no `@`. (This is the same assertion the E2B/local fix passes; a new provider must pass it too.)

**Verification**
- With daemon **down**: `pytest -q` — full suite green, Tier B **skipped**, Tier A passing. Confirm no test errored on a missing daemon.
- With daemon **up** (user starts Docker Desktop): `pytest tests/test_docker_provider.py -q` — all pass, including the on-disk git-auth proof.

**Anti-pattern guard:** Tier B must `skipif`, never `xfail` or hard-fail, when the daemon is absent — the hermetic contract in `conftest.py` must hold.

---

## Phase 1.4 — Review + real run (gates before "done")

Run in order; do not declare Phase 1 done until all pass:
1. **`/code-review`** on the new files (`docker.py`, config/base wiring, test file). Address findings.
2. **`/security-review`** on the diff — expect scrutiny of: container hardening flags, network exposure, the tar file-write path (path traversal via `put_archive`), and the git-auth env handling. Address findings.
3. **Start Docker Desktop** (user action), then run `pytest tests/test_docker_provider.py -q` to execute Tier B — the on-disk git-auth proof must actually run and pass, not just skip.
4. **`/run`** a real session end-to-end against `SANDBOX_PROVIDER=docker`: small real edit → `run_shell` (e.g. run a test) → `git_diff` → approve → commit. Report evidence per row (what ran, what was observed) the same way prior phases were reported.

**Definition of Done (Phase 1)**
- [x] `docker` SDK added to requirements and installed.
- [x] `SANDBOX_DOCKER_*` settings + `.env.example` documented.
- [x] `get_sandbox_provider()` has a `docker` branch (lazy import, no prod block).
- [x] `DockerSandboxProvider`/`DockerSandbox` implement the full `Sandbox`/`SandboxProvider` contract with all docker-py calls thread-offloaded.
- [x] Timeout enforced in-container + backstopped; timeout errors never leak the command.
- [x] Tier A tests pass with no daemon; suite stays hermetic (Tier B skips cleanly).
- [x] Tier B passes with a real daemon, **including the on-disk `.git/config` no-token proof**.
- [ ] `/code-review` and `/security-review` findings resolved. (No record of these reviews in the repo; commit c40e2e4 reworked the cap hardening, but the review output itself isn't captured.)
- [x] A real `/run` docker session: edit → run → diff → approve → commit, reported with evidence.

**Evidence (2026-10-21, Docker Desktop 29.7.2)**
- Daemon down (suite before the chat/migration tests were added): `pytest -q` →
  104 passed, 3 skipped (Tier B).
- Daemon up: `pytest tests/test_docker_provider.py -v` → 16 passed, including
  `test_docker_roundtrip`, `test_docker_run_real_timeout_maps_without_command`,
  and `test_clone_leaves_no_token_in_git_config`.
- `python -m harness.docker_smoke` → exit 0: `run_shell` printed `mul(6,7)=42`,
  pushed SHA matched the remote's `main`, PAT absent from `.git/config`.
- Real HTTP session, `SANDBOX_PROVIDER=docker`, remote served by a `git daemon`
  container on the session network, model scripted (write_file → run_shell →
  git_diff → answer): `POST /sessions` created a container and cloned (19.4 s),
  SSE streamed all three tool calls (`run_shell` exit 0), `POST /approve`
  committed `357e47e` and pushed it (present in the remote, authored with the
  user's email), close + resume built a fresh container at `357e47e` (16.5 s)
  with a token-free `.git/config`, `CapDrop=[NET_RAW]`, `no-new-privileges`,
  1 GiB memory, 512 pids.
- Found during the run (not provider-specific): approval ran `git add -A`, so
  the commit also contained `__pycache__/app.cpython-312.pyc`, written by
  `run_shell` and never shown in the reviewed diff. **Fixed** — `git_commit` now
  commits only the approved paths with hooks disabled; re-running
  `harness.docker_smoke` on a live container reports `approved paths: ['app.py']`
  / `files in commit: ['app.py']` while `git_diff` still shows the `.pyc` as an
  uncommitted working-tree change. Covered by `tests/test_approval_scope.py`.

---

## Open items to confirm during execution
- **Default image:** `python:3.12-slim` (needs a one-time git install per container) vs. a heavier prebaked image. Slim keeps pulls small; if repos need other runtimes, operators override `SANDBOX_DOCKER_IMAGE`. Revisit if the git-install-on-create latency is annoying → consider a tiny prebaked Dockerfile in Phase 2.
- **Non-root user:** `python:3.12-slim` runs as root by default. Decide whether to `useradd` + run as non-root inside the container, or rely on `cap_drop`/`no-new-privileges`. Cheapest safe default: keep `cap_drop=["ALL"]` + `no-new-privileges`; add a non-root user only if `/security-review` calls for it.
