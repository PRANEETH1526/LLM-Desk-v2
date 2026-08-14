"""End-to-end integration test walking the entire Definition of Done in one flow.

Register -> add BYOK keys -> start a session on a repo (sandbox + clone) ->
upload an image attachment -> send a message -> agent reads a file, edits it, and
runs a shell command (all visible as tool events over SSE) -> a diff is produced
-> the user approves it to commit + push -> the sandbox is destroyed on idle and
the session resumed. The model provider and E2B are mocked/local; git and storage
are real (local).
"""

from __future__ import annotations

import base64

from app.services.model_router import AssistantTurn, ToolCallRequest
from tests.test_agent_flow import FakeRouter, _collect_events

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


async def test_definition_of_done_end_to_end(client, use_local_remote, monkeypatch):
    # 1. register + log in
    r = await client.post("/auth/register", json={"email": "dev@e2e.com", "password": "password123"})
    assert r.status_code == 201
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # 2. add an LLM provider key and a GitHub PAT (both stored encrypted)
    await client.post("/credentials", headers=headers,
                      json={"kind": "llm_provider", "provider_name": "anthropic", "secret": "sk-ant-xxx"})
    await client.post("/credentials", headers=headers,
                      json={"kind": "git_host", "provider_name": "github", "secret": "ghp_xxx"})

    # scripted agent: read -> write -> run tests -> summarize
    script = [
        AssistantTurn(tool_calls=[ToolCallRequest(
            id="r1", name="read_file", arguments={"path": "app.py"})]),
        AssistantTurn(tool_calls=[ToolCallRequest(
            id="w1", name="write_file",
            arguments={"path": "app.py", "content": "def add(a, b):\n    return a + b\n\n\ndef mul(a, b):\n    return a * b\n"})]),
        AssistantTurn(tool_calls=[ToolCallRequest(
            id="s1", name="run_shell",
            arguments={"command": "python -c \"import app; print(app.mul(6,7))\""})]),
        AssistantTurn(content="Added a mul() function and verified it prints 42."),
    ]
    from app.agent.loop import AgentRunner
    monkeypatch.setattr("app.api.routes.messages.build_runner",
                        lambda: AgentRunner(router=FakeRouter(script)))

    # 3. start a session against the repo (sandbox created, repo cloned)
    r = await client.post("/sessions", headers=headers, json={
        "repo_full_name": "me/repo", "branch": "main",
        "model_provider": "anthropic", "model_name": "claude-3-5-sonnet",
    })
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]
    assert r.json()["last_commit_sha"]

    # 4. upload an image attachment
    a = (await client.post("/attachments", headers=headers, json={
        "filename": "diagram.png", "mime_type": "image/png", "kind": "image"})).json()
    await client.put(a["upload_url"], headers=headers, content=_PNG)

    # 5. send a message referencing the attachment; watch streamed tool events
    r = await client.post(f"/sessions/{session_id}/messages", headers=headers, json={
        "content": "Add a mul function and test it", "attachment_ids": [a["id"]]})
    assert r.status_code == 202

    events = await _collect_events(client, headers, session_id)
    tool_names = [e["data"].get("name") for e in events if e["event"] == "tool.end"]
    assert tool_names == ["read_file", "write_file", "run_shell"]
    assert all(e["data"]["ok"] for e in events if e["event"] == "tool.end")

    # 6. a diff is produced
    diffs = (await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)).json()
    assert any(d["file_path"] == "app.py" for d in diffs)

    # 7. approve -> commit + push to GitHub (the local remote)
    r = await client.post(f"/sessions/{session_id}/approve", headers=headers,
                          json={"message": "add mul()", "push": True})
    assert r.status_code == 200
    approve = r.json()
    assert approve["committed"] and approve["pushed"]
    commit_sha = approve["commit_sha"]

    # 8. resume after idle destroy
    from app.db.base import SessionLocal
    from app.services.sandbox_manager import manager
    async with SessionLocal() as db:
        await manager.destroy(db, session_id)
    r = await client.post(f"/sessions/{session_id}/resume", headers=headers)
    assert r.json()["live"] is True

    # the committed change survived (fresh clone contains mul())
    sandbox = manager._live[session_id]
    content = await sandbox.read_file("app.py")
    assert "def mul" in content

    # transcript persisted
    msgs = (await client.get(f"/sessions/{session_id}/messages", headers=headers)).json()
    assert msgs[0]["role"] == "user"
    assert msgs[-1]["role"] == "assistant"
    assert "mul()" in msgs[-1]["content"]

    # the pushed commit is on the remote
    log = await sandbox.run("git --no-pager log --oneline -1")
    assert commit_sha[:7] in log.stdout
