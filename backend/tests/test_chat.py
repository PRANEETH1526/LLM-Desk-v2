"""Tests for plain conversational chat (``POST /chat``) and its persisted threads.

The model is a scripted fake router (no network, no provider key). It records
every call, so tests can assert exactly which history, key, and endpoint reached
the model, and it can be made to fail the way a real provider does.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.services.model_router import AssistantTurn, ModelRouterError


class FakeChatRouter:
    def __init__(self):
        self.replies: list[str] = []
        self.error: Exception | None = None
        self.calls: list[dict] = []

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        reply = self.replies.pop(0) if self.replies else f"reply {len(self.calls)}"
        return AssistantTurn(content=reply)


@pytest.fixture
def router(monkeypatch):
    fake = FakeChatRouter()
    monkeypatch.setattr("app.api.routes.chat.default_router", lambda: fake)
    return fake


async def _store_llm_key(client, headers, provider="openai", secret="sk-test-key-1234"):
    r = await client.post(
        "/credentials",
        headers=headers,
        json={"kind": "llm_provider", "provider_name": provider, "secret": secret},
    )
    assert r.status_code == 201, r.text


async def _chat(client, headers, message, **extra):
    return await client.post("/chat", headers=headers, json={"message": message, **extra})


GPT = {"provider": "openai", "model": "gpt-4o"}


async def test_chat_requires_auth(client):
    r = await client.post("/chat", json={"message": "hi"})
    assert r.status_code == 401


async def test_chat_without_llm_key_is_rejected(auth_client, router):
    client, headers, _ = auth_client
    r = await _chat(client, headers, "hello")
    assert r.status_code == 400
    assert "connect a model provider" in r.json()["detail"].lower()
    assert router.calls == []
    assert (await client.get("/chat/threads", headers=headers)).json() == []


async def test_blank_message_is_rejected(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    r = await _chat(client, headers, "  \n\t ", **GPT)
    assert r.status_code == 422
    assert router.calls == []


async def test_new_chat_creates_thread_and_persists_exchange(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers, secret="sk-test-key-1234")
    router.replies = ["Decorators wrap functions."]
    message = "  Explain decorators\nwith a short example"

    r = await _chat(client, headers, message, **GPT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content"] == "Decorators wrap functions."
    assert (body["provider"], body["model"]) == ("openai", "gpt-4o")
    thread_id = body["thread_id"]

    # What reached the model: the decrypted BYOK key, no tools, system + user turn.
    (call,) = router.calls
    assert (call["provider"], call["model"]) == ("openai", "gpt-4o")
    assert call["api_key"] == "sk-test-key-1234"
    assert call["tools"] is None
    assert "api_base" not in call  # official endpoint: LiteLLM routes it itself
    assert [m["role"] for m in call["messages"]] == ["system", "user"]
    assert call["messages"][-1]["content"] == message

    # The thread shows up in History, titled from the first non-blank line.
    (thread,) = (await client.get("/chat/threads", headers=headers)).json()
    assert thread["id"] == thread_id
    assert thread["title"] == "Explain decorators"
    assert (thread["model_provider"], thread["model_name"]) == ("openai", "gpt-4o")

    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", message),
        ("assistant", "Decorators wrap functions."),
    ]


async def test_long_first_line_title_is_truncated(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    r = await _chat(client, headers, "x" * 200, **GPT)
    assert r.status_code == 200, r.text
    (thread,) = (await client.get("/chat/threads", headers=headers)).json()
    assert thread["title"] == "x" * 60


async def _three_exchanges(client, headers, router):
    router.replies = ["a1", "a2", "a3"]
    r = await _chat(client, headers, "u1", **GPT)
    assert r.status_code == 200, r.text
    thread_id = r.json()["thread_id"]
    for text in ("u2", "u3"):
        r = await _chat(client, headers, text, thread_id=thread_id, **GPT)
        assert r.status_code == 200, r.text
        assert r.json()["thread_id"] == thread_id
    return thread_id


def _turns(messages):
    return [(m["role"], m["content"]) for m in messages]


EXPECTED_CONTEXT = [
    ("user", "u1"), ("assistant", "a1"),
    ("user", "u2"), ("assistant", "a2"),
    ("user", "u3"),
]
EXPECTED_HISTORY = EXPECTED_CONTEXT + [("assistant", "a3")]


async def test_follow_ups_send_full_history_in_order(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    thread_id = await _three_exchanges(client, headers, router)

    # The third call carried the whole conversation, oldest first, after the
    # system prompt.
    assert router.calls[-1]["messages"][0]["role"] == "system"
    assert _turns(router.calls[-1]["messages"][1:]) == EXPECTED_CONTEXT

    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert _turns(detail["messages"]) == EXPECTED_HISTORY
    assert len((await client.get("/chat/threads", headers=headers)).json()) == 1


async def test_follow_up_moves_thread_to_top_of_history(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    older = (await _chat(client, headers, "first topic", **GPT)).json()["thread_id"]
    newer = (await _chat(client, headers, "second topic", **GPT)).json()["thread_id"]
    ids = [t["id"] for t in (await client.get("/chat/threads", headers=headers)).json()]
    assert ids == [newer, older]

    # Same provider/model, so nothing else on the thread row changes; the
    # follow-up alone must still count as activity.
    r = await _chat(client, headers, "back to the first", thread_id=older, **GPT)
    assert r.status_code == 200, r.text
    ids = [t["id"] for t in (await client.get("/chat/threads", headers=headers)).json()]
    assert ids == [older, newer]


async def test_model_error_returns_502_and_writes_nothing(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)

    router.error = ModelRouterError("Invalid API key provided")
    r = await _chat(client, headers, "hello", **GPT)
    assert r.status_code == 502
    assert r.json()["detail"] == "Invalid API key provided"
    # The new thread was flushed but never committed: no empty thread in History.
    assert (await client.get("/chat/threads", headers=headers)).json() == []

    # A failure mid-conversation leaves the existing thread untouched.
    router.error = None
    thread_id = (await _chat(client, headers, "hello", **GPT)).json()["thread_id"]
    router.error = ModelRouterError("upstream timeout")
    r = await _chat(client, headers, "and then?", thread_id=thread_id, **GPT)
    assert r.status_code == 502
    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]


async def test_threads_are_private_to_their_owner(client, router):
    async def register(email):
        r = await client.post("/auth/register", json={"email": email, "password": "password123"})
        assert r.status_code in (200, 201), r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    owner = await register("chat-owner@example.com")
    other = await register("chat-other@example.com")
    await _store_llm_key(client, owner)
    await _store_llm_key(client, other)
    thread_id = (await _chat(client, owner, "my private question", **GPT)).json()["thread_id"]
    calls_before = len(router.calls)

    assert (await client.get("/chat/threads", headers=other)).json() == []
    assert (await client.get(f"/chat/threads/{thread_id}", headers=other)).status_code == 404
    assert (await client.get("/chat/threads/no-such-thread", headers=owner)).status_code == 404

    # Posting into someone else's thread is refused before the model is called,
    # so the owner's history is never sent with (or appended by) another key.
    r = await _chat(client, other, "let me in", thread_id=thread_id, **GPT)
    assert r.status_code == 404
    assert len(router.calls) == calls_before
    detail = (await client.get(f"/chat/threads/{thread_id}", headers=owner)).json()
    assert len(detail["messages"]) == 2


async def test_custom_endpoint_base_url_reaches_the_model(auth_client, router, monkeypatch):
    from app.services.providers.registry import provider_registry

    async def fake_list_models(provider_id, api_key, base_url=None):
        return ["llama-3.1-8b"]

    monkeypatch.setattr(provider_registry, "list_models", fake_list_models)
    client, headers, _ = auth_client
    r = await client.post(
        "/providers/connect",
        headers=headers,
        json={
            "provider_id": "openai_compatible",
            "api_key": "local-key-0001",
            "base_url": "http://gpu-box.lan:8000/v1",
        },
    )
    assert r.status_code == 201, r.text

    r = await _chat(client, headers, "hi", provider="openai_compatible", model="llama-3.1-8b")
    assert r.status_code == 200, r.text
    (call,) = router.calls
    assert call["api_base"] == "http://gpu-box.lan:8000/v1"
    assert call["api_key"] == "local-key-0001"
    assert call["model"] == "llama-3.1-8b"


async def test_provider_and_model_default_to_latest_stored_key(auth_client, router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers, provider="openai", secret="sk-openai-0001")
    await _store_llm_key(client, headers, provider="anthropic", secret="sk-ant-0002")

    r = await _chat(client, headers, "hello")
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "anthropic"
    (call,) = router.calls
    assert call["api_key"] == "sk-ant-0002"
    assert call["model"] == r.json()["model"] == "claude-3-5-sonnet-latest"


async def test_chat_is_rate_limited(auth_client, router, monkeypatch):
    from app.config import get_settings

    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    monkeypatch.setattr(get_settings(), "rate_limit_messages_per_hour", 1)

    assert (await _chat(client, headers, "one", **GPT)).status_code == 200
    r = await _chat(client, headers, "two", **GPT)
    assert r.status_code == 429
    assert len(router.calls) == 1


# --- POST /chat/stream ---------------------------------------------------------


class StreamingFakeRouter(FakeChatRouter):
    """Emits its reply token by token through the router's on_token callback,
    the way LiteLLM does for a real streaming provider."""

    def __init__(self):
        super().__init__()
        self.chunks: list[str] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        self.started.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        on_token = kwargs.get("on_token")
        chunks = self.chunks or ["Hello", " there"]
        for chunk in chunks:
            if on_token is not None:
                await on_token(chunk)
        return AssistantTurn(content="".join(chunks))


@pytest.fixture
def stream_router(monkeypatch):
    fake = StreamingFakeRouter()
    monkeypatch.setattr("app.api.routes.chat.default_router", lambda: fake)
    return fake


async def _read_sse(client, headers, body, timeout=20.0):
    """Collect (event, data) frames from a streamed POST until `done`."""
    events: list[tuple[str, dict]] = []

    async def read():
        async with client.stream(
            "POST", "/chat/stream", headers=headers, json=body
        ) as resp:
            assert resp.status_code == 200, await resp.aread()
            assert resp.headers["content-type"].startswith("text/event-stream")
            cur: dict = {}
            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    cur["event"] = line[6:].strip()
                elif line.startswith("data:"):
                    cur["data"] = json.loads(line[5:].strip())
                elif line == "":
                    if "event" in cur:
                        events.append((cur["event"], cur.get("data", {})))
                        if cur["event"] == "done":
                            return
                    cur = {}

    await asyncio.wait_for(read(), timeout=timeout)
    return events


async def test_stream_emits_tokens_then_completes_and_persists(
    auth_client, stream_router
):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers, secret="sk-test-key-1234")
    stream_router.chunks = ["Dec", "orators ", "wrap functions."]

    events = await _read_sse(
        client, headers, {"message": "Explain decorators", **GPT}
    )
    kinds = [e for e, _ in events]

    # meta first, so the client can bind the reply to a thread immediately.
    assert kinds[0] == "meta"
    meta = events[0][1]
    thread_id = meta["thread_id"]
    assert (meta["provider"], meta["model"]) == ("openai", "gpt-4o")
    assert meta["title"] == "Explain decorators"

    # Tokens arrive individually, in order, and reassemble into the reply.
    tokens = [d["text"] for e, d in events if e == "token"]
    assert tokens == ["Dec", "orators ", "wrap functions."]
    assert kinds[-2:] == ["message.complete", "done"]
    assert events[-2][1]["content"] == "Decorators wrap functions."
    assert events[-1][1]["thread_id"] == thread_id

    # The model saw the same input the non-streaming path would have sent.
    (call,) = stream_router.calls
    assert call["api_key"] == "sk-test-key-1234"
    assert [m["role"] for m in call["messages"]] == ["system", "user"]

    # And the exchange is in History.
    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert _turns(detail["messages"]) == [
        ("user", "Explain decorators"),
        ("assistant", "Decorators wrap functions."),
    ]


async def test_stream_continues_a_thread_with_prior_history(auth_client, stream_router):
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    stream_router.chunks = ["first"]
    first = await _read_sse(client, headers, {"message": "u1", **GPT})
    thread_id = first[0][1]["thread_id"]

    stream_router.chunks = ["second"]
    events = await _read_sse(
        client, headers, {"message": "u2", "thread_id": thread_id, **GPT}
    )
    assert events[0][1]["thread_id"] == thread_id

    # The second call carried the whole conversation, oldest first.
    assert _turns(stream_router.calls[-1]["messages"][1:]) == [
        ("user", "u1"),
        ("assistant", "first"),
        ("user", "u2"),
    ]
    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert _turns(detail["messages"]) == [
        ("user", "u1"),
        ("assistant", "first"),
        ("user", "u2"),
        ("assistant", "second"),
    ]
    assert len((await client.get("/chat/threads", headers=headers)).json()) == 1


async def test_stream_reports_a_model_failure_as_an_event_and_writes_nothing(
    auth_client, stream_router
):
    """Once the stream has started the status is already 200, so a provider
    failure has to arrive as an `error` event rather than a 502."""
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    stream_router.error = ModelRouterError("Invalid API key provided")

    events = await _read_sse(client, headers, {"message": "hello", **GPT})
    kinds = [e for e, _ in events]
    assert kinds == ["meta", "error", "done"]
    assert events[1][1]["message"] == "Invalid API key provided"

    # No empty thread left behind, matching POST /chat's 502 behaviour.
    assert (await client.get("/chat/threads", headers=headers)).json() == []


async def test_stream_rejects_before_streaming_when_preconditions_fail(
    auth_client, stream_router
):
    """Anything checkable up front keeps a real HTTP status: a 200 SSE body
    carrying an error is much harder for a client to handle."""
    client, headers, _ = auth_client

    # No stored provider key.
    r = await client.post("/chat/stream", headers=headers, json={"message": "hi", **GPT})
    assert r.status_code == 400
    assert "connect a model provider" in r.json()["detail"].lower()

    # Blank message.
    await _store_llm_key(client, headers)
    r = await client.post("/chat/stream", headers=headers, json={"message": "   ", **GPT})
    assert r.status_code == 422

    # Someone else's thread.
    r = await client.post(
        "/chat/stream",
        headers=headers,
        json={"message": "hi", "thread_id": "nope", **GPT},
    )
    assert r.status_code == 404

    # Unauthenticated.
    r = await client.post("/chat/stream", json={"message": "hi"})
    assert r.status_code == 401

    assert stream_router.calls == []


async def test_stream_is_rate_limited(auth_client, stream_router, monkeypatch):
    from app.config import get_settings

    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    monkeypatch.setattr(get_settings(), "rate_limit_messages_per_hour", 1)

    await _read_sse(client, headers, {"message": "one", **GPT})
    r = await client.post("/chat/stream", headers=headers, json={"message": "two", **GPT})
    assert r.status_code == 429
    assert len(stream_router.calls) == 1


async def test_turn_still_persists_when_the_client_disconnects_mid_reply(
    auth_client, stream_router
):
    """A phone that loses signal mid-reply must not lose the turn: the model
    call outlives the subscriber and still writes the exchange to History."""
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    stream_router.chunks = ["half", "-written"]
    # Hold the model until after the client has walked away.
    stream_router.release.clear()

    async with client.stream(
        "POST", "/chat/stream", headers=headers, json={"message": "u1", **GPT}
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                thread_id = json.loads(line[5:].strip())["thread_id"]
                break
    # Stream abandoned here, before any token was produced.
    await asyncio.wait_for(stream_router.started.wait(), timeout=5)
    stream_router.release.set()

    for _ in range(100):  # let the detached task finish its write
        await asyncio.sleep(0.05)
        detail = await client.get(f"/chat/threads/{thread_id}", headers=headers)
        if detail.status_code == 200 and len(detail.json()["messages"]) == 2:
            break
    assert detail.status_code == 200, detail.text
    assert _turns(detail.json()["messages"]) == [
        ("user", "u1"),
        ("assistant", "half-written"),
    ]


async def test_streaming_and_non_streaming_share_one_thread(auth_client, router):
    """Both endpoints are the same conversation, so a client may mix them."""
    client, headers, _ = auth_client
    await _store_llm_key(client, headers)
    router.replies = ["from plain"]
    thread_id = (await _chat(client, headers, "u1", **GPT)).json()["thread_id"]

    fake = StreamingFakeRouter()
    fake.chunks = ["from stream"]
    import app.api.routes.chat as chat_module

    original = chat_module.default_router
    chat_module.default_router = lambda: fake
    try:
        events = await _read_sse(
            client, headers, {"message": "u2", "thread_id": thread_id, **GPT}
        )
    finally:
        chat_module.default_router = original

    assert events[0][1]["thread_id"] == thread_id
    assert _turns(fake.calls[-1]["messages"][1:]) == [
        ("user", "u1"),
        ("assistant", "from plain"),
        ("user", "u2"),
    ]
    detail = (await client.get(f"/chat/threads/{thread_id}", headers=headers)).json()
    assert _turns(detail["messages"]) == [
        ("user", "u1"),
        ("assistant", "from plain"),
        ("user", "u2"),
        ("assistant", "from stream"),
    ]
