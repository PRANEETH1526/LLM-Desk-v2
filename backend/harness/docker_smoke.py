"""Real end-to-end smoke of the Docker sandbox provider.

Drives the ACTUAL production code paths against a LIVE container:

  DockerSandboxProvider.create() -> real container
  SessionSandboxManager._clone_and_prepare() -> real clone with the HIGH-1
      env-only git auth (github.remote_url() + github.auth_env())
  BuiltinToolProvider tools -> write_file (edit) -> run_shell -> git_diff ->
      git_commit (the approval-path tool) -> git_push
  read .git/config off the container -> prove the PAT never touched disk
  provider.close() -> teardown

No real GitHub, no LLM key, no host paths: the "remote" is a bare repo created
*inside* the container, so the whole thing is deterministic and self-contained.
This is the provider analog of the offline harness, for SANDBOX_PROVIDER=docker.

Run (PowerShell), from backend/ with the venv:
    $env:DOCKER_HOST = (docker context inspect --format '{{.Endpoints.docker.Host}}')
    $env:SANDBOX_PROVIDER = "docker"
    .venv\\Scripts\\python -m harness.docker_smoke
"""

from __future__ import annotations

import asyncio
import os
import sys

# Force the docker provider before importing app modules (settings are cached).
os.environ.setdefault("SANDBOX_PROVIDER", "docker")
os.environ.setdefault("ENVIRONMENT", "development")

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FAKE_PAT = "github_pat_SMOKE_SHOULD_NEVER_TOUCH_DISK"


def mark(msg: str) -> None:
    print(f"\n[SMOKE] {msg}", flush=True)


def detail(msg: str) -> None:
    print(f"        {msg}", flush=True)


async def main() -> int:
    from app.config import get_settings
    from app.db.models import Session as SessionModel
    from app.sandbox import get_sandbox_provider
    from app.services import github
    from app.services.sandbox_manager import SessionSandboxManager
    from app.tools.base import ToolContext
    from app.tools.builtin import BuiltinToolProvider

    settings = get_settings()
    assert settings.sandbox_provider.lower() == "docker", settings.sandbox_provider
    workdir = settings.sandbox_workdir

    provider = get_sandbox_provider()
    mark(f"Provider selected: {type(provider).__name__} (SANDBOX_PROVIDER={settings.sandbox_provider})")

    mark("Creating a real container ...")
    sbx = await provider.create(workdir=workdir, metadata={"session_id": "smoke"})
    detail(f"container id: {sbx.id}")

    failures: list[str] = []
    try:
        # 1) Build a bare remote INSIDE the container (containers can't see host paths).
        mark("Setting up an in-container git remote (/srv/remote.git) ...")
        setup = await sbx.run(
            "set -e; "
            "git config --global user.email seed@example.com; "
            "git config --global user.name Seed; "
            "mkdir -p /srv/seed && cd /srv/seed && git init -q && "
            "printf 'def add(a, b):\\n    return a + b\\n' > app.py && "
            "printf '# demo repo\\n' > README.md && "
            "git add -A && git commit -q -m initial && git branch -M main && "
            "git clone -q --bare /srv/seed /srv/remote.git",
            timeout=90,
        )
        detail(f"remote setup exit={setup.exit_code}")
        if setup.exit_code != 0:
            detail(f"stderr: {setup.stderr[-400:]}")
            failures.append("remote setup failed")

        # 2) Clone via the REAL production path (env-only auth, token-free URL).
        github.remote_url = lambda repo: "/srv/remote.git"  # in-process override
        mgr = SessionSandboxManager()
        session = SessionModel(
            id="smoke", user_id="u", repo_full_name="owner/repo", branch="main",
            model_provider="anthropic", model_name="mock",
        )
        mark("Cloning into the container via SessionSandboxManager._clone_and_prepare (PAT via env) ...")
        await mgr._clone_and_prepare(sbx, session, FAKE_PAT)
        detail("clone complete")

        # 3) Drive the real builtin tools: edit -> run_shell -> diff -> commit -> push.
        diffs: list[tuple] = []

        async def record_diff(path, before, after):
            diffs.append((path, before, after))

        ctx = ToolContext(
            sandbox=sbx, workdir=workdir, repo_full_name="owner/repo", branch="main",
            git_token=FAKE_PAT, git_author_email="agent@example.com",
            record_diff=record_diff, op_timeout=settings.sandbox_op_timeout_seconds,
        )
        tools = BuiltinToolProvider()

        mark("TOOL write_file: edit app.py (add mul())")
        r = await tools.invoke("write_file", {
            "path": "app.py",
            "content": "def add(a, b):\n    return a + b\n\n\ndef mul(a, b):\n    return a * b\n",
        }, ctx)
        detail(f"ok={r.ok} display={r.display!r}")
        if not r.ok:
            failures.append("write_file failed")

        mark("TOOL run_shell: python -c 'import app; print(app.mul(6,7))'")
        r = await tools.invoke("run_shell", {
            "command": "python -c \"import app; print('mul(6,7)=' + str(app.mul(6, 7)))\"",
        }, ctx)
        detail(f"ok={r.ok} exit={r.output.get('exit_code')}")
        detail(f"stdout: {r.output.get('stdout', '').strip()!r}")
        if r.output.get("stderr", "").strip():
            detail(f"stderr: {r.output.get('stderr', '').strip()[-300:]!r}")
        if not r.ok or "mul(6,7)=42" not in r.output.get("stdout", ""):
            failures.append("run_shell did not produce mul(6,7)=42")

        mark("TOOL git_diff: uncommitted changes")
        r = await tools.invoke("git_diff", {}, ctx)
        diff_text = r.output.get("diff", "")
        for line in diff_text.splitlines():
            print("        | " + line, flush=True)
        if "def mul" not in diff_text:
            failures.append("git_diff missing the edit")

        mark("APPROVE -> TOOL git_commit (approved paths only)")
        # The approval endpoint passes exactly the paths from the pending diffs;
        # run_shell's .pyc debris above must NOT end up in the commit.
        approved = [path for path, _before, _after in diffs]
        detail(f"approved paths: {approved}")
        r = await tools.invoke(
            "git_commit", {"message": "smoke: add mul()", "paths": approved}, ctx
        )
        commit_sha = r.output.get("commit_sha", "")
        detail(f"ok={r.ok} commit_sha={commit_sha[:12]}")
        if not r.ok or not commit_sha:
            detail(f"output: {r.output}")
            failures.append("git_commit failed")

        committed = await sbx.run("git show --name-only --format= -z HEAD")
        committed_files = [p for p in committed.stdout.split("\0") if p]
        detail(f"files in commit: {committed_files}")
        if committed_files != approved:
            failures.append(
                f"commit contains unreviewed files: {committed_files} != {approved}"
            )

        mark("TOOL git_push -> in-container remote")
        r = await tools.invoke("git_push", {}, ctx)
        detail(f"ok={r.ok} display={r.display!r}")
        if not r.ok:
            detail(f"output: {r.output}")
            failures.append("git_push failed")

        # 4) Prove the push landed in the remote and the SHAs match.
        mark("Verify: commit present in the in-container remote")
        r = await sbx.run("git --git-dir=/srv/remote.git log --oneline -2")
        for line in r.stdout.splitlines():
            detail("remote log: " + line)
        remote_head = await sbx.run("git --git-dir=/srv/remote.git rev-parse main")
        detail(f"remote main = {remote_head.stdout.strip()[:12]}  (local commit = {commit_sha[:12]})")
        if commit_sha and remote_head.stdout.strip() != commit_sha:
            failures.append("pushed SHA does not match remote main")

        # 5) Security proof (live): the PAT is nowhere in the container's .git/config.
        mark("Security proof: read .git/config off the container")
        cfg = await sbx.read_file(".git/config")
        no_token = FAKE_PAT not in cfg and "x-access-token" not in cfg
        url_line = next((l for l in cfg.splitlines() if "url =" in l), "")
        detail(f"origin url line: {url_line.strip()!r}")
        detail(f"token absent from .git/config: {no_token}")
        if not no_token or "@" in url_line:
            failures.append("PAT leaked into .git/config")

    finally:
        mark("Teardown: closing (stop+remove) the container ...")
        await sbx.close()
        detail("closed")

    print()
    if failures:
        print("[SMOKE][FAIL] " + "; ".join(failures), flush=True)
        return 1
    print("[SMOKE][DONE] docker provider: edit -> run_shell -> diff -> commit -> push all green; "
          "PAT never touched disk.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
