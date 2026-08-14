"""Credential endpoint tests, including encryption-at-rest verification."""

from __future__ import annotations

import pytest
from sqlalchemy import select


async def test_add_list_delete_credential(auth_client):
    client, headers, _ = auth_client
    r = await client.post(
        "/credentials",
        headers=headers,
        json={
            "kind": "llm_provider",
            "provider_name": "openai",
            "secret": "sk-test-abcd1234",
            "label": "my-openai",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    cred_id = body["id"]
    assert body["hint"] == "…1234"
    assert "secret" not in body  # secret never returned

    r = await client.get("/credentials", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = await client.delete(f"/credentials/{cred_id}", headers=headers)
    assert r.status_code == 204

    r = await client.get("/credentials", headers=headers)
    assert r.json() == []


async def test_secret_is_encrypted_at_rest(auth_client, db_engine):
    client, headers, _ = auth_client
    secret = "sk-super-secret-value-xyz"
    r = await client.post(
        "/credentials",
        headers=headers,
        json={"kind": "llm_provider", "provider_name": "anthropic", "secret": secret},
    )
    assert r.status_code == 201

    # Inspect the raw DB row: the stored blob must NOT contain the plaintext.
    from app.db.base import SessionLocal
    from app.db.models import Credential

    async with SessionLocal() as db:
        cred = (await db.scalars(select(Credential))).first()
        assert cred is not None
        assert secret not in cred.encrypted_secret
        # And it must round-trip back through the cipher.
        from app.security.crypto import get_cipher

        assert get_cipher().decrypt(cred.encrypted_secret) == secret


async def test_credential_isolation_between_users(client):
    # user 1
    r = await client.post("/auth/register", json={"email": "u1@b.com", "password": "password123"})
    h1 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.post(
        "/credentials", headers=h1,
        json={"kind": "git_host", "provider_name": "github", "secret": "ghp_secret"},
    )
    cred_id = r.json()["id"]

    # user 2 cannot see or delete user 1's credential
    r = await client.post("/auth/register", json={"email": "u2@b.com", "password": "password123"})
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get("/credentials", headers=h2)
    assert r.json() == []
    r = await client.delete(f"/credentials/{cred_id}", headers=h2)
    assert r.status_code == 404


async def test_validate_git_credential(auth_client, monkeypatch):
    client, headers, _ = auth_client
    r = await client.post(
        "/credentials", headers=headers,
        json={"kind": "git_host", "provider_name": "github", "secret": "ghp_xxx"},
    )
    cred_id = r.json()["id"]

    async def fake_validate(token):
        assert token == "ghp_xxx"
        return True, "authenticated as octocat"

    monkeypatch.setattr("app.api.routes.credentials.github.validate_token", fake_validate)

    r = await client.post(f"/credentials/{cred_id}/validate", headers=headers)
    assert r.status_code == 200
    assert r.json()["valid"] is True


async def test_validate_llm_credential_optimistic(auth_client):
    client, headers, _ = auth_client
    r = await client.post(
        "/credentials", headers=headers,
        json={"kind": "llm_provider", "provider_name": "openai", "secret": "sk-abc"},
    )
    cred_id = r.json()["id"]
    r = await client.post(f"/credentials/{cred_id}/validate", headers=headers)
    assert r.status_code == 200
    assert r.json()["valid"] is True
