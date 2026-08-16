"""Docker sandbox provider.

One isolated Docker container per session. This is a real *production* provider
(self-hosted, e.g. an Oracle Cloud VM running dockerd) — unlike the local
provider, it is not blocked in production. Each container is created from a
configurable image (``SANDBOX_DOCKER_IMAGE``), the repo is cloned in, and the
container is destroyed on close; the database + git remain the source of truth,
exactly as with the E2B provider.

Two things are load-bearing here and mirror the other providers:

* **Secrets via env, never argv/disk.** The GitHub PAT reaches git only through
  the exec environment (``exec_run(environment=...)``), supplied by
  ``app.services.github.auth_env`` — never on the command line and never written
  into ``.git/config``. Proven by ``tests/test_docker_provider.py``, which clones
  into a container and reads ``.git/config`` off the container's disk.
* **Every op is time-bounded.** ``exec_run`` has no timeout of its own, so shell
  commands are wrapped in coreutils ``timeout`` for real in-container process
  termination, with an ``asyncio.wait_for`` backstop. Timeout messages never
  echo the command (it can carry an auth header — MED-4 parity).

Isolation note: containers share the host kernel (unlike E2B micro-VMs), so
containers are created with reduced capabilities (Docker's default set minus
NET_RAW — full cap_drop breaks apt/pip/chown for the in-container build tooling),
``no-new-privileges``, and pid/memory/cpu caps as defense in depth.

The ``docker`` SDK is **synchronous/blocking**; the rest of the app is async, so
every SDK call is offloaded with ``asyncio.to_thread`` to keep the event loop
free (the same discipline ``local.py`` uses for blocking file IO).
"""

from __future__ import annotations

import asyncio
import io
import posixpath
import shlex
import tarfile

from app.config import get_settings
from app.sandbox.base import (
    CommandResult,
    DirEntry,
    Sandbox,
    SandboxError,
    SandboxProvider,
    SandboxTimeout,
)

# Exit code coreutils `timeout` uses when it kills a command that ran too long.
_TIMEOUT_EXIT_CODE = 124


def _import_docker():
    """Lazily import the docker SDK so the dependency is only needed when
    ``SANDBOX_PROVIDER=docker``. Mirrors ``e2b._import_e2b``."""
    try:
        import docker  # type: ignore

        return docker
    except ImportError as exc:  # pragma: no cover - exercised only without the dep
        raise SandboxError(
            "docker SDK not installed. Install `docker` to use "
            "SANDBOX_PROVIDER=docker."
        ) from exc


class DockerSandbox(Sandbox):
    def __init__(self, client, container, workdir: str):
        self._client = client
        self._container = container
        self._workdir = workdir
        self.id = container.id

    def _abs(self, rel_path: str) -> str:
        """Resolve a sandbox-relative path against the workdir and re-confine it
        to the workdir root. The tools layer already jails user paths; this is
        belt-and-suspenders (same posture as LocalSandbox._abs)."""
        candidate = posixpath.normpath(posixpath.join(self._workdir, rel_path))
        root = self._workdir.rstrip("/") + "/"
        if candidate != self._workdir and not candidate.startswith(root):
            raise SandboxError(f"Path escapes sandbox root: {rel_path!r}")
        return candidate

    async def run(
        self,
        command: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        settings = get_settings()
        timeout = timeout or settings.sandbox_op_timeout_seconds
        # Real in-container termination via coreutils `timeout`, exec'd directly
        # (no redundant wrapping shell); the command runs under a single
        # non-login `sh -c` so pipes/&&/redirections work without sourcing
        # profile scripts into stdout. Secrets ride in `environment`, never argv.
        cmd = ["timeout", str(int(timeout)), "/bin/sh", "-c", command]

        def _exec():
            return self._container.exec_run(
                cmd,
                environment=env or None,
                workdir=self._workdir,
                demux=True,
            )

        try:
            # Backstop the in-container timeout in case `timeout` is unavailable
            # or the daemon hangs; give the coreutils timeout a few seconds to
            # win first so we can report its 124 exit code cleanly.
            exit_code, output = await asyncio.wait_for(
                asyncio.to_thread(_exec), timeout=timeout + 15
            )
        except asyncio.TimeoutError as exc:
            # Do NOT include `command`: it can carry an auth header/URL that would
            # leak to logs and the client (MED-4). Available in debug logs only.
            raise SandboxTimeout(f"Command timed out after {timeout}s") from exc

        stdout_b, stderr_b = output if output is not None else (None, None)
        stdout = (stdout_b or b"").decode("utf-8", errors="replace")
        stderr = (stderr_b or b"").decode("utf-8", errors="replace")
        if exit_code == _TIMEOUT_EXIT_CODE:
            raise SandboxTimeout(f"Command timed out after {timeout}s")
        return CommandResult(
            exit_code=exit_code if exit_code is not None else -1,
            stdout=stdout,
            stderr=stderr,
        )

    async def write_file(self, rel_path: str, content: str) -> None:
        abs_path = self._abs(rel_path)
        parent = posixpath.dirname(abs_path) or "/"
        name = posixpath.basename(abs_path)
        # Ensure the parent directory exists (put_archive won't create it).
        mk = await self.run(f"mkdir -p {shlex.quote(parent)}")
        if mk.exit_code != 0:
            raise SandboxError(f"Could not create directory {parent}: {mk.stderr}")

        data = content.encode("utf-8")
        tar_bytes = _make_tar(name, data)

        def _put():
            return self._container.put_archive(parent, tar_bytes)

        ok = await asyncio.to_thread(_put)
        if not ok:
            raise SandboxError(f"Failed to write file: {rel_path}")

    async def read_file(self, rel_path: str) -> str:
        docker = _import_docker()
        abs_path = self._abs(rel_path)

        def _get():
            return self._container.get_archive(abs_path)

        try:
            stream, _stat = await asyncio.to_thread(_get)
        except docker.errors.NotFound as exc:
            raise SandboxError(f"File not found: {rel_path}") from exc
        except Exception as exc:  # docker.errors.APIError etc.
            raise SandboxError(f"File not found: {rel_path}") from exc

        raw = b"".join(stream)
        member_bytes = _extract_single(raw)
        if member_bytes is None:
            raise SandboxError(f"Not a file: {rel_path}")
        return member_bytes.decode("utf-8", errors="replace")

    async def exists(self, rel_path: str) -> bool:
        abs_path = self._abs(rel_path)
        result = await self.run(f"test -e {shlex.quote(abs_path)}")
        return result.exit_code == 0

    async def list_dir(self, rel_path: str = ".") -> list[DirEntry]:
        abs_path = self._abs(rel_path)
        check = await self.run(f"test -d {shlex.quote(abs_path)}")
        if check.exit_code != 0:
            raise SandboxError(f"Not a directory: {rel_path}")
        # Emit "type<TAB>name" per entry via a deterministic shell loop (avoids
        # parsing `ls` output). `printf` expands the tab consistently across
        # POSIX shells; `echo` would not (dash expands \t, bash leaves it literal).
        # Directories are marked "d", everything else "f".
        script = (
            f"cd {shlex.quote(abs_path)} && for e in * .*; do "
            '[ "$e" = "." ] || [ "$e" = ".." ] || [ ! -e "$e" ] && continue; '
            'if [ -d "$e" ]; then printf \'d\\t%s\\n\' "$e"; '
            'else printf \'f\\t%s\\n\' "$e"; fi; done'
        )
        result = await self.run(script)
        entries: list[DirEntry] = []
        seen: set[str] = set()
        for line in result.stdout.splitlines():
            if "\t" not in line:
                continue
            kind, _, name = line.partition("\t")
            if not name or name in seen:
                continue
            seen.add(name)
            entries.append(DirEntry(name=name, type="dir" if kind == "d" else "file"))
        entries.sort(key=lambda e: e.name)
        return entries

    async def close(self) -> None:
        """Stop and remove the container, and close the docker client so its
        connection pool is released. Idempotent — a missing container is fine."""

        def _teardown():
            try:
                self._container.remove(force=True)
            except Exception:  # already gone / daemon hiccup
                pass
            # Release the client's underlying HTTP connection pool / socket so it
            # doesn't leak across the many sessions a long-running server handles.
            try:
                self._client.close()
            except Exception:  # pragma: no cover - best effort
                pass

        await asyncio.to_thread(_teardown)


def _make_tar(name: str, data: bytes) -> bytes:
    """Build an in-memory tar with a single regular-file member for put_archive."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo(name=name)
        info.size = len(data)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _extract_single(raw_tar: bytes) -> bytes | None:
    """Return the bytes of the single regular file in a get_archive tar, or None
    if the archive holds no regular file (e.g. a directory)."""
    with tarfile.open(fileobj=io.BytesIO(raw_tar), mode="r") as tar:
        for member in tar.getmembers():
            if member.isfile():
                f = tar.extractfile(member)
                return f.read() if f is not None else b""
    return None


class DockerSandboxProvider(SandboxProvider):
    async def create(self, *, workdir: str, metadata: dict | None = None) -> Sandbox:
        docker = _import_docker()
        settings = get_settings()
        image = settings.sandbox_docker_image

        def _connect_client():
            return docker.from_env()

        try:
            client = await asyncio.to_thread(_connect_client)
        except Exception as exc:
            raise SandboxError(
                "Could not connect to the Docker daemon "
                "(is it running / is DOCKER_HOST set?)"
            ) from exc

        await self._ensure_image(client, image)

        labels = {"app": "mobile-coding-agent"}
        if metadata and metadata.get("session_id"):
            labels["session_id"] = str(metadata["session_id"])

        def _run_container():
            return client.containers.run(
                image,
                command=["sleep", "infinity"],
                detach=True,
                working_dir=workdir,
                network=settings.sandbox_docker_network,
                mem_limit=settings.sandbox_docker_mem_limit,
                nano_cpus=int(settings.sandbox_docker_cpus * 1e9),
                pids_limit=settings.sandbox_docker_pids_limit,
                # Docker's default capability set is already a curated, hardened
                # subset (no SYS_ADMIN / SYS_PTRACE / NET_ADMIN). Keep it so normal
                # dev tooling works: apt/dpkg, pip builds, and chmod/chown all need
                # the default caps (CHOWN / DAC_OVERRIDE / FOWNER / SETUID / SETGID)
                # even when running as root — cap_drop=ALL breaks them with EPERM.
                # Drop only NET_RAW (raw sockets / packet crafting) as a low-cost
                # extra. Stronger isolation for untrusted multi-tenant workloads
                # would need gVisor / Kata / rootless — a Phase-2 consideration.
                cap_drop=["NET_RAW"],
                security_opt=["no-new-privileges:true"],
                labels=labels,
                tty=False,
                auto_remove=False,
            )

        container = await asyncio.to_thread(_run_container)
        sandbox = DockerSandbox(client, container, workdir)
        try:
            mk = await sandbox.run(f"mkdir -p {shlex.quote(workdir)}")
            if mk.exit_code != 0:
                raise SandboxError(f"Could not create workdir {workdir}: {mk.stderr}")
            await self._ensure_git(sandbox)
        except Exception:
            await sandbox.close()
            raise
        return sandbox

    async def connect(self, sandbox_id: str, *, workdir: str) -> Sandbox | None:
        """Reconnect to a still-running container by id (resume fast-path).

        Returns None on any failure (container gone, daemon error, wrong state)
        so ``SessionSandboxManager.acquire`` provisions a fresh one and re-applies
        pending diffs from the database — same deliberate fallback as the E2B
        provider. The container/git are ephemeral; the DB is the source of truth.
        """
        try:
            docker = _import_docker()

            def _reconnect():
                client = docker.from_env()
                container = client.containers.get(sandbox_id)
                container.reload()
                return client, container

            client, container = await asyncio.to_thread(_reconnect)
        except Exception:
            return None
        if getattr(container, "status", None) != "running":
            return None
        return DockerSandbox(client, container, workdir)

    async def _ensure_image(self, client, image: str) -> None:
        """Pull the image if it isn't present locally."""
        docker = _import_docker()

        def _get_or_pull():
            try:
                client.images.get(image)
            except docker.errors.ImageNotFound:
                client.images.pull(image)

        try:
            await asyncio.to_thread(_get_or_pull)
        except Exception as exc:
            raise SandboxError(f"Could not obtain image {image!r}: {exc}") from exc

    async def _ensure_git(self, sandbox: DockerSandbox) -> None:
        """Guarantee git is available in the container. Slim base images ship
        without it; install once via apt. Operators can prebake git into
        ``SANDBOX_DOCKER_IMAGE`` to skip this step entirely."""
        check = await sandbox.run("git --version")
        if check.exit_code == 0:
            return
        install = await sandbox.run(
            "apt-get update && apt-get install -y --no-install-recommends git",
            timeout=180,
        )
        if install.exit_code != 0:
            raise SandboxError(
                "git is not available in the sandbox image and could not be "
                f"installed: {install.stderr[-500:]}"
            )
