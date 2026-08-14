"""Sandbox destroy + resume with pending-diff reapplication."""

from __future__ import annotations

import pytest

from app.services.model_router import AssistantTurn, ToolCallRequest
from tests.test_agent_flow import _collect_events, _install_router, _setup_session


async def test_resume_reapplies_pending_diff(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client

    new_content = "def add(a, b):\n    return a + b + 42\n"
    _install_router(
        monkeypatch,
        [
            AssistantTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1", name="write_file",
                        arguments={"path": "app.py", "content": new_content},
                    )
                ]
            ),
            AssistantTurn(content="proposed a change to app.py"),
        ],
    )
    session_id = await _setup_session(client, headers, use_local_remote)

    # agent proposes an uncommitted change
    await client.post(
        f"/sessions/{session_id}/messages", headers=headers,
        json={"content": "add 42"},
    )
    await _collect_events(client, headers, session_id)

    # a pending diff exists and is NOT committed
    diffs = (await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)).json()
    assert len(diffs) == 1

    # simulate idle timeout: destroy the sandbox
    from app.db.base import SessionLocal
    from app.services.sandbox_manager import manager

    async with SessionLocal() as db:
        await manager.destroy(db, session_id)
    assert not manager.is_live(session_id)

    # sandbox status should reflect the destroy
    status = (await client.get(f"/sessions/{session_id}/sandbox", headers=headers)).json()
    assert status["live"] is False

    # resume: fresh sandbox, re-clone, re-apply the pending diff
    r = await client.post(f"/sessions/{session_id}/resume", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["live"] is True

    # verify the reapplied uncommitted change is present in the new sandbox
    sandbox = manager._live[session_id]
    content = await sandbox.read_file("app.py")
    assert content == new_content

    # and git sees it as an uncommitted modification (reapplied on a clean clone)
    diff = await sandbox.run("git --no-pager diff -- app.py")
    assert "+    return a + b + 42" in diff.stdout

    # the diff is still pending (resume does not auto-commit)
    diffs = (await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)).json()
    assert len(diffs) == 1


async def test_resume_after_approve_starts_clean(auth_client, use_local_remote, monkeypatch):
    """After approving (committing) the change, resume should have no pending diffs."""
    client, headers, _ = auth_client
    _install_router(
        monkeypatch,
        [
            AssistantTurn(
                tool_calls=[
                    ToolCallRequest(
                        id="c1", name="write_file",
                        arguments={"path": "app.py", "content": "print('done')\n"},
                    )
                ]
            ),
            AssistantTurn(content="ok"),
        ],
    )
    session_id = await _setup_session(client, headers, use_local_remote)
    await client.post(f"/sessions/{session_id}/messages", headers=headers, json={"content": "go"})
    await _collect_events(client, headers, session_id)

    r = await client.post(
        f"/sessions/{session_id}/approve", headers=headers,
        json={"message": "commit it", "push": True},
    )
    assert r.json()["committed"] is True

    from app.db.base import SessionLocal
    from app.services.sandbox_manager import manager

    async with SessionLocal() as db:
        await manager.destroy(db, session_id)
    await client.post(f"/sessions/{session_id}/resume", headers=headers)

    # committed work is on the branch; nothing pending to reapply
    pending = (await client.get(f"/sessions/{session_id}/diffs?applied=false", headers=headers)).json()
    assert pending == []
    # the fresh clone contains the committed file
    sandbox = manager._live[session_id]
    assert await sandbox.exists("app.py")
