"""Local, in-process sandbox provider.

Backs each sandbox with a host temp directory. File operations use Python (so
they behave identically on Windows/Linux); ``run`` shells out to the system
shell with the sandbox root as the working directory. Intended for tests and
offline development only — it is NOT an isolation boundary, so it is never used
in production (see ``SANDBOX_PROVIDER``).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import uuid

# Prefer a POSIX shell so command quoting matches the production (Linux) sandbox.
# On Windows this resolves to Git Bash if installed.
_BASH = shutil.which("bash")

from app.sandbox.base import (
    CommandResult,
    DirEntry,
    Sandbox,
    SandboxError,
    SandboxProvider,
    SandboxTimeout,
)

# Registry so ``connect`` can reattach to a still-alive local sandbox within the
# same process (mirrors E2B's reconnect semantics for the resume flow).
_LIVE: dict[str, "LocalSandbox"] = {}


class LocalSandbox(Sandbox):
    def __init__(self, root: str, sandbox_id: str | None = None):
        self.id = sandbox_id or f"local-{uuid.uuid4().hex[:12]}"
        self._root = os.path.abspath(root)
        os.makedirs(self._root, exist_ok=True)
        _LIVE[self.id] = self

    def _abs(self, rel_path: str) -> str:
        # rel_path is already jailed by the tools layer, but re-confine to the
        # host root as belt-and-suspenders.
        candidate = os.path.abspath(os.path.join(self._root, rel_path))
        root = self._root + os.sep
        if candidate != self._root and not candidate.startswith(root):
            raise SandboxError(f"Path escapes sandbox root: {rel_path!r}")
        return candidate

    async def run(
        self,
        command: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        timeout = timeout or 120.0
        proc_env = None
        if env:
            proc_env = {**os.environ, **env}
        if _BASH:
            proc = await asyncio.create_subprocess_exec(
                _BASH,
                "-c",
                command,
                cwd=self._root,
                env=proc_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        else:  # pragma: no cover - platform-dependent fallback
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=self._root,
                env=proc_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            try:
                proc.kill()
            except ProcessLookupError:  # pragma: no cover
                pass
            # Do not include the command in the message: it can contain secrets
            # (e.g. an auth header/URL) that would leak to logs and the client
            # (MED-4). The command is still available in structured debug logs.
            raise SandboxTimeout(
                f"Command timed out after {timeout}s"
            ) from exc
        return CommandResult(
            exit_code=proc.returncode if proc.returncode is not None else -1,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=stderr.decode("utf-8", errors="replace"),
        )

    async def write_file(self, rel_path: str, content: str) -> None:
        path = self._abs(rel_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # Offload blocking IO to a thread.
        await asyncio.to_thread(_write, path, content)

    async def read_file(self, rel_path: str) -> str:
        path = self._abs(rel_path)
        if not os.path.isfile(path):
            raise SandboxError(f"File not found: {rel_path}")
        return await asyncio.to_thread(_read, path)

    async def exists(self, rel_path: str) -> bool:
        return os.path.exists(self._abs(rel_path))

    async def list_dir(self, rel_path: str = ".") -> list[DirEntry]:
        path = self._abs(rel_path)
        if not os.path.isdir(path):
            raise SandboxError(f"Not a directory: {rel_path}")
        entries = []
        for name in sorted(await asyncio.to_thread(os.listdir, path)):
            full = os.path.join(path, name)
            entries.append(DirEntry(name=name, type="dir" if os.path.isdir(full) else "file"))
        return entries

    async def close(self) -> None:
        _LIVE.pop(self.id, None)
        await asyncio.to_thread(shutil.rmtree, self._root, True)


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


class LocalSandboxProvider(SandboxProvider):
    async def create(self, *, workdir: str, metadata: dict | None = None) -> Sandbox:
        root = tempfile.mkdtemp(prefix="sbx-")
        return LocalSandbox(root)

    async def connect(self, sandbox_id: str, *, workdir: str) -> Sandbox | None:
        return _LIVE.get(sandbox_id)
