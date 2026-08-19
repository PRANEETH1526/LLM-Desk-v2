"""Sandbox abstraction.

The agent's tools operate against a ``Sandbox`` — an isolated filesystem +
shell. Three providers implement it:

* ``LocalSandboxProvider`` — runs in a host temp directory; used by tests and
  offline dev. File ops go through Python (portable); only ``run`` shells out.
  Never an isolation boundary, so never selected in production.
* ``E2BSandboxProvider`` — real ephemeral E2B micro-VMs for production.
* ``DockerSandboxProvider`` — one isolated container per session; a self-hosted
  production provider (e.g. an Oracle Cloud VM running dockerd).

All file-taking methods accept a path **relative to the sandbox root**; the
caller (tools layer) is responsible for jailing user-supplied paths first via
``app.security.paths``. Methods raise :class:`SandboxError` on failure and every
operation is time-bounded so a hung sandbox can't wedge a session.
"""

from __future__ import annotations

import abc
import posixpath
from dataclasses import dataclass
from typing import Literal


class SandboxError(Exception):
    pass


class SandboxTimeout(SandboxError):
    pass


def confine_to_root(root: str, rel_path: str, *, pathmod=posixpath) -> str:
    """Resolve ``rel_path`` against ``root`` and reject anything that escapes it.

    Shared by every provider's ``_abs`` so the path jail is defined once. The
    tools layer already jails user paths (``app.security.paths``); this is
    belt-and-suspenders, independent of the sandbox's own isolation. ``pathmod``
    is ``posixpath`` for the container providers (E2B/Docker) and ``os.path`` for
    the host-backed local provider.
    """
    candidate = pathmod.normpath(pathmod.join(root, rel_path))
    root = root.rstrip(pathmod.sep)
    if candidate != root and not candidate.startswith(root + pathmod.sep):
        raise SandboxError(f"Path escapes sandbox root: {rel_path!r}")
    return candidate


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


@dataclass
class DirEntry:
    name: str
    type: Literal["file", "dir"]


class Sandbox(abc.ABC):
    """A live sandbox instance."""

    id: str

    @abc.abstractmethod
    async def run(
        self,
        command: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        """Run a shell command. ``env`` is merged into the process environment,
        which is how secrets (e.g. git auth headers) are passed WITHOUT ever
        appearing on the command line or being persisted to disk."""

    @abc.abstractmethod
    async def write_file(self, rel_path: str, content: str) -> None:
        ...

    @abc.abstractmethod
    async def read_file(self, rel_path: str) -> str:
        ...

    @abc.abstractmethod
    async def exists(self, rel_path: str) -> bool:
        ...

    @abc.abstractmethod
    async def list_dir(self, rel_path: str = ".") -> list[DirEntry]:
        ...

    @abc.abstractmethod
    async def close(self) -> None:
        """Destroy/suspend the sandbox. Idempotent."""


class SandboxProvider(abc.ABC):
    """Factory for sandboxes. Also knows how to reconnect to an existing one."""

    @abc.abstractmethod
    async def create(self, *, workdir: str, metadata: dict | None = None) -> Sandbox:
        ...

    async def connect(self, sandbox_id: str, *, workdir: str) -> Sandbox | None:
        """Reconnect to a still-alive sandbox by id, or None if gone.

        Default implementation returns None (providers without reconnect always
        recreate). E2B overrides this.
        """
        return None


def get_sandbox_provider() -> SandboxProvider:
    """Select the provider from settings. Imports are lazy so the heavy E2B SDK
    is only required when actually using it."""
    from app.config import get_settings

    settings = get_settings()
    provider = settings.sandbox_provider.lower()
    if provider == "e2b":
        from app.sandbox.e2b import E2BSandboxProvider

        return E2BSandboxProvider()
    if provider == "docker":
        # One isolated container per session. A valid production provider
        # (self-hosted, e.g. Oracle Cloud) — unlike "local", it is NOT blocked
        # in production. The docker SDK is imported lazily inside the module.
        from app.sandbox.docker import DockerSandboxProvider

        return DockerSandboxProvider()
    if provider == "local":
        # The local provider runs shell/file ops on the host with no isolation.
        # Never allow it in production, even if misconfigured (HIGH-3).
        if settings.is_production:
            raise SandboxError(
                "SANDBOX_PROVIDER=local is not allowed in production; set it to 'e2b'"
            )
        from app.sandbox.local import LocalSandboxProvider

        return LocalSandboxProvider()
    raise SandboxError(f"Unknown sandbox provider: {provider}")
