"""Tests for the Docker sandbox provider.

Two tiers keep the suite hermetic:

* **Tier A** (daemon-free) — fakes the docker SDK via monkeypatch and proves the
  provider's contract: connect() reconnect/fallback, the command-timeout wrapping
  and env-passing, that a timeout never leaks the command, and that a dead daemon
  surfaces as SandboxError. These always run.
* **Tier B** (real daemon) — skips cleanly when no Docker daemon is reachable.
  It does a real container round-trip and, most importantly, the on-disk
  git-auth proof: clone into a container and read ``.git/config`` off the
  container's disk, asserting the PAT never lands there (HIGH-1 parity with
  ``tests/test_security_hardening.py::test_clone_leaves_no_token_in_git_config``).
"""

from __future__ import annotations

import io
import tarfile

import pytest

from app.sandbox.base import SandboxError, SandboxTimeout
from app.sandbox.docker import DockerSandbox, DockerSandboxProvider


# ---------------------------------------------------------------------------
# Tier A — daemon-free (fake SDK)
# ---------------------------------------------------------------------------


class _FakeErrors:
    class NotFound(Exception):
        pass

    class ImageNotFound(Exception):
        pass

    class APIError(Exception):
        pass


class _FakeExecResult(tuple):
    """Mimics docker's ExecResult namedtuple-ish (exit_code, output)."""


class _FakeContainer:
    def __init__(self, cid="container-abc", status="running"):
        self.id = cid
        self.status = status
        self.removed = False
        self.exec_calls: list[dict] = []
        self.put_calls: list[tuple] = []
        # Queue of (exit_code, (stdout, stderr)) to return from exec_run, in order.
        self._exec_results: list[tuple] = []
        # (chunks, stat) that get_archive returns, or an Exception to raise.
        self.get_archive_result = None

    def queue_exec(self, exit_code, stdout=b"", stderr=b""):
        self._exec_results.append((exit_code, (stdout, stderr)))

    def exec_run(self, cmd, environment=None, workdir=None, demux=False):
        self.exec_calls.append(
            {"cmd": cmd, "environment": environment, "workdir": workdir, "demux": demux}
        )
        if self._exec_results:
            return self._exec_results.pop(0)
        return (0, (b"", b""))

    def put_archive(self, path, data):
        self.put_calls.append((path, data))
        return True

    def get_archive(self, path):
        if isinstance(self.get_archive_result, Exception):
            raise self.get_archive_result
        return self.get_archive_result

    def reload(self):
        pass

    def remove(self, force=False):
        self.removed = True


class _FakeImages:
    def __init__(self, has_image=True):
        self._has_image = has_image
        self.pulled = False

    def get(self, image):
        if not self._has_image:
            raise _FakeErrors.ImageNotFound(image)
        return object()

    def pull(self, image):
        self.pulled = True
        return object()


class _FakeContainers:
    def __init__(self, container):
        self._container = container
        self.get_raises = None

    def run(self, *a, **k):
        return self._container

    def get(self, cid):
        if self.get_raises is not None:
            raise self.get_raises
        return self._container


class _FakeClient:
    def __init__(self, container, has_image=True):
        self.containers = _FakeContainers(container)
        self.images = _FakeImages(has_image=has_image)
        self.closed = False

    def close(self):
        self.closed = True


class _FakeDockerModule:
    def __init__(self, client, from_env_raises=None):
        self._client = client
        self._from_env_raises = from_env_raises
        self.errors = _FakeErrors

    def from_env(self):
        if self._from_env_raises is not None:
            raise self._from_env_raises
        return self._client


def _patch_docker(monkeypatch, module):
    monkeypatch.setattr("app.sandbox.docker._import_docker", lambda: module)


async def test_connect_wraps_running_container(monkeypatch):
    container = _FakeContainer(cid="cid-1", status="running")
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = await DockerSandboxProvider().connect("cid-1", workdir="/home/user/repo")
    assert isinstance(sbx, DockerSandbox)
    assert sbx.id == "cid-1"


async def test_connect_none_when_not_running(monkeypatch):
    container = _FakeContainer(cid="cid-1", status="exited")
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    assert await DockerSandboxProvider().connect("cid-1", workdir="/home/user/repo") is None


async def test_connect_none_when_get_raises(monkeypatch):
    container = _FakeContainer()
    client = _FakeClient(container)
    client.containers.get_raises = _FakeErrors.NotFound("gone")
    module = _FakeDockerModule(client)
    _patch_docker(monkeypatch, module)

    assert await DockerSandboxProvider().connect("cid-x", workdir="/home/user/repo") is None


async def test_run_wraps_timeout_and_passes_env(monkeypatch):
    container = _FakeContainer()
    container.queue_exec(0, stdout=b"hello\n", stderr=b"")
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    result = await sbx.run("echo hello", timeout=30, env={"GIT_CONFIG_COUNT": "1"})

    assert result.exit_code == 0
    assert result.stdout == "hello\n"
    call = container.exec_calls[-1]
    # Secrets ride in `environment`, never argv.
    assert call["environment"] == {"GIT_CONFIG_COUNT": "1"}
    assert call["workdir"] == "/home/user/repo"
    # Command is wrapped in coreutils `timeout` under a shell.
    joined = " ".join(call["cmd"])
    assert "timeout 30" in joined
    assert "echo hello" in joined


async def test_run_timeout_exit_code_maps_to_sandbox_timeout_without_command(monkeypatch):
    container = _FakeContainer()
    # 124 is coreutils `timeout`'s kill code. The command carries a fake secret.
    container.queue_exec(124, stdout=b"", stderr=b"")
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    secret_cmd = "git clone https://x-access-token:SUPERSECRET@github.com/x/y.git"
    with pytest.raises(SandboxTimeout) as ei:
        await sbx.run(secret_cmd, timeout=1)
    # MED-4 parity: neither the command nor the embedded secret may leak.
    assert "SUPERSECRET" not in str(ei.value)
    assert "git clone" not in str(ei.value)


async def test_create_raises_when_daemon_down(monkeypatch):
    module = _FakeDockerModule(None, from_env_raises=OSError("cannot connect"))
    _patch_docker(monkeypatch, module)

    with pytest.raises(SandboxError, match="Docker daemon"):
        await DockerSandboxProvider().create(workdir="/home/user/repo")


async def test_close_removes_container_and_closes_client(monkeypatch):
    container = _FakeContainer()
    client = _FakeClient(container)
    module = _FakeDockerModule(client)
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(client, container, "/home/user/repo")
    await sbx.close()
    assert container.removed is True
    assert client.closed is True  # connection pool released (no fd leak)
    # Second close must not raise even though the container is "gone".
    await sbx.close()


async def test_list_dir_parses_tab_separated_output(monkeypatch):
    container = _FakeContainer()
    container.queue_exec(0)  # `test -d` succeeds
    container.queue_exec(  # the printf loop's output
        0, stdout=b"d\tpkg\nf\thello.txt\nf\tmod.py\n"
    )
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    entries = {e.name: e.type for e in await sbx.list_dir(".")}
    assert entries == {"pkg": "dir", "hello.txt": "file", "mod.py": "file"}


async def test_list_dir_raises_when_not_a_directory(monkeypatch):
    container = _FakeContainer()
    container.queue_exec(1)  # `test -d` fails
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    with pytest.raises(SandboxError, match="Not a directory"):
        await sbx.list_dir("nope")


async def test_read_file_reassembles_get_archive_tar(monkeypatch):
    from app.sandbox.docker import _make_tar

    payload = "line1\nline2\n"
    tar_bytes = _make_tar("f.txt", payload.encode("utf-8"))
    container = _FakeContainer()
    # get_archive yields a chunked stream + a stat dict; split to prove reassembly.
    container.get_archive_result = ([tar_bytes[:7], tar_bytes[7:]], {"name": "f.txt"})
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    assert await sbx.read_file("f.txt") == payload


async def test_read_file_missing_maps_to_sandbox_error(monkeypatch):
    container = _FakeContainer()
    container.get_archive_result = _FakeErrors.NotFound("no such file")
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    with pytest.raises(SandboxError, match="File not found"):
        await sbx.read_file("missing.txt")


async def test_write_file_mkdirs_parent_and_tars_content(monkeypatch):
    container = _FakeContainer()
    container.queue_exec(0)  # `mkdir -p <parent>` succeeds
    module = _FakeDockerModule(_FakeClient(container))
    _patch_docker(monkeypatch, module)

    sbx = DockerSandbox(module.from_env(), container, "/home/user/repo")
    await sbx.write_file("pkg/mod.py", "x = 1\n")

    # parent dir created under the workdir
    mkdir_cmd = " ".join(container.exec_calls[-1]["cmd"])
    assert "mkdir -p" in mkdir_cmd and "/home/user/repo/pkg" in mkdir_cmd
    # put_archive targets the parent dir with a tar carrying the file content
    dest, data = container.put_calls[-1]
    assert dest == "/home/user/repo/pkg"
    names = _tar_member_names(data)
    assert names == ["mod.py"]


def _tar_member_names(tar_bytes):
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r") as tar:
        return [m.name for m in tar.getmembers()]


def test_read_file_helpers_roundtrip_tar():
    """The tar build/extract helpers are pure and testable without a daemon."""
    from app.sandbox.docker import _extract_single, _make_tar

    payload = "def add(a, b):\n    return a + b\n"
    tar_bytes = _make_tar("app.py", payload.encode("utf-8"))
    # get_archive returns a tar stream; prove our extractor recovers the bytes.
    extracted = _extract_single(tar_bytes)
    assert extracted.decode("utf-8") == payload
    # A directory-only tar yields None (no regular file member).
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo(name="somedir")
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
    assert _extract_single(buf.getvalue()) is None


# ---------------------------------------------------------------------------
# Tier B — real daemon (skips cleanly when unavailable)
# ---------------------------------------------------------------------------


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


requires_docker = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon not available"
)


@requires_docker
async def test_docker_roundtrip():
    provider = DockerSandboxProvider()
    sbx = await provider.create(workdir="/home/user/repo")
    try:
        await sbx.write_file("hello.txt", "hi there\n")
        assert await sbx.exists("hello.txt") is True
        assert await sbx.read_file("hello.txt") == "hi there\n"

        await sbx.write_file("pkg/mod.py", "x = 1\n")
        entries = {e.name: e.type for e in await sbx.list_dir(".")}
        assert entries.get("hello.txt") == "file"
        assert entries.get("pkg") == "dir"

        run = await sbx.run("echo out; echo err 1>&2; exit 3")
        assert run.exit_code == 3
        assert "out" in run.stdout
        assert "err" in run.stderr
    finally:
        await sbx.close()


@requires_docker
async def test_docker_run_real_timeout_maps_without_command():
    provider = DockerSandboxProvider()
    sbx = await provider.create(workdir="/home/user/repo")
    try:
        secret = "https://x-access-token:REALSECRET@github.com/x/y.git"
        with pytest.raises(SandboxTimeout) as ei:
            await sbx.run(f"sleep 5 # {secret}", timeout=1)
        assert "REALSECRET" not in str(ei.value)
        assert "sleep" not in str(ei.value)
    finally:
        await sbx.close()


@requires_docker
async def test_clone_leaves_no_token_in_git_config(monkeypatch):
    """HIGH-1 proof for the Docker provider: after a real clone, the PAT appears
    nowhere in the container's ``.git/config`` or the origin URL.

    Containers can't see host paths, so the clonable remote is a bare repo built
    *inside* the container; ``github.remote_url`` is pointed at it. auth_env()
    still injects the token via GIT_CONFIG_* env for the clone — the point is to
    prove that env-passed token never lands on disk, regardless of transport.
    """
    from app.db.models import Session as SessionModel
    from app.services import github
    from app.services.sandbox_manager import SessionSandboxManager

    provider = DockerSandboxProvider()
    sbx = await provider.create(workdir="/home/user/repo")
    try:
        setup = await sbx.run(
            "set -e; "
            "git config --global user.email seed@example.com; "
            "git config --global user.name Seed; "
            "mkdir -p /srv/seed && cd /srv/seed && git init -q && "
            "printf 'hi\\n' > README.md && git add -A && "
            "git commit -q -m init && git branch -M main && "
            "git clone -q --bare /srv/seed /srv/remote.git",
            timeout=60,
        )
        assert setup.exit_code == 0, setup.stderr

        monkeypatch.setattr(github, "remote_url", lambda repo: "/srv/remote.git")
        TOKEN = "github_pat_SHOULD_NEVER_TOUCH_DISK"

        mgr = SessionSandboxManager()
        session = SessionModel(
            id="s1", user_id="u1", repo_full_name="o/r", branch="main",
            model_provider="gemini", model_name="m",
        )
        await mgr._clone_and_prepare(sbx, session, TOKEN)

        cfg = await sbx.read_file(".git/config")
        assert TOKEN not in cfg
        assert "x-access-token" not in cfg
        url_lines = [l for l in cfg.splitlines() if "url =" in l]
        assert url_lines, cfg
        assert "@" not in url_lines[0]
    finally:
        await sbx.close()
