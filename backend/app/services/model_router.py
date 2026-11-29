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


_STANDARD_OFFICIAL_HOSTS = {
    "openai": "api.openai.com",
    "anthropic": "api.anthropic.com",
    "gemini": "generativelanguage.googleapis.com",
    "groq": "api.groq.com",
    "mistral": "api.mistral.ai",
    "deepseek": "api.deepseek.com",
    "openrouter": "openrouter.ai",
}


def _clean_error_message(exc: Exception) -> str:
    raw = str(exc)
    # If the message contains large HTML chunks
    if "<!DOCTYPE" in raw or "<html" in raw.lower():
        import re
        status_match = re.search(r"(\d{3})\s+([A-Za-z ]+)", raw)
        status_info = f" ({status_match.group(1)} {status_match.group(2)})" if status_match else ""
        return f"Provider endpoint returned an HTTP error{status_info}. Please check your API key, model selection, or endpoint URL."

    import re
    msg_match = re.search(r"['\"]message['\"]\s*:\s*['\"]([^'\"]{3,250})['\"]", raw)
    if msg_match:
        msg = msg_match.group(1).strip()
        if msg:
            return msg

    # Remove raw python byte string wraps like b'{...}'
    if "b'{" in raw or 'b"{"' in raw:
        json_match = re.search(r"b'(\{.*?\})'", raw, re.DOTALL) or re.search(r'b"(\{.*?\})"', raw, re.DOTALL)
        if json_match:
            try:
                import json
                parsed = json.loads(json_match.group(1).replace("\\n", "\n").replace('\\"', '"'))
                if "error" in parsed:
                    err = parsed["error"]
                    if isinstance(err, dict) and "message" in err:
                        return str(err["message"])
                    return str(err)
            except Exception:
                pass
    if raw.startswith("Model call failed: "):
        raw = raw.replace("Model call failed: ", "", 1)
    if len(raw) > 280:
        return raw[:277] + "..."
    return raw


def _qualified_model(provider: str, model: str) -> str:
    p = provider.lower().strip()
    m = model.strip()

    # If the model already starts with the provider namespace, e.g. "openrouter/anthropic/..."
    if m.startswith(f"{p}/"):
        return m

    if p in {"openai_compatible", "custom", "custom_openai"}:
        if m.startswith("openai/"):
            return m
        return f"openai/{m}"

    if p == "openrouter":
        return f"openrouter/{m}"
    if p == "ollama":
        return f"ollama/{m}"
    if p == "groq":
        return f"groq/{m}"
    if p == "mistral":
        return f"mistral/{m}"
    if p == "deepseek":
        return f"deepseek/{m}"
    if p == "gemini":
        return f"gemini/{m}"
    if p == "openai":
        return f"openai/{m}"
    if p == "anthropic":
        return f"anthropic/{m}"

    if "/" in m:
        return m
    return f"{p}/{m}"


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
        api_base: str | None = None,
    ) -> AssistantTurn:
        try:
            import litellm  # lazy: heavy import, only needed for real calls
        except ImportError as exc:  # pragma: no cover
            raise ModelRouterError(
                "litellm is not installed; install it or inject a ModelRouter for tests"
            ) from exc

        settings = get_settings()
        p = provider.lower().strip()
        kwargs: dict[str, Any] = {
            "model": _qualified_model(p, model),
            "messages": messages,
            "api_key": api_key,
            "stream": True,
            "timeout": settings.llm_request_timeout_seconds,
            "num_retries": settings.llm_max_retries,
        }

        # Only pass api_base if it is a truly custom URL or custom/ollama provider
        if api_base and api_base.strip() and api_base.strip() != "default":
            host = _STANDARD_OFFICIAL_HOSTS.get(p)
            if not host or host not in api_base:
                kwargs["api_base"] = api_base.strip()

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
            clean = _clean_error_message(exc)
            raise ModelRouterError(clean) from exc

        return _assemble_turn(content_parts, tool_acc, finish_reason)


class MockModelRouter:
    """Deterministic offline router for the demo harness.

    No provider key or network required. On a fresh user turn it proposes writing
    a file capturing the request; after the tool runs it returns a summary. Enough
    to demonstrate edit -> diff -> approve without a real model.
    """

    async def stream(
        self, *, provider, model, api_key, messages, tools=None, on_token=None, **kwargs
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
