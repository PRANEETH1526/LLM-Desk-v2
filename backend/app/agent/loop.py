"""The agent loop.

Given a user message on a session, this runs the model<->tool cycle:

    call model (streaming) -> emit tokens -> if tool calls, execute against the
    sandbox, persist tool_calls + proposed diffs, feed results back -> repeat
    until the model produces a final answer -> persist + emit completion.

It runs as a background asyncio task (see ``messages`` route), publishing every
step to the :mod:`app.services.events` bus. Because it owns its own DB session
and never depends on an SSE subscriber, a client disconnect can't stop it.

Only the autonomous tools are exposed to the model; git_commit / git_push happen
via the explicit approval endpoint, so the agent never auto-commits.
"""

from __future__ import annotations

import json

from sqlalchemy import select

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import Diff, Message, Session as SessionModel, ToolCall, User
from app.logging import get_logger
from app.services import credentials as cred_service
from app.services.events import bus
from app.services.model_router import (
    AssistantTurn,
    ModelRouterError,
    ToolCallRequest,
    default_router,
)
from app.services.sandbox_manager import manager
from app.tools.base import ToolContext
from app.tools.builtin import BuiltinToolProvider
from app.tools.registry import ToolRegistry, default_registry

log = get_logger("agent")

SYSTEM_PROMPT = (
    "You are a coding agent working inside an isolated sandbox that contains a "
    "checkout of the user's Git repository. Use the provided tools to read and "
    "modify files and run shell commands (tests, linters, builds). Make focused, "
    "correct changes. When you edit files you are PROPOSING a diff — you cannot "
    "commit; the user reviews and approves changes separately. When the task is "
    "done, reply with a concise summary of what you changed and why."
)


class AgentRunner:
    def __init__(self, router=None, registry: ToolRegistry | None = None):
        self.router = router or default_router()
        self.registry = registry or default_registry()

    async def run(self, session_id: str, user_message_id: str) -> None:
        async with SessionLocal() as db:
            try:
                await self._run_inner(db, session_id, user_message_id)
            except Exception as exc:  # noqa: BLE001 - surface any failure to client
                log.exception("agent.failed", session_id=session_id)
                await bus.publish(session_id, "error", {"message": str(exc)})
            finally:
                await bus.publish(session_id, "done", {})
                await bus.close_stream(session_id)

    async def _run_inner(self, db, session_id: str, user_message_id: str) -> None:
        session = await db.get(SessionModel, session_id)
        if session is None:
            raise RuntimeError("Session not found")
        user = await db.get(User, session.user_id)

        # Resolve BYOK credentials.
        llm = await cred_service.find_secret(
            db, user_id=user.id, kind="llm_provider", provider_name=session.model_provider
        )
        if llm is None:
            raise RuntimeError(
                f"No stored API key for provider '{session.model_provider}'"
            )
        llm_cred, llm_key = llm
        api_base = llm_cred.label if (llm_cred.label and llm_cred.label.startswith("http")) else None
        git = await cred_service.find_secret(
            db, user_id=user.id, kind="git_host", provider_name="github"
        )
        git_token = git[1] if git else None
        if git_token is None:
            raise RuntimeError("No stored GitHub token; add a git_host credential")

        await bus.publish(session_id, "message.start", {"session_id": session_id})

        # Acquire (or resume) the sandbox.
        sandbox = await manager.acquire(db, session, git_token)

        async def record_diff(path, before, after):
            db.add(
                Diff(
                    session_id=session_id,
                    file_path=path,
                    before=before,
                    after=after,
                    applied=False,
                )
            )
            await db.commit()

        settings = get_settings()
        ctx = ToolContext.for_session(
            sandbox=sandbox,
            session=session,
            user=user,
            git_token=git_token,
            settings=settings,
            record_diff=record_diff,
        )

        messages = await self._build_history(db, session_id)
        tools = self.registry.openai_tools(only=BuiltinToolProvider.AUTONOMOUS)

        for iteration in range(settings.agent_max_iterations):
            async def on_token(text: str):
                await bus.publish(session_id, "token", {"text": text})

            stream_kwargs = {
                "provider": session.model_provider,
                "model": session.model_name,
                "api_key": llm_key,
                "messages": messages,
                "tools": tools,
                "on_token": on_token,
            }
            if api_base:
                stream_kwargs["api_base"] = api_base

            try:
                turn: AssistantTurn = await self.router.stream(**stream_kwargs)
            except ModelRouterError as exc:
                raise RuntimeError(str(exc)) from exc

            # Persist + append the assistant turn.
            await self._persist_assistant(db, session_id, turn)
            messages.append(_assistant_msg(turn))

            if not turn.wants_tools:
                await bus.publish(
                    session_id, "message.complete", {"content": turn.content}
                )
                session.status = "active"
                await db.commit()
                return

            # Execute tool calls, feed results back.
            for call in turn.tool_calls:
                await bus.publish(
                    session_id,
                    "tool.start",
                    {"id": call.id, "name": call.name, "arguments": call.arguments},
                )
                result = await self.registry.invoke(call.name, call.arguments, ctx)
                db.add(
                    ToolCall(
                        session_id=session_id,
                        tool_name=call.name,
                        input=call.arguments,
                        output=result.output,
                        status="ok" if result.ok else "error",
                    )
                )
                await db.commit()
                await bus.publish(
                    session_id,
                    "tool.end",
                    {
                        "id": call.id,
                        "name": call.name,
                        "ok": result.ok,
                        "display": result.display,
                    },
                )
                tool_msg = {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result.output)[:100_000],
                }
                messages.append(tool_msg)
                db.add(
                    Message(
                        session_id=session_id,
                        role="tool",
                        content=tool_msg["content"],
                        extra={"tool_call_id": call.id, "tool_name": call.name},
                    )
                )
                await db.commit()

        # Exhausted iterations without a final answer.
        await bus.publish(
            session_id,
            "message.complete",
            {"content": "(stopped: reached max tool iterations)"},
        )

    async def _build_history(self, db, session_id: str) -> list[dict]:
        rows = await db.scalars(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at, Message.id)
        )
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for m in rows:
            if m.role == "user":
                messages.append(_user_msg(m))
            elif m.role == "assistant":
                turn = AssistantTurn(
                    content=m.content or "",
                    tool_calls=_reconstruct_tool_calls(m.extra),
                )
                messages.append(_assistant_msg(turn))
            elif m.role == "tool":
                extra = m.extra or {}
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": extra.get("tool_call_id", "unknown"),
                        "content": m.content,
                    }
                )
        return messages

    async def _persist_assistant(self, db, session_id: str, turn: AssistantTurn) -> None:
        extra = None
        if turn.tool_calls:
            extra = {
                "tool_calls": [
                    {"id": c.id, "name": c.name, "arguments": c.arguments}
                    for c in turn.tool_calls
                ]
            }
        db.add(
            Message(
                session_id=session_id,
                role="assistant",
                content=turn.content or "",
                extra=extra,
            )
        )
        await db.commit()


# --- message-format helpers (OpenAI / LiteLLM chat schema) ---


def _user_msg(m: Message) -> dict:
    content = m.content
    # Multimodal: if the message carries image attachments, build a content list.
    extra = m.extra or {}
    images = extra.get("image_urls") or []
    if images:
        parts: list[dict] = [{"type": "text", "text": content}]
        for url in images:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        return {"role": "user", "content": parts}
    return {"role": "user", "content": content}


def _assistant_msg(turn: AssistantTurn) -> dict:
    msg: dict = {"role": "assistant", "content": turn.content or ""}
    if turn.tool_calls:
        msg["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in turn.tool_calls
        ]
    return msg


def _reconstruct_tool_calls(extra: dict | None):
    if not extra:
        return []
    return [
        ToolCallRequest(id=c["id"], name=c["name"], arguments=c.get("arguments", {}))
        for c in extra.get("tool_calls", [])
    ]
