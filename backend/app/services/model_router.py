"""Model router — selects and calls the user's chosen provider/model via LiteLLM.

LiteLLM is used in SDK mode (``litellm.acompletion``), never the standalone
proxy, and is imported lazily so the dependency isn't required for tests (which
inject a fake router) or for parts of the app that don't call models.

The router is provider-agnostic: the provider + model + the user's own API key
are passed per call. Nothing is hardcoded to a single vendor. Every call carries
an explicit timeout and bounded retries so a slow provider can't hang a session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app.config import get_settings
from app.logging import get_logger

log = get_logger("model_router")

TokenCallback = Callable[[str], Awaitable[None]]


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class AssistantTurn:
    content: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    finish_reason: str | None = None

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class ModelRouterError(Exception):
    pass


def _qualified_model(provider: str, model: str) -> str:
    if "/" in model:
        return model
    return f"{provider}/{model}"


class ModelRouter:
    """Default router backed by LiteLLM. Swap in a fake for tests."""

    async def stream(
        self,
        *,
        provider: str,
        model: str,
        api_key: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        on_token: TokenCallback | None = None,
    ) -> AssistantTurn:
        try:
            import litellm  # lazy: heavy import, only needed for real calls
        except ImportError as exc:  # pragma: no cover
            raise ModelRouterError(
                "litellm is not installed; install it or inject a ModelRouter for tests"
            ) from exc

        settings = get_settings()
        kwargs: dict[str, Any] = {
            "model": _qualified_model(provider, model),
            "messages": messages,
            "api_key": api_key,
            "stream": True,
            "timeout": settings.llm_request_timeout_seconds,
            "num_retries": settings.llm_max_retries,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        content_parts: list[str] = []
        # tool call accumulator keyed by streaming index
        tool_acc: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None

        try:
            response = await litellm.acompletion(**kwargs)
            async for chunk in response:
                choice = chunk.choices[0]
                delta = choice.delta
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason
                text = getattr(delta, "content", None)
                if text:
                    content_parts.append(text)
                    if on_token is not None:
                        await on_token(text)
                for tc in getattr(delta, "tool_calls", None) or []:
                    idx = getattr(tc, "index", 0) or 0
                    slot = tool_acc.setdefault(idx, {"id": None, "name": "", "args": ""})
                    if getattr(tc, "id", None):
                        slot["id"] = tc.id
                    fn = getattr(tc, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            slot["name"] = fn.name
                        if getattr(fn, "arguments", None):
                            slot["args"] += fn.arguments
        except Exception as exc:
            raise ModelRouterError(f"Model call failed: {exc}") from exc

        return _assemble_turn(content_parts, tool_acc, finish_reason)


class MockModelRouter:
    """Deterministic offline router for the demo harness.

    No provider key or network required. On a fresh user turn it proposes writing
    a file capturing the request; after the tool runs it returns a summary. Enough
    to demonstrate edit -> diff -> approve without a real model.
    """

    async def stream(
        self, *, provider, model, api_key, messages, tools=None, on_token=None
    ) -> AssistantTurn:
        last = messages[-1] if messages else {"role": "user", "content": ""}
        if last.get("role") == "tool":
            text = (
                "Done. I wrote your request to agent_demo.txt. "
                "Review the diff and approve to commit and push."
            )
            if on_token is not None:
                await on_token(text)
            return AssistantTurn(content=text)

        # Extract the user's text (may be multimodal parts).
        content = last.get("content", "")
        if isinstance(content, list):
            content = " ".join(
                p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
            )
        return AssistantTurn(
            tool_calls=[
                ToolCallRequest(
                    id="mock-1",
                    name="write_file",
                    arguments={
                        "path": "agent_demo.txt",
                        "content": f"Agent handled request:\n{content}\n",
                    },
                )
            ]
        )


def default_router():
    """Select the router from settings: real LiteLLM or the mock demo router."""
    if get_settings().model_router.lower() == "mock":
        return MockModelRouter()
    return ModelRouter()


def _assemble_turn(content_parts, tool_acc, finish_reason) -> AssistantTurn:
    import json

    tool_calls: list[ToolCallRequest] = []
    for idx in sorted(tool_acc):
        slot = tool_acc[idx]
        if not slot["name"]:
            continue
        try:
            args = json.loads(slot["args"]) if slot["args"].strip() else {}
        except json.JSONDecodeError:
            args = {"_raw": slot["args"]}
        tool_calls.append(
            ToolCallRequest(
                id=slot["id"] or f"call_{idx}",
                name=slot["name"],
                arguments=args,
            )
        )
    return AssistantTurn(
        content="".join(content_parts),
        tool_calls=tool_calls,
        finish_reason=finish_reason,
    )
