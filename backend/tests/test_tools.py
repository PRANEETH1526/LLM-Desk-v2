"""Tool + local-sandbox tests. Exercises every built-in tool and the path jail."""

from __future__ import annotations

import pytest

from app.sandbox.local import LocalSandboxProvider
from app.tools.base import ToolContext
from app.tools.registry import default_registry

WORKDIR = "/home/user/repo"


@pytest.fixture
async def sandbox():
    provider = LocalSandboxProvider()
    sbx = await provider.create(workdir=WORKDIR)
    yield sbx
    await sbx.close()


@pytest.fixture
def registry():
    return default_registry()


def _ctx(sandbox, **kw):
    return ToolContext(sandbox=sandbox, workdir=WORKDIR, op_timeout=30.0, **kw)


async def test_write_then_read(sandbox, registry):
    ctx = _ctx(sandbox)
    r = await registry.invoke("write_file", {"path": "src/a.py", "content": "print(1)\n"}, ctx)
    assert r.ok, r.output
    assert r.output["created"] is True

    r = await registry.invoke("read_file", {"path": "src/a.py"}, ctx)
    assert r.ok
    assert r.output["content"] == "print(1)\n"


async def test_list_dir(sandbox, registry):
    ctx = _ctx(sandbox)
    await registry.invoke("write_file", {"path": "a.txt", "content": "x"}, ctx)
    await registry.invoke("write_file", {"path": "sub/b.txt", "content": "y"}, ctx)
    r = await registry.invoke("list_dir", {"path": "."}, ctx)
    assert r.ok
    names = {e["name"]: e["type"] for e in r.output["entries"]}
    assert names["a.txt"] == "file"
    assert names["sub"] == "dir"


async def test_read_missing_file(sandbox, registry):
    ctx = _ctx(sandbox)
    r = await registry.invoke("read_file", {"path": "nope.txt"}, ctx)
    assert not r.ok
    assert "not found" in r.output["error"].lower()


async def test_run_shell(sandbox, registry):
    ctx = _ctx(sandbox)
    r = await registry.invoke("run_shell", {"command": "git --version"}, ctx)
    assert r.ok
    assert "git version" in r.output["stdout"].lower()


async def test_run_shell_nonzero_exit(sandbox, registry):
    ctx = _ctx(sandbox)
    r = await registry.invoke(
        "run_shell", {"command": "python -c \"import sys; sys.exit(3)\""}, ctx
    )
    assert not r.ok
    assert r.output["exit_code"] == 3


@pytest.mark.parametrize("bad", ["../escape.txt", "/etc/passwd", "a/../../b.txt"])
async def test_path_jail_blocks_escape(sandbox, registry, bad):
    ctx = _ctx(sandbox)
    r = await registry.invoke("write_file", {"path": bad, "content": "x"}, ctx)
    assert not r.ok
    assert "rejected" in r.output["error"].lower()


async def test_write_records_diff(sandbox, registry):
    recorded = []

    async def recorder(path, before, after):
        recorded.append((path, before, after))

    ctx = _ctx(sandbox, record_diff=recorder)
    await registry.invoke("write_file", {"path": "f.txt", "content": "v1"}, ctx)
    await registry.invoke("write_file", {"path": "f.txt", "content": "v2"}, ctx)
    assert recorded[0] == ("f.txt", None, "v1")
    assert recorded[1] == ("f.txt", "v1", "v2")


async def test_git_flow(sandbox, registry):
    ctx = _ctx(sandbox)
    # init a repo in the sandbox
    await sandbox.run("git init -q && git config user.email t@t.com && git config user.name t")
    await registry.invoke("write_file", {"path": "hello.txt", "content": "hi\n"}, ctx)

    r = await registry.invoke("git_diff", {}, ctx)
    assert r.ok
    assert "hello.txt" in r.output["diff"]

    # git_commit takes the approved paths; see tests/test_approval_scope.py for
    # the invariant that nothing outside them is ever committed.
    r = await registry.invoke(
        "git_commit", {"message": "add hello", "paths": ["hello.txt"]}, ctx
    )
    assert r.ok, r.output
    assert len(r.output["commit_sha"]) >= 7


async def test_unknown_tool(sandbox, registry):
    ctx = _ctx(sandbox)
    r = await registry.invoke("does_not_exist", {}, ctx)
    assert not r.ok


async def test_tool_specs_shape(registry):
    tools = registry.openai_tools()
    names = {t["function"]["name"] for t in tools}
    assert {"read_file", "write_file", "list_dir", "run_shell", "git_diff"} <= names
    for t in tools:
        assert t["type"] == "function"
        assert "parameters" in t["function"]
