"""Plain conversational chat (ChatGPT/Gemini-style), persisted as threads.

Distinct from the coding-agent flow under ``/sessions``: this is a repo-free
conversation with the user's BYOK model — no sandbox, no tools, no diffs. Each
thread is persisted so it shows up in the History tab; the client sends one new
user turn plus the thread id and the server loads prior history from the DB.

Two ways to take a turn, sharing all of their logic:

* ``POST /chat`` — returns the finished reply in one response. Simple clients
  and scripts use this.
* ``POST /chat/stream`` — the same turn as Server-Sent Events, so the reply
  appears token by token like the agent tab. The model call runs as a task that
  does not depend on the subscriber, so a dropped phone connection still
  persists the exchange instead of losing it.

Unlike ``/sessions/{id}/events`` there is no event log to replay from: a chat
turn is short and does no external work, so a client that reconnects reads the
finished thread back with ``GET /chat/threads/{id}`` rather than resuming a
stream mid-flight.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import ChatMessage, ChatThread, User
from app.logging import get_logger
from app.schemas.chat import (
    ChatMessageOut,
    ChatRequest,
    ChatResponse,
    ChatThreadDetail,
    ChatThreadOut,
)
from app.services import credentials as cred_service
from app.services import rate_limit
from app.services.model_router import ModelRouterError, default_router

router = APIRouter(tags=["chat"])
log = get_logger("chat")

_DEFAULT_MODEL = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "gemini": "gemini-1.5-flash",
}

_SYSTEM_PROMPT = (
    "You are a helpful, concise assistant chatting with a user on their phone. "
    "Answer directly and format with short paragraphs or bullet points when useful."
)

# Seconds between keepalive comments while the model has produced nothing yet.
# Without these an idle proxy can drop a slow provider's connection.
_KEEPALIVE_SECONDS = 15.0

# Strong references to in-flight chat tasks so they are not garbage collected
# mid-turn (same reason app.api.routes.messages keeps its agent tasks).
_turn_tasks: set[asyncio.Task] = set()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _owned_thread(db, user, thread_id) -> ChatThread:
    thread = await db.get(ChatThread, thread_id)
    if thread is None or thread.user_id != user.id:
        raise HTTPException(status_code=404, detail="Chat thread not found")
    return thread


@dataclass
class _TurnPlan:
    """Everything needed to run one turn, resolved before the model is called.

    Held as plain data (no ORM objects) so the streaming path can hand it to a
    task that owns its own database session.
    """

    thread_id: str
    is_new_thread: bool
    title: str
    provider: str
    model: str
    api_key: str
    user_message: str
    messages: list[dict] = field(default_factory=list)
    api_base: str | None = None

    def router_kwargs(self) -> dict:
        kwargs = {
            "provider": self.provider,
            "model": self.model,
            "api_key": self.api_key,
            "messages": self.messages,
            "tools": None,
        }
        if self.api_base:
            kwargs["api_base"] = self.api_base
        return kwargs


async def _plan_turn(db: AsyncSession, user: User, payload: ChatRequest) -> _TurnPlan:
    """Rate-limit, resolve credentials and thread, and build the model input.

    Everything that can fail with a meaningful HTTP status happens here, before
    either endpoint starts producing a response body — once an SSE stream has
    begun the status code is already 200 and errors can only be reported as an
    event.
    """
    settings = get_settings()
    try:
        await rate_limit.check_and_record(
            db, user.id, "message_send", settings.rate_limit_messages_per_hour
        )
    except rate_limit.RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    found = await cred_service.find_secret(
        db, user_id=user.id, kind="llm_provider", provider_name=payload.provider
    )
    if found is None:
        raise HTTPException(
            status_code=400,
            detail="No LLM API key stored. Connect a model provider first.",
        )
    cred, api_key = found
    provider = cred.provider_name
    model = payload.model or _DEFAULT_MODEL.get(provider, "gpt-4o-mini")

    if payload.thread_id:
        thread = await _owned_thread(db, user, payload.thread_id)
        thread_id, is_new, title = thread.id, False, thread.title
    else:
        # The id is generated here rather than by an INSERT so the streaming
        # response can report it immediately while the row is still unwritten:
        # a turn the model fails to answer persists nothing, exactly as the
        # non-streaming path behaves.
        thread_id = str(uuid.uuid4())
        is_new = True
        title = payload.message.strip().splitlines()[0][:60] or "New chat"

    prior = []
    if not is_new:
        prior = list(
            await db.scalars(
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread_id)
                .order_by(ChatMessage.created_at, ChatMessage.id)
            )
        )
    messages = [{"role": "system", "content": _SYSTEM_PROMPT}]
    messages += [{"role": m.role, "content": m.content} for m in prior]
    messages.append({"role": "user", "content": payload.message})

    return _TurnPlan(
        thread_id=thread_id,
        is_new_thread=is_new,
        title=title,
        provider=provider,
        model=model,
        api_key=api_key,
        user_message=payload.message,
        messages=messages,
        # A custom endpoint is stored in the credential's label (see
        # /providers/connect); official providers are routed by LiteLLM itself.
        api_base=cred.label if (cred.label and cred.label.startswith("http")) else None,
    )


async def _persist_turn(
    db: AsyncSession, user_id: str, plan: _TurnPlan, reply: str
) -> None:
    """Write the exchange, creating the thread on its first successful turn."""
    if plan.is_new_thread:
        thread = ChatThread(
            id=plan.thread_id,
            user_id=user_id,
            title=plan.title,
            model_provider=plan.provider,
            model_name=plan.model,
        )
        db.add(thread)
    else:
        thread = await db.get(ChatThread, plan.thread_id)
        if thread is None:  # deleted mid-turn
            return
        thread.model_provider = plan.provider
        thread.model_name = plan.model

    db.add(
        ChatMessage(thread_id=plan.thread_id, role="user", content=plan.user_message)
    )
    db.add(ChatMessage(thread_id=plan.thread_id, role="assistant", content=reply))
    # Bump explicitly: `onupdate` only fires when another column on the row
    # changes, and a follow-up on the same model changes nothing else, so the
    # thread would never move to the top of History.
    thread.updated_at = _utcnow()
    await db.commit()


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    plan = await _plan_turn(db, user, payload)
    try:
        turn = await default_router().stream(**plan.router_kwargs())
    except ModelRouterError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    await _persist_turn(db, user.id, plan, turn.content)
    return ChatResponse(
        content=turn.content,
        thread_id=plan.thread_id,
        provider=plan.provider,
        model=plan.model,
    )


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _run_streaming_turn(
    plan: _TurnPlan, user_id: str, queue: asyncio.Queue
) -> None:
    """Call the model, relaying tokens to ``queue``, then persist the exchange.

    Deliberately independent of the subscriber: if the client disconnects
    mid-reply this keeps running and still saves the turn, so the user finds it
    in History instead of losing it. Mirrors how the agent loop outlives its SSE
    subscriber.
    """

    async def on_token(text: str) -> None:
        queue.put_nowait(("token", {"text": text}))

    try:
        turn = await default_router().stream(**plan.router_kwargs(), on_token=on_token)
    except ModelRouterError as exc:
        # Nothing is persisted, matching POST /chat's 502 behaviour.
        queue.put_nowait(("error", {"message": str(exc)}))
        return
    except Exception as exc:  # noqa: BLE001 - never leave the client hanging
        log.exception("chat.stream_failed", thread_id=plan.thread_id)
        queue.put_nowait(("error", {"message": f"{type(exc).__name__}: {exc}"}))
        return

    try:
        # Its own session: the request's session is tied to the request, and
        # this task can outlive the response.
        async with SessionLocal() as db:
            await _persist_turn(db, user_id, plan, turn.content)
    except Exception as exc:  # noqa: BLE001
        log.exception("chat.persist_failed", thread_id=plan.thread_id)
        queue.put_nowait(
            ("error", {"message": f"Reply received but not saved: {exc}"})
        )
        return

    # `done` is pushed by the caller's finally, so it is sent on every path.
    queue.put_nowait(("message.complete", {"content": turn.content}))


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The same turn as `POST /chat`, streamed as Server-Sent Events.

    Event sequence: ``meta`` (thread id, provider, model) → ``token``* →
    ``message.complete`` → ``done``, or ``error`` → ``done`` if the model call
    fails. The names match the agent stream so clients can share a parser.
    """
    plan = await _plan_turn(db, user, payload)
    queue: asyncio.Queue = asyncio.Queue()

    async def runner() -> None:
        try:
            await _run_streaming_turn(plan, user.id, queue)
        finally:
            # Always terminate the stream, however the turn ended, so the client
            # is never left waiting on keepalives.
            queue.put_nowait(("done", {"thread_id": plan.thread_id}))

    task = asyncio.create_task(runner())
    _turn_tasks.add(task)
    task.add_done_callback(_turn_tasks.discard)

    async def event_stream():
        # Sent first so the client can attach the reply to a thread (and show it
        # in History) even if the connection drops before the text arrives.
        yield _sse(
            "meta",
            {
                "thread_id": plan.thread_id,
                "provider": plan.provider,
                "model": plan.model,
                "title": plan.title,
            },
        )
        while True:
            try:
                event, data = await asyncio.wait_for(
                    queue.get(), timeout=_KEEPALIVE_SECONDS
                )
            except asyncio.TimeoutError:
                if await request.is_disconnected():
                    return  # the turn itself keeps running and still persists
                yield ": keepalive\n\n"
                continue
            yield _sse(event, data)
            if event == "done":
                return

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/threads", response_model=list[ChatThreadOut])
async def list_threads(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(ChatThread)
        .where(ChatThread.user_id == user.id)
        .order_by(ChatThread.updated_at.desc())
    )
    return [ChatThreadOut.model_validate(t) for t in rows]


@router.get("/chat/threads/{thread_id}", response_model=ChatThreadDetail)
async def get_thread(
    thread_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    thread = await _owned_thread(db, user, thread_id)
    msgs = list(
        await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread_id)
            .order_by(ChatMessage.created_at, ChatMessage.id)
        )
    )
    # Build explicitly (not from_attributes) so the ORM's lazy `messages`
    # relationship is never touched in the async context.
    return ChatThreadDetail(
        id=thread.id,
        title=thread.title,
        model_provider=thread.model_provider,
        model_name=thread.model_name,
        created_at=thread.created_at,
        updated_at=thread.updated_at,
        messages=[ChatMessageOut.model_validate(m) for m in msgs],
    )
