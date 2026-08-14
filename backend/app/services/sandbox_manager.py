"""Session sandbox lifecycle.

One ephemeral sandbox per active session. On first use the repo is cloned with
the user's PAT; the sandbox is cached for reuse. On resume after an idle
destroy, a fresh sandbox is created, the repo re-cloned at the last known commit,
and any pending (unapproved) diffs from the ``diffs`` table are re-applied — the
database + git are the source of truth, never the sandbox filesystem.

Every sandbox operation is time-bounded (see the sandbox layer), so a hung clone
or command cannot wedge a session forever.
"""

from __future__ import annotations

import shlex
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Diff, SandboxRun, Session as SessionModel
from app.logging import get_logger
from app.sandbox.base import Sandbox, SandboxError, get_sandbox_provider
from app.services import github

log = get_logger("sandbox_manager")


class SessionSandboxManager:
    def __init__(self):
        self._live: dict[str, Sandbox] = {}
        self._provider = get_sandbox_provider()

    async def _record_run(self, db, session_id: str, sandbox: Sandbox) -> None:
        settings = get_settings()
        expires = datetime.now(timezone.utc) + timedelta(
            seconds=settings.sandbox_idle_timeout_seconds
        )
        db.add(
            SandboxRun(
                session_id=session_id,
                sandbox_id=sandbox.id,
                status="running",
                expires_at=expires,
            )
        )
        await db.commit()

    async def _clone_and_prepare(
        self, sandbox: Sandbox, session: SessionModel, git_token: str
    ) -> None:
        settings = get_settings()
        url = github.remote_url(session.repo_full_name)
        auth = github.auth_env(git_token)  # token passed via env, not the URL
        # Clone into the run cwd (repo root). The URL is token-free; auth is in env.
        clone = await sandbox.run(
            f"git clone {shlex.quote(url)} .",
            timeout=settings.sandbox_op_timeout_seconds,
            env=auth,
        )
        if clone.exit_code != 0:
            stderr = clone.stderr.replace(git_token, "***")
            raise SandboxError(f"git clone failed: {stderr}")

        # Position on the correct commit/branch.
        if session.last_commit_sha:
            await sandbox.run(
                f"git checkout {shlex.quote(session.last_commit_sha)}",
                timeout=settings.sandbox_op_timeout_seconds,
            )
        await sandbox.run(
            f"git checkout -B {shlex.quote(session.branch)}",
            timeout=settings.sandbox_op_timeout_seconds,
        )
        log.info(
            "sandbox.cloned",
            session_id=session.id,
            repo=session.repo_full_name,
            branch=session.branch,
            sandbox_id=sandbox.id,
        )

    async def _reapply_pending_diffs(self, db, session: SessionModel, sandbox: Sandbox) -> int:
        rows = await db.scalars(
            select(Diff)
            .where(Diff.session_id == session.id, Diff.applied.is_(False))
            .order_by(Diff.created_at)
        )
        pending = list(rows)
        # Keep only the latest pending write per file (later writes supersede).
        latest: dict[str, Diff] = {}
        for d in pending:
            latest[d.file_path] = d
        count = 0
        for path, diff in latest.items():
            if diff.after is not None:
                await sandbox.write_file(path, diff.after)
                count += 1
        if count:
            log.info("sandbox.reapplied_diffs", session_id=session.id, count=count)
        return count

    async def acquire(
        self, db, session: SessionModel, git_token: str, *, force_new: bool = False
    ) -> Sandbox:
        """Return a ready sandbox for the session, creating/resuming as needed."""
        if not force_new and session.id in self._live:
            return self._live[session.id]

        # Try to reconnect to a still-running sandbox (fast path / same process).
        if not force_new:
            last_run = await db.scalar(
                select(SandboxRun)
                .where(SandboxRun.session_id == session.id, SandboxRun.status == "running")
                .order_by(SandboxRun.created_at.desc())
                .limit(1)
            )
            if last_run is not None:
                settings = get_settings()
                reconnected = await self._provider.connect(
                    last_run.sandbox_id, workdir=settings.sandbox_workdir
                )
                if reconnected is not None:
                    self._live[session.id] = reconnected
                    return reconnected

        # Full (re)create: new sandbox, clone, reapply pending work.
        settings = get_settings()
        sandbox = await self._provider.create(
            workdir=settings.sandbox_workdir,
            metadata={"session_id": session.id},
        )
        try:
            await self._clone_and_prepare(sandbox, session, git_token)
            await self._reapply_pending_diffs(db, session, sandbox)
        except Exception:
            await sandbox.close()
            raise
        self._live[session.id] = sandbox
        await self._record_run(db, session.id, sandbox)
        return sandbox

    async def destroy(self, db, session_id: str) -> None:
        """Destroy the live sandbox (idle timeout / explicit close)."""
        sandbox = self._live.pop(session_id, None)
        if sandbox is not None:
            await sandbox.close()
        runs = await db.scalars(
            select(SandboxRun).where(
                SandboxRun.session_id == session_id, SandboxRun.status == "running"
            )
        )
        for run in runs:
            run.status = "destroyed"
        await db.commit()

    def is_live(self, session_id: str) -> bool:
        return session_id in self._live


# Process-wide singleton.
manager = SessionSandboxManager()
