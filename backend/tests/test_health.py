"""Health endpoint tests (also exercises app boot + DB readiness)."""

from __future__ import annotations


async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_readyz(client):
    r = await client.get("/readyz")
    assert r.status_code == 200
    body = r.json()
    assert body["checks"]["database"] is True
