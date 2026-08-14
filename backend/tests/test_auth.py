"""Auth endpoint tests — happy paths and error paths."""

from __future__ import annotations


async def test_register_and_login(client):
    r = await client.post(
        "/auth/register", json={"email": "a@b.com", "password": "password123"}
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "a@b.com"
    assert "access_token" in body

    # login with same creds
    r2 = await client.post(
        "/auth/login", json={"email": "a@b.com", "password": "password123"}
    )
    assert r2.status_code == 200
    assert r2.json()["access_token"]


async def test_register_duplicate_email(client):
    payload = {"email": "dup@b.com", "password": "password123"}
    await client.post("/auth/register", json=payload)
    r = await client.post("/auth/register", json=payload)
    assert r.status_code == 409


async def test_login_wrong_password(client):
    await client.post(
        "/auth/register", json={"email": "c@b.com", "password": "password123"}
    )
    r = await client.post(
        "/auth/login", json={"email": "c@b.com", "password": "wrongpass1"}
    )
    assert r.status_code == 401


async def test_login_unknown_user(client):
    r = await client.post(
        "/auth/login", json={"email": "nobody@b.com", "password": "password123"}
    )
    assert r.status_code == 401


async def test_me_requires_auth(client):
    r = await client.get("/auth/me")
    assert r.status_code == 401


async def test_me_with_token(auth_client):
    client, headers, user_id = auth_client
    r = await client.get("/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] == user_id


async def test_register_weak_password_rejected(client):
    r = await client.post("/auth/register", json={"email": "w@b.com", "password": "short"})
    assert r.status_code == 422
