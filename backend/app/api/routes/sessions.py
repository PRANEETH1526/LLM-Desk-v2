"""Session lifecycle endpoints.

Create/list/get sessions, inspect proposed diffs, approve (commit + push) the
pending changes, and manage the sandbox (status / resume / close). Session and
sandbox creation are rate-limited per user.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.db.models import Diff, SandboxRun, Session as SessionModel, User
from app.logging import get_logger
from app.sandbox.base import SandboxError
from app.schemas.sessions import (
    ApproveRequest,
    ApproveResult,
    DiffOut,
    SandboxStatus,
    SessionCreate,
    SessionOut,
)
from app.services import credentials as cred_service
from app.services import rate_limit
from app.services.sandbox_manager import manager
from app.tools.base import ToolContext
from app.tools.builtin import BuiltinToolProvider

router = APIRouter(tags=["sessions"])
log = get_logger("sessions")


async def _get_owned_session(db, user, session_id) -> SessionModel:
    session = await db.get(SessionModel, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


async def _git_token(db, user) -> str:
    found = await cred_service.find_secret(
        db, user_id=user.id, kind="git_host", provider_name="github"
    )
    if found is None:
        raise HTTPException(
            status_code=400, detail="No GitHub credential stored; add one first"
        )
    return found[1]


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = get_settings()
    try:
        await rate_limit.check_and_record(
            db, user.id, "session_create", settings.rate_limit_sessions_per_hour
        )
    except rate_limit.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    # Require an LLM key for the chosen provider up front.
    llm = await cred_service.find_secret(
        db, user_id=user.id, kind="llm_provider", provider_name=payload.model_provider
    )
    if llm is None:
        raise HTTPException(
            status_code=400,
            detail=f"No API key stored for provider '{payload.model_provider}'",
        )
    git_token = await _git_token(db, user)

    session = SessionModel(
        user_id=user.id,
        repo_full_name=payload.repo_full_name,
        branch=payload.branch,
        model_provider=payload.model_provider,
        model_name=payload.model_name,
        status="active",
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)

    # Eagerly create the sandbox + clone so the session is ready to use.
    try:
        await rate_limit.check_and_record(
            db, user.id, "sandbox_create", settings.rate_limit_sandboxes_per_hour
        )
        sandbox = await manager.acquire(db, session, git_token)
        head = await sandbox.run("git rev-parse HEAD", timeout=settings.sandbox_op_timeout_seconds)
        if head.ok:
            session.last_commit_sha = head.stdout.strip()
            await db.commit()
    except (SandboxError, rate_limit.RateLimitExceeded) as exc:
        session.status = "error"
        await db.commit()
        raise HTTPException(status_code=502, detail=f"Sandbox setup failed: {exc}")

    await db.refresh(session)
    return SessionOut.model_validate(session)


@router.get("", response_model=list[SessionOut])
async def list_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(SessionModel)
        .where(SessionModel.user_id == user.id)
        .order_by(SessionModel.created_at.desc())
    )
    return [SessionOut.model_validate(s) for s in rows]


@router.get("/{session_id}", response_model=SessionOut)
async def get_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await _get_owned_session(db, user, session_id)
    return SessionOut.model_validate(session)


@router.get("/{session_id}/diffs", response_model=list[DiffOut])
async def list_diffs(
    session_id: str,
    applied: bool | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_session(db, user, session_id)
    stmt = select(Diff).where(Diff.session_id == session_id)
    if applied is not None:
        stmt = stmt.where(Diff.applied.is_(applied))
    rows = await db.scalars(stmt.order_by(Diff.created_at))
    return [DiffOut.model_validate(d) for d in rows]


@router.post("/{session_id}/approve", response_model=ApproveResult)
async def approve_diffs(
    session_id: str,
    payload: ApproveRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Approve pending diffs: commit (and optionally push) them. Approval-gated —
    this is the ONLY path that commits; the agent never commits on its own."""
    session = await _get_owned_session(db, user, session_id)
    git_token = await _git_token(db, user)

    pending = list(
        await db.scalars(
            select(Diff)
            .where(Diff.session_id == session_id, Diff.applied.is_(False))
            .order_by(Diff.created_at)
        )
    )
    if not pending:
        return ApproveResult(committed=False, detail="No pending changes to commit")

    # The approved file set, de-duplicated (a file written several times during
    # the run has one diff row per write). Only these paths are committed, so
    # anything else the sandbox accumulated — build artifacts from run_shell,
    # editor backups — stays out of the commit.
    approved_paths: list[str] = []
    for d in pending:
        if d.file_path not in approved_paths:
            approved_paths.append(d.file_path)

    sandbox = await manager.acquire(db, session, git_token)
    provider = BuiltinToolProvider()
    ctx = ToolContext.for_session(
        sandbox=sandbox,
        session=session,
        user=user,
        git_token=git_token,
        settings=get_settings(),
    )

    commit = await provider.invoke(
        "git_commit", {"message": payload.message, "paths": approved_paths}, ctx
    )
    if not commit.ok:
        raise HTTPException(status_code=409, detail=commit.output.get("error", "commit failed"))
    commit_sha = commit.output["commit_sha"]

    pushed = False
    push_detail = None
    if payload.push:
        push = await provider.invoke("git_push", {}, ctx)
        pushed = push.ok
        if not push.ok:
            push_detail = push.output.get("error")

    for d in pending:
        d.applied = True
        d.commit_sha = commit_sha
    session.last_commit_sha = commit_sha
    await db.commit()

    return ApproveResult(
        committed=True,
        commit_sha=commit_sha,
        pushed=pushed,
        files=approved_paths,
        detail=push_detail,
    )


@router.get("/{session_id}/sandbox", response_model=SandboxStatus)
async def sandbox_status(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_session(db, user, session_id)
    last_run = await db.scalar(
        select(SandboxRun)
        .where(SandboxRun.session_id == session_id)
        .order_by(SandboxRun.created_at.desc())
        .limit(1)
    )
    return SandboxStatus(
        live=manager.is_live(session_id),
        sandbox_id=last_run.sandbox_id if last_run else None,
        status=last_run.status if last_run else None,
        expires_at=last_run.expires_at if last_run else None,
    )


@router.post("/{session_id}/resume", response_model=SandboxStatus)
async def resume_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Re-create the sandbox (if destroyed), re-clone at the last commit, and
    re-apply pending diffs."""
    session = await _get_owned_session(db, user, session_id)
    git_token = await _git_token(db, user)
    settings = get_settings()
    try:
        await rate_limit.check_and_record(
            db, user.id, "sandbox_create", settings.rate_limit_sandboxes_per_hour
        )
        sandbox = await manager.acquire(db, session, git_token)
    except (SandboxError, rate_limit.RateLimitExceeded) as exc:
        raise HTTPException(status_code=502, detail=f"Resume failed: {exc}")
    session.status = "active"
    await db.commit()
    return SandboxStatus(live=True, sandbox_id=sandbox.id, status="running")


@router.post("/{session_id}/close", status_code=status.HTTP_204_NO_CONTENT)
async def close_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await _get_owned_session(db, user, session_id)
    await manager.destroy(db, session_id)
    session.status = "closed"
    await db.commit()
