"""Session endpoint validation, isolation, and rate limiting."""

from __future__ import annotations

import pytest


async def _add_creds(client, headers, provider="openai", with_git=True):
    await client.post(
        "/credentials", headers=headers,
        json={"kind": "llm_provider", "provider_name": provider, "secret": "sk-x"},
    )
    if with_git:
        await client.post(
            "/credentials", headers=headers,
            json={"kind": "git_host", "provider_name": "github", "secret": "ghp_x"},
        )


async def test_create_session_requires_llm_key(auth_client):
    client, headers, _ = auth_client
    r = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r.status_code == 400
    assert "api key" in r.json()["detail"].lower()


async def test_create_session_requires_git(auth_client):
    client, headers, _ = auth_client
    await _add_creds(client, headers, with_git=False)
    r = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r.status_code == 400
    assert "github" in r.json()["detail"].lower()


async def test_create_session_success(auth_client, use_local_remote):
    client, headers, _ = auth_client
    await _add_creds(client, headers)
    r = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "active"
    assert body["last_commit_sha"]  # populated from the cloned repo HEAD


async def test_session_isolation(client, use_local_remote):
    # user 1 creates a session
    r = await client.post("/auth/register", json={"email": "s1@b.com", "password": "password123"})
    h1 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    await _add_creds(client, h1)
    r = await client.post(
        "/sessions", headers=h1,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    sid = r.json()["id"]

    # user 2 cannot see it
    r = await client.post("/auth/register", json={"email": "s2@b.com", "password": "password123"})
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get(f"/sessions/{sid}", headers=h2)
    assert r.status_code == 404


async def test_session_rate_limit(auth_client, use_local_remote, monkeypatch):
    client, headers, _ = auth_client
    await _add_creds(client, headers)
    monkeypatch.setattr("app.config.get_settings.cache_clear", lambda: None, raising=False)
    from app.config import get_settings

    get_settings().rate_limit_sessions_per_hour = 1

    r1 = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r1.status_code == 201
    r2 = await client.post(
        "/sessions", headers=headers,
        json={"repo_full_name": "me/repo", "model_provider": "openai", "model_name": "gpt-4o"},
    )
    assert r2.status_code == 429
    # restore
    get_settings().rate_limit_sessions_per_hour = 30
