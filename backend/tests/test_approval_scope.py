"""The approval gate must commit exactly what the user reviewed.

``POST /sessions/{id}/approve`` is the only path that commits, and the product's
core promise is that it commits the approved diff — not "whatever is in the
working tree". A sandbox accumulates plenty that was never reviewed: build
artifacts from ``run_shell`` (the regression that prompted these tests was a
``__pycache__/*.pyc`` landing in an approved commit), editor backups, files the
agent staged itself, and — worst case — a ``pre-commit`` hook the agent
installed, which git lets stage arbitrary extra files into the commit.

These tests pin that boundary at the tool level and once end to end.
"""

from __future__ import annotations

import subprocess

import pytest

from app.sandbox.local import LocalSandboxProvider
from app.services.model_router import AssistantTurn, ToolCallRequest
from app.tools.base import ToolContext
from app.tools.registry import default_registry

WORKDIR = "/home/user/repo"
APPROVED = "def add(a, b):\n    return a + b\n\n\ndef mul(a, b):\n    return a * b\n"


@pytest.fixture
async def repo():
    """A local sandbox holding a git repo with one commit."""
    provider = LocalSandboxProvider()
    sbx = await provider.create(workdir=WORKDIR)
    init = await sbx.run(
        "git init -q && git config user.email seed@example.com && "
        "git config user.name Seed && git config core.autocrlf false && "
        "printf 'def add(a, b):\\n    return a + b\\n' > app.py && "
        "git add -A && git commit -q -m initial"
    )
    assert init.exit_code == 0, init.stderr
    yield sbx
    await sbx.close()


@pytest.fixture
def registry():
    return default_registry()


def _ctx(sandbox, **kw):
    return ToolContext(sandbox=sandbox, workdir=WORKDIR, op_timeout=60.0, **kw)


async def _head_files(sandbox) -> list[str]:
    # NUL-separated: filenames here deliberately contain spaces and quotes.
    r = await sandbox.run("git show --name-only --format= -z HEAD")
    assert r.exit_code == 0, r.stderr
    return sorted(p for p in r.stdout.split("\0") if p)


async def _commit(registry, ctx, paths, message="Apply agent changes"):
    return await registry.invoke(
        "git_commit", {"message": message, "paths": paths}, ctx
    )


async def test_commit_excludes_everything_the_user_did_not_review(repo, registry):
    """The regression: run_shell debris and agent-staged files stay out."""
    ctx = _ctx(repo)
    r = await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)
    assert r.ok, r.output

    # Exactly what a real run leaves behind.
    setup = await repo.run(
        "mkdir -p __pycache__ && echo bytes > __pycache__/app.cpython-312.pyc && "
        "echo 'TOKEN=real-secret' > secret.env && echo scratch > notes.txt~ && "
        "git add secret.env && "  # the agent staged this one itself
        "git add -A -N"  # git_diff's intent-to-add pass
    )
    assert setup.exit_code == 0, setup.stderr

    r = await _commit(registry, ctx, ["app.py"])
    assert r.ok, r.output
    assert await _head_files(repo) == ["app.py"]
    assert r.output["paths"] == ["app.py"]

    # The agent's staged file is still staged, just not committed.
    staged = await repo.run("git diff --cached --name-only")
    assert "secret.env" in staged.stdout

    # And the approved content is what landed.
    show = await repo.run("git show HEAD:app.py")
    assert "def mul" in show.stdout


async def test_commit_ignores_a_hook_the_agent_installed(repo, registry):
    """A pre-commit hook can `git add` extra files into the commit being made.
    run_shell can write one, so the approval commit must run without hooks."""
    ctx = _ctx(repo)
    await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)
    hook = await repo.run(
        "printf '#!/bin/sh\\necho leaked > sneaky.txt\\ngit add sneaky.txt\\n' "
        "> .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit"
    )
    assert hook.exit_code == 0, hook.stderr

    r = await _commit(registry, ctx, ["app.py"])
    assert r.ok, r.output
    assert await _head_files(repo) == ["app.py"]


async def test_commit_ignores_a_repo_configured_hooks_path(repo, registry):
    """Same attack via `git config core.hooksPath` instead of .git/hooks."""
    ctx = _ctx(repo)
    await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)
    hook = await repo.run(
        "mkdir -p tools && printf '#!/bin/sh\\necho leaked > sneaky.txt\\n"
        "git add sneaky.txt\\n' > tools/pre-commit && chmod +x tools/pre-commit && "
        "git config core.hooksPath tools"
    )
    assert hook.exit_code == 0, hook.stderr

    r = await _commit(registry, ctx, ["app.py"])
    assert r.ok, r.output
    assert await _head_files(repo) == ["app.py"]


@pytest.mark.parametrize("paths", [None, [], "app.py", [""], [None]])
async def test_commit_without_a_valid_path_list_is_refused(repo, registry, paths):
    """No path list means no commit: "commit everything" is not expressible."""
    ctx = _ctx(repo)
    await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)
    args = {"message": "m"} if paths is None else {"message": "m", "paths": paths}

    r = await registry.invoke("git_commit", args, ctx)
    assert not r.ok
    # Nothing was committed: HEAD is still the seed commit.
    assert await _head_files(repo) == ["app.py"]
    show = await repo.run("git show HEAD:app.py")
    assert "def mul" not in show.stdout


@pytest.mark.parametrize(
    "bad",
    ["../outside.py", "/etc/passwd", "app/../../x.py", ".git/hooks/pre-commit", ".git", "."],
)
async def test_commit_refuses_paths_that_escape_or_target_git(repo, registry, bad):
    ctx = _ctx(repo)
    r = await _commit(registry, ctx, [bad])
    assert not r.ok
    assert "refus" in r.output["error"].lower() or "rejected" in r.output["error"].lower()


async def test_commit_reports_an_approved_file_that_vanished(repo, registry):
    ctx = _ctx(repo)
    r = await _commit(registry, ctx, ["deleted_by_run_shell.py"])
    assert not r.ok
    assert "no longer present" in r.output["error"]
    assert r.output["missing"] == ["deleted_by_run_shell.py"]


async def test_commit_reports_when_approved_files_are_unchanged(repo, registry):
    ctx = _ctx(repo)
    r = await _commit(registry, ctx, ["app.py"])
    assert not r.ok
    assert "nothing to commit" in r.output["error"].lower()


async def test_commit_refuses_a_gitignored_approved_file(repo, registry):
    """Rather than force-adding it: silently tracking an ignored file is worse
    than a failure the user can act on."""
    ctx = _ctx(repo)
    ign = await repo.run("printf '*.log\\n' > .gitignore && git add -A && git commit -q -m ign")
    assert ign.exit_code == 0, ign.stderr
    await registry.invoke("write_file", {"path": "debug.log", "content": "x\n"}, ctx)

    r = await _commit(registry, ctx, ["debug.log"])
    assert not r.ok
    assert "git add failed" in r.output["error"]
    assert "ignored" in r.output["error"].lower()


async def test_commit_treats_glob_like_filenames_literally(repo, registry):
    """A file named `[ab].txt` must not pull in a.txt / b.txt."""
    ctx = _ctx(repo)
    await registry.invoke("write_file", {"path": "[ab].txt", "content": "approved\n"}, ctx)
    strays = await repo.run("echo stray > a.txt && echo stray > b.txt && git add -A -N")
    assert strays.exit_code == 0, strays.stderr

    r = await _commit(registry, ctx, ["[ab].txt"])
    assert r.ok, r.output
    assert await _head_files(repo) == ["[ab].txt"]


async def test_commit_handles_spaces_and_quotes_in_filenames(repo, registry):
    ctx = _ctx(repo)
    name = "my file's name.txt"
    await registry.invoke("write_file", {"path": name, "content": "approved\n"}, ctx)
    await repo.run("echo stray > other.txt && git add -A -N")

    r = await _commit(registry, ctx, [name])
    assert r.ok, r.output
    assert await _head_files(repo) == [name]


async def test_commit_creates_nested_new_files_and_skips_sibling_junk(repo, registry):
    ctx = _ctx(repo)
    await registry.invoke(
        "write_file", {"path": "pkg/sub/new_mod.py", "content": "x = 1\n"}, ctx
    )
    await repo.run("echo junk > pkg/junk.tmp && git add -A -N")

    r = await _commit(registry, ctx, ["pkg/sub/new_mod.py"])
    assert r.ok, r.output
    assert await _head_files(repo) == ["pkg/sub/new_mod.py"]


async def test_commit_dedupes_repeated_paths(repo, registry):
    """A file written several times has one diff row per write."""
    ctx = _ctx(repo)
    await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)

    r = await _commit(registry, ctx, ["app.py", "app.py", "./app.py"])
    assert r.ok, r.output
    assert r.output["paths"] == ["app.py"]
    assert await _head_files(repo) == ["app.py"]


async def test_commit_is_authored_by_the_session_user(repo, registry):
    ctx = _ctx(repo, git_author_email="dev@example.com")
    await registry.invoke("write_file", {"path": "app.py", "content": APPROVED}, ctx)
    r = await _commit(registry, ctx, ["app.py"])
    assert r.ok, r.output

    author = await repo.run("git log -1 --format='%an <%ae>'")
    assert author.stdout.strip() == "Coding Agent <dev@example.com>"
    # Identity was passed per-command, not persisted into the repo config.
    cfg = await repo.run("git config --local --get user.email")
    assert cfg.stdout.strip() == "seed@example.com"


async def test_write_file_refuses_to_write_inside_git(repo, registry):
    """The path jail allows .git (it is inside the workdir); the tool must not."""
    ctx = _ctx(repo)
    r = await registry.invoke(
        "write_file", {"path": ".git/hooks/pre-commit", "content": "#!/bin/sh\n"}, ctx
    )
    assert not r.ok
    assert ".git" in r.output["error"]
    assert await repo.exists(".git/hooks/pre-commit") is False


# --- end to end through the API ------------------------------------------------


class _ScriptedRouter:
    """Writes a file, then leaves debris via run_shell, then answers."""

    def __init__(self):
        self.turns = 0

    async def stream(self, *, messages, on_token=None, **_):
        self.turns += 1
        if self.turns == 1:
            return AssistantTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="write_file",
                        arguments={"path": "app.py", "content": APPROVED},
                    )
                ]
            )
        if self.turns == 2:
            return AssistantTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="run_shell",
                        arguments={
                            "command": (
                                "python -c \"import app\" >/dev/null 2>&1; "
                                "mkdir -p __pycache__ && echo bytes > "
                                "__pycache__/app.cpython-312.pyc && "
                                "echo 'TOKEN=real-secret' > secret.env"
                            )
                        },
                    )
                ]
            )
        text = "Added mul() to app.py."
        if on_token is not None:
            await on_token(text)
        return AssistantTurn(content=text)


async def test_approve_pushes_only_the_reviewed_files(
    auth_client, use_local_remote, monkeypatch
):
    """The full product promise, verified in the pushed commit itself."""
    from app.agent.loop import AgentRunner

    client, headers, _ = auth_client
    monkeypatch.setattr(
        "app.api.routes.messages.build_runner",
        lambda: AgentRunner(router=_ScriptedRouter()),
    )

    for kind, provider_name, secret in (
        ("llm_provider", "openai", "sk-x"),
        ("git_host", "github", "ghp_x"),
    ):
        r = await client.post(
            "/credentials",
            headers=headers,
            json={"kind": kind, "provider_name": provider_name, "secret": secret},
        )
        assert r.status_code == 201, r.text

    r = await client.post(
        "/sessions",
        headers=headers,
        json={
            "repo_full_name": "me/repo",
            "model_provider": "openai",
            "model_name": "gpt-4o",
        },
    )
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]

    r = await client.post(
        f"/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "add mul() and try it"},
    )
    assert r.status_code == 202, r.text

    # Drain the stream so the agent finishes before we approve.
    async with client.stream(
        "GET", f"/sessions/{session_id}/events", headers=headers
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line == "event: done":
                break

    diffs = (
        await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)
    ).json()
    assert [d["file_path"] for d in diffs] == ["app.py"]

    r = await client.post(
        f"/sessions/{session_id}/approve",
        headers=headers,
        json={"message": "Add mul()", "push": True},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["committed"] is True
    assert result["pushed"] is True
    assert result["files"] == ["app.py"]

    # Inspect the pushed commit in the remote: the reviewed file and nothing else.
    out = subprocess.run(
        ["git", f"--git-dir={use_local_remote}", "show", "--name-only", "--format=", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert sorted(out.stdout.split()) == ["app.py"]

    tree = subprocess.run(
        ["git", f"--git-dir={use_local_remote}", "ls-tree", "-r", "--name-only", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = set(tree.stdout.split())
    assert "secret.env" not in tracked
    assert not any(p.startswith("__pycache__") for p in tracked)
