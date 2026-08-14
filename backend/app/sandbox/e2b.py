"""E2B sandbox provider (production).

Wraps the E2B async SDK. The SDK is imported lazily so the dependency is only
needed when ``SANDBOX_PROVIDER=e2b``. Paths are made absolute against the
session workdir before being handed to E2B. Reconnect is supported so the resume
flow can reattach to a still-alive sandbox by id.

This class is exercised in production; CI uses the local provider. The E2B call
surface used here (``AsyncSandbox.create/connect``, ``.commands.run``,
``.files.{read,write,list,exists}``, ``.kill``) matches the E2B Python SDK.
"""

from __future__ import annotations

import posixpath

from app.config import get_settings
from app.sandbox.base import (
    CommandResult,
    DirEntry,
    Sandbox,
    SandboxError,
    SandboxProvider,
    SandboxTimeout,
)


def _import_e2b():
    try:
        from e2b_code_interpreter import AsyncSandbox  # type: ignore
        return AsyncSandbox
    except ImportError:
        try:
            from e2b import AsyncSandbox  # type: ignore
            return AsyncSandbox
        except ImportError as exc:  # pragma: no cover
            raise SandboxError(
                "e2b SDK not installed. Install e2b-code-interpreter to use "
                "SANDBOX_PROVIDER=e2b."
            ) from exc


class E2BSandbox(Sandbox):
    def __init__(self, inner, workdir: str):
        self._inner = inner
        self._workdir = workdir
        self.id = getattr(inner, "sandbox_id", None) or getattr(inner, "id", "e2b")

    def _abs(self, rel_path: str) -> str:
        return posixpath.normpath(posixpath.join(self._workdir, rel_path))

    async def run(
        self,
        command: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        settings = get_settings()
        timeout = timeout or settings.sandbox_op_timeout_seconds
        try:
            # Run inside the workdir; request non-raising behavior so we can map
            # the exit code ourselves. Secrets are passed via envs, never argv.
            handle = await self._inner.commands.run(
                command,
                cwd=self._workdir,
                envs=env or None,
                timeout=int(timeout),
                request_timeout=timeout,
            )
        except Exception as exc:  # E2B raises on timeout / non-zero depending on ver
            msg = str(exc).lower()
            if "timeout" in msg or "timed out" in msg:
                raise SandboxTimeout(str(exc)) from exc
            # Some SDK versions raise CommandExitException carrying the result.
            exit_code = getattr(exc, "exit_code", None)
            if exit_code is not None:
                return CommandResult(
                    exit_code=exit_code,
                    stdout=getattr(exc, "stdout", "") or "",
                    stderr=getattr(exc, "stderr", str(exc)) or "",
                )
            raise SandboxError(str(exc)) from exc
        return CommandResult(
            exit_code=getattr(handle, "exit_code", 0) or 0,
            stdout=getattr(handle, "stdout", "") or "",
            stderr=getattr(handle, "stderr", "") or "",
        )

    async def write_file(self, rel_path: str, content: str) -> None:
        await self._inner.files.write(self._abs(rel_path), content)

    async def read_file(self, rel_path: str) -> str:
        try:
            return await self._inner.files.read(self._abs(rel_path))
        except Exception as exc:
            raise SandboxError(f"File not found: {rel_path}") from exc

    async def exists(self, rel_path: str) -> bool:
        try:
            return await self._inner.files.exists(self._abs(rel_path))
        except Exception:  # pragma: no cover
            return False

    async def list_dir(self, rel_path: str = ".") -> list[DirEntry]:
        items = await self._inner.files.list(self._abs(rel_path))
        entries = []
        for item in items:
            name = getattr(item, "name", None) or item.get("name")
            # E2B marks type as "dir"/"file" via .type or is_dir
            raw_type = getattr(item, "type", None)
            if raw_type is None and isinstance(item, dict):
                raw_type = item.get("type")
            etype = "dir" if str(raw_type).lower() in ("dir", "directory") else "file"
            entries.append(DirEntry(name=name, type=etype))
        return entries

    async def close(self) -> None:
        try:
            await self._inner.kill()
        except Exception:  # pragma: no cover - already gone
            pass


class E2BSandboxProvider(SandboxProvider):
    async def create(self, *, workdir: str, metadata: dict | None = None) -> Sandbox:
        settings = get_settings()
        if not settings.e2b_api_key:
            raise SandboxError("E2B_API_KEY is required for SANDBOX_PROVIDER=e2b")
        AsyncSandbox = _import_e2b()
        kwargs: dict = {
            "api_key": settings.e2b_api_key,
            "timeout": settings.sandbox_idle_timeout_seconds,
        }
        if settings.e2b_template:
            kwargs["template"] = settings.e2b_template
        if metadata:
            kwargs["metadata"] = {k: str(v) for k, v in metadata.items()}
        inner = await AsyncSandbox.create(**kwargs)
        # Ensure workdir exists.
        await inner.commands.run(f"mkdir -p {workdir}")
        return E2BSandbox(inner, workdir)

    async def connect(self, sandbox_id: str, *, workdir: str) -> Sandbox | None:
        """Reconnect to a still-running sandbox by id (resume fast-path).

        ``AsyncSandbox.connect`` is E2B's dual-dispatch ``class_method_variant``:
        called on the class with a ``sandbox_id`` it routes to the classmethod
        ``_cls_connect_sandbox(cls, sandbox_id, timeout=None, ...)`` — verified by
        introspecting the installed SDK. (Do not trust ``inspect.signature`` on
        the descriptor: it resolves the *instance* variant ``(self, timeout, ...)``
        and looks like it lacks ``sandbox_id``.)

        DELIBERATE DESIGN: if reconnect fails for any reason (sandbox expired,
        API/network error, or a future SDK dropping by-id reconnect), we return
        None so ``SessionSandboxManager.acquire`` provisions a fresh sandbox and
        re-applies pending diffs from the database. Sandboxes are ephemeral; the
        database + git are the source of truth, so losing the fast-path only
        costs a re-clone, never correctness.
        """
        settings = get_settings()
        AsyncSandbox = _import_e2b()
        try:
            inner = await AsyncSandbox.connect(sandbox_id, api_key=settings.e2b_api_key)
        except Exception:
            return None
        return E2BSandbox(inner, workdir)
