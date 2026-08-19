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

from app.sandbox.base import (
    CommandResult,
    DirEntry,
    Sandbox,
    SandboxError,
    SandboxProvider,
    SandboxTimeout,
)


def _is_wsl_bash_shim(path: str) -> bool:
    """True for the Windows ``bash`` launchers that are NOT a POSIX shell.

    ``C:\\Windows\\System32\\bash.exe`` is the WSL relay launcher and
    ``…\\Microsoft\\WindowsApps\\bash.exe`` is the Store app-execution alias for
    it. On a machine with no installed WSL distro these fail every command with
    a cryptic ``WSL (… - Relay) ERROR: … execvpe(/bin/bash) failed`` instead of
    running the command — so they must never be picked as our shell. We match on
    the *immediate parent directory* (``System32`` / ``WindowsApps``), which is
    what distinguishes them from Git for Windows' real ``bash.exe`` (whose parent
    is ``bin``) — anchored to the parent so an unrelated install merely located
    under such a path isn't misclassified.
    """
    parent = os.path.basename(os.path.dirname(os.path.normcase(path)))
    return parent in (os.path.normcase("system32"), os.path.normcase("windowsapps"))


def _resolve_bash() -> str | None:
    """Locate a real POSIX ``bash`` explicitly, never trusting ambient PATH order.

    On Windows, ``shutil.which("bash")`` frequently resolves to the WSL relay
    shim in ``System32`` (or the Store alias) before Git for Windows' bash,
    depending on how the shell that launched the process was set up. Selecting
    that shim makes every sandbox command fail with an opaque WSL relay error.
    We therefore skip those shims and hunt for Git for Windows' bash directly.
    """
    override = os.environ.get("LOCAL_SANDBOX_BASH")
    if override and os.path.isfile(override):
        return override
    # A set-but-missing override (typo, moved install) falls through to normal
    # detection so it degrades to the clear "no bash" error rather than a raw
    # FileNotFoundError from create_subprocess_exec.

    if os.name != "nt":
        return shutil.which("bash")

    candidates: list[str] = []

    # 1. Git for Windows ships bash next to git. Derive its install root from
    #    wherever ``git`` resolves (…\\Git\\cmd\\git.exe or
    #    …\\Git\\mingw64\\bin\\git.exe -> …\\Git\\bin\\bash.exe).
    git = shutil.which("git")
    if git:
        d = os.path.dirname(git)
        # Walk up to the install root (the dir that contains ``bin``).
        for _ in range(3):
            candidates.append(os.path.join(d, "bin", "bash.exe"))
            candidates.append(os.path.join(d, "usr", "bin", "bash.exe"))
            d = os.path.dirname(d)

    # 2. Well-known install locations.
    for base in (
        os.environ.get("ProgramW6432"),
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        r"C:\Program Files",
        r"C:\Program Files (x86)",
    ):
        if base:
            candidates.append(os.path.join(base, "Git", "bin", "bash.exe"))
            candidates.append(os.path.join(base, "Git", "usr", "bin", "bash.exe"))

    for c in candidates:
        if not _is_wsl_bash_shim(c) and os.path.isfile(c):
            return c

    # 3. Last resort: any ``bash`` on PATH that is not a known shim.
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        c = os.path.join(entry, "bash.exe")
        if not _is_wsl_bash_shim(c) and os.path.isfile(c):
            return c

    return None


# Prefer a POSIX shell so command quoting matches the production (Linux) sandbox.
# On Windows this is Git for Windows' bash (the WSL launcher shim is excluded).
_BASH = _resolve_bash()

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
        elif os.name == "nt":
            # No real POSIX bash found. Falling through to cmd.exe would run the
            # WSL relay shim on any ``bash …`` command and fail with an opaque
            # "WSL (… - Relay) ERROR" — name the actual missing dependency instead.
            raise SandboxError(
                "The local sandbox needs a POSIX shell, but no Git for Windows "
                "'bash.exe' was found (only the WSL launcher shim, which fails "
                "without an installed Linux distro). Install Git for Windows "
                "(https://git-scm.com/download/win) or set LOCAL_SANDBOX_BASH to "
                "your bash.exe path."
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
