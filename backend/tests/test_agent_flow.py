"""End-to-end agent flow with a fake model router and a real local git clone.

Covers: post message -> agent loop calls a tool -> tool events stream over SSE ->
a proposed diff is recorded -> user approves -> commit + push. Also covers SSE
reconnect via Last-Event-ID.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.services.model_router import AssistantTurn, ToolCallRequest


class FakeRouter:
    """Scripted router: returns pre-baked turns, streaming any text via on_token."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    async def stream(self, *, provider, model, api_key, messages, tools=None, on_token=None):
        turn = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if on_token and turn.content:
            await on_token(turn.content)
        return turn


def _install_router(monkeypatch, script):
    from app.agent.loop import AgentRunner

    def build():
        return AgentRunner(router=FakeRouter(script))

    monkeypatch.setattr("app.api.routes.messages.build_runner", build)


async def _setup_session(client, headers, use_local_remote):
    await client.post(
        "/credentials", headers=headers,
        json={"kind": "llm_provider", "provider_name": "openai", "secret": "sk-x"},
    )
    await client.post(
        "/credentials", headers=headers,
        json={"kind": "git_host", "provider_name": "github", "secret": "ghp_x"},
    )
    r = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _collect_events(client, headers, session_id, last_event_id=None, timeout=20.0):
    events = []
    hdrs = dict(headers)
    if last_event_id is not None:
        hdrs["Last-Event-ID"] = str(last_event_id)

    async def read():
        async with client.stream(
            "GET", f"/sessions/{session_id}/events", headers=hdrs
        ) as resp:
            assert resp.status_code == 200
            cur = {}
            async for line in resp.aiter_lines():
                if line.startswith("id:"):
                    cur["id"] = int(line[3:].strip())
                elif line.startswith("event:"):
                    cur["event"] = line[6:].strip()
                elif line.startswith("data:"):
                    cur["data"] = json.loads(line[5:].strip())
                elif line == "":
                    if cur.get("event"):
                        events.append(cur)
                        if cur["event"] == "done":
                            return
                    cur = {}

    await asyncio.wait_for(read(), timeout=timeout)
    return events


async def test_full_agent_flow_with_approval(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client
    script = [
        AssistantTurn(
            tool_calls=[
                ToolCallRequest(
                    id="c1",
                    name="write_file",
                    arguments={"path": "app.py", "content": "def add(a, b):\n    return a + b + 1\n"},
                )
            ]
        ),
        AssistantTurn(content="I updated app.py to change add()."),
    ]
    _install_router(monkeypatch, script)
    session_id = await _setup_session(client, headers, use_local_remote)

    # send a message
    r = await client.post(
        f"/sessions/{session_id}/messages", headers=headers,
        json={"content": "increment the result of add"},
    )
    assert r.status_code == 202, r.text

    events = await _collect_events(client, headers, session_id)
    types = [e["event"] for e in events]
    assert "message.start" in types
    assert "tool.start" in types
    assert "tool.end" in types
    assert "message.complete" in types
    assert "done" in types

    tool_end = next(e for e in events if e["event"] == "tool.end")
    assert tool_end["data"]["ok"] is True
    assert tool_end["data"]["name"] == "write_file"

    complete = next(e for e in events if e["event"] == "message.complete")
    assert "app.py" in complete["data"]["content"]

    # a pending diff exists
    r = await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)
    diffs = r.json()
    assert len(diffs) == 1
    assert diffs[0]["file_path"] == "app.py"
    assert diffs[0]["applied"] is False

    # approve -> commit + push
    r = await client.post(
        f"/sessions/{session_id}/approve", headers=headers,
        json={"message": "apply add change", "push": True},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["committed"] is True
    assert result["commit_sha"]
    assert result["pushed"] is True
    assert "app.py" in result["files"]

    # diff now marked applied with the commit sha
    r = await client.get(f"/sessions/{session_id}/diffs?applied=true", headers=headers)
    applied = r.json()
    assert len(applied) == 1
    assert applied[0]["commit_sha"] == result["commit_sha"]


async def test_transcript_persisted(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client
    _install_router(monkeypatch, [AssistantTurn(content="hello there")])
    session_id = await _setup_session(client, headers, use_local_remote)
    await client.post(
        f"/sessions/{session_id}/messages", headers=headers, json={"content": "hi"}
    )
    await _collect_events(client, headers, session_id)

    r = await client.get(f"/sessions/{session_id}/messages", headers=headers)
    msgs = r.json()
    roles = [m["role"] for m in msgs]
    assert roles == ["user", "assistant"]
    assert msgs[1]["content"] == "hello there"


async def test_missing_llm_key_surfaces_error_event(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client
    # set up a session, then delete the llm credential before messaging
    _install_router(monkeypatch, [AssistantTurn(content="unused")])
    session_id = await _setup_session(client, headers, use_local_remote)

    creds = (await client.get("/credentials", headers=headers)).json()
    llm_id = next(c["id"] for c in creds if c["kind"] == "llm_provider")
    await client.delete(f"/credentials/{llm_id}", headers=headers)

    await client.post(
        f"/sessions/{session_id}/messages", headers=headers, json={"content": "hi"}
    )
    events = await _collect_events(client, headers, session_id)
    types = [e["event"] for e in events]
    assert "error" in types
    err = next(e for e in events if e["event"] == "error")
    assert "api key" in err["data"]["message"].lower()


async def test_sse_reconnect_replays_from_last_event_id(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client
    _install_router(monkeypatch, [AssistantTurn(content="streamed answer")])
    session_id = await _setup_session(client, headers, use_local_remote)
    await client.post(
        f"/sessions/{session_id}/messages", headers=headers, json={"content": "hi"}
    )
    # first connection: read everything
    all_events = await _collect_events(client, headers, session_id)
    assert len(all_events) >= 3
    mid = all_events[1]["id"]

    # reconnect from the middle: only later events replay
    replay = await _collect_events(client, headers, session_id, last_event_id=mid)
    assert all(e["id"] > mid for e in replay)
    assert replay[-1]["event"] == "done"
