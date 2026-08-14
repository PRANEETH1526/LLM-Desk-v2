"""Attachment upload/download and multimodal message wiring."""

from __future__ import annotations

import base64

import pytest

from app.services.model_router import AssistantTurn

# 1x1 transparent PNG
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


async def test_local_storage_round_trip():
    from app.services.storage import LocalStorage

    s = LocalStorage()
    await s.put_bytes("users/u/att/x.bin", b"hello", "application/octet-stream")
    assert await s.exists("users/u/att/x.bin")
    assert await s.get_bytes("users/u/att/x.bin") == b"hello"


async def test_attachment_upload_download_flow(auth_client):
    client, headers, _ = auth_client
    r = await client.post(
        "/attachments", headers=headers,
        json={"filename": "pic.png", "mime_type": "image/png", "kind": "image"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["direct"] is False  # local dev flow
    upload_url = body["upload_url"]
    att_id = body["id"]

    # upload the bytes to the backend blob endpoint
    r = await client.put(upload_url, headers=headers, content=_PNG)
    assert r.status_code == 204

    # metadata now marked uploaded
    r = await client.get(f"/attachments/{att_id}", headers=headers)
    assert r.json()["uploaded"] is True
    assert r.json()["size_bytes"] == len(_PNG)

    # download returns the same bytes
    r = await client.get(upload_url, headers=headers)
    assert r.status_code == 200
    assert r.content == _PNG


async def test_cannot_upload_to_other_users_key(auth_client, client):
    client_a, headers_a, _ = auth_client
    r = await client_a.post(
        "/attachments", headers=headers_a,
        json={"filename": "a.png", "mime_type": "image/png", "kind": "image"},
    )
    key = r.json()["storage_key"]

    r2 = await client.post("/auth/register", json={"email": "z@b.com", "password": "password123"})
    hb = {"Authorization": f"Bearer {r2.json()['access_token']}"}
    r = await client.put(f"/attachments/blob/{key}", headers=hb, content=b"x")
    assert r.status_code == 403


async def test_image_attachment_becomes_multimodal(auth_client, use_local_remote, monkeypatch):
    """Posting a message with an image attachment feeds the model multimodal content."""
    client, headers, _ = auth_client

    # capture the messages the router receives
    captured = {}

    class CapturingRouter:
        async def stream(self, *, provider, model, api_key, messages, tools=None, on_token=None):
            captured["messages"] = messages
            return AssistantTurn(content="looked at the image")

    from app.agent.loop import AgentRunner

    monkeypatch.setattr(
        "app.api.routes.messages.build_runner", lambda: AgentRunner(router=CapturingRouter())
    )

    # creds + session
    await client.post("/credentials", headers=headers,
                      json={"kind": "llm_provider", "provider_name": "openai", "secret": "sk-x"})
    await client.post("/credentials", headers=headers,
                      json={"kind": "git_host", "provider_name": "github", "secret": "ghp_x"})
    sid = (await client.post("/sessions", headers=headers, json={
        "repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"
    })).json()["id"]

    # upload an image
    a = (await client.post("/attachments", headers=headers, json={
        "filename": "pic.png", "mime_type": "image/png", "kind": "image"
    })).json()
    await client.put(a["upload_url"], headers=headers, content=_PNG)

    # message referencing it
    await client.post(f"/sessions/{sid}/messages", headers=headers,
                      json={"content": "what is in this image?", "attachment_ids": [a["id"]]})

    # let the agent run
    from tests.test_agent_flow import _collect_events

    await _collect_events(client, headers, sid)

    user_msgs = [m for m in captured["messages"] if m["role"] == "user"]
    assert user_msgs, "no user message reached the model"
    content = user_msgs[-1]["content"]
    assert isinstance(content, list)  # multimodal parts
    assert any(p.get("type") == "image_url" for p in content)
    img = next(p for p in content if p.get("type") == "image_url")
    assert img["image_url"]["url"].startswith("data:image/png;base64,")
