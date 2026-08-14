"""Message + streaming endpoints.

POST a message to a session -> a user Message is persisted and the agent loop is
launched as a background task. The client then connects to the SSE stream to
watch tokens and tool-call events in real time. The SSE endpoint supports
``Last-Event-ID`` (header or query) so a reconnecting mobile client replays what
it missed and continues live, while the agent task keeps running regardless of
connection state.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.loop import AgentRunner
from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.db.models import Attachment, Message, Session as SessionModel, User
from app.logging import get_logger
from app.schemas.messages import MessageAccepted, MessageCreate, MessageOut
from app.services import rate_limit
from app.services.events import DONE, bus

router = APIRouter(tags=["messages"])
log = get_logger("messages")

# Keep strong references to in-flight agent tasks so they aren't GC'd.
_tasks: set[asyncio.Task] = set()


def build_runner() -> AgentRunner:
    """Factory so tests can monkeypatch in a fake ModelRouter."""
    return AgentRunner()


async def _get_owned_session(db, user, session_id) -> SessionModel:
    session = await db.get(SessionModel, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


async def _link_attachments(db, user_id, message: Message, attachment_ids: list[str]) -> None:
    if not attachment_ids:
        return
    import base64

    from app.services.storage import get_storage

    storage = get_storage()
    image_urls: list[str] = []
    for aid in attachment_ids:
        att = await db.get(Attachment, aid)
        if att is None or att.user_id != user_id:
            raise HTTPException(status_code=400, detail=f"Unknown attachment {aid}")
        att.message_id = message.id
        # Images become multimodal input. We inline as a base64 data URI so it
        # works for any provider without the model needing a reachable URL.
        if att.kind == "image":
            try:
                data = await storage.get_bytes(att.storage_key)
                b64 = base64.b64encode(data).decode("ascii")
                image_urls.append(f"data:{att.mime_type};base64,{b64}")
            except Exception:
                log.warning("attachment.inline_failed", attachment_id=aid)
    if image_urls:
        message.extra = {**(message.extra or {}), "image_urls": image_urls}
    await db.commit()


@router.post(
    "/sessions/{session_id}/messages",
    response_model=MessageAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_message(
    session_id: str,
    payload: MessageCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await _get_owned_session(db, user, session_id)

    # Rate-limit agent runs per user (each message drives model + sandbox load),
    # same durable sliding-window pattern as session/sandbox creation (MED-5).
    settings = get_settings()
    try:
        await rate_limit.check_and_record(
            db, user.id, "message_send", settings.rate_limit_messages_per_hour
        )
    except rate_limit.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    message = Message(session_id=session.id, role="user", content=payload.content)
    db.add(message)
    await db.commit()
    await db.refresh(message)
    await _link_attachments(db, user.id, message, payload.attachment_ids)

    runner = build_runner()
    task = asyncio.create_task(runner.run(session.id, message.id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    return MessageAccepted(
        message_id=message.id,
        events_url=f"/sessions/{session.id}/events",
    )


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
async def list_messages(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_session(db, user, session_id)
    rows = await db.scalars(
        select(Message)
        .where(Message.session_id == session_id, Message.role != "tool")
        .order_by(Message.created_at, Message.id)
    )
    return [MessageOut.model_validate(m) for m in rows]


@router.get("/sessions/{session_id}/events")
async def stream_events(
    session_id: str,
    request: Request,
    last_event_id_q: int | None = None,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_session(db, user, session_id)

    # Resolve the starting sequence from header or query (header wins).
    start = 0
    if last_event_id is not None:
        try:
            start = int(last_event_id)
        except ValueError:
            start = 0
    elif last_event_id_q is not None:
        start = last_event_id_q

    async def event_stream():
        q = bus.subscribe(session_id)
        try:
            # Replay persisted events the client missed (gap-free: we subscribed
            # before replaying).
            max_seq = start
            saw_done = False
            for ev in await bus.replay_since(session_id, start):
                yield ev.sse()
                max_seq = ev.seq
                if ev.type == "done":
                    saw_done = True
            if saw_done:
                return
            # Then stream live.
            while True:
                if await request.is_disconnected():
                    return
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    # heartbeat comment keeps the connection alive
                    yield ": keepalive\n\n"
                    continue
                if item is DONE:
                    return
                if item.seq <= max_seq:
                    continue
                max_seq = item.seq
                yield item.sse()
                if item.type == "done":
                    return
        finally:
            bus.unsubscribe(session_id, q)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
