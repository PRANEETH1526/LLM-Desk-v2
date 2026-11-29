"""Shared pytest fixtures.

The whole suite runs against an in-memory-ish SQLite database and never touches
real external services (LLM provider, E2B, GitHub, S3) — those are mocked or
routed to local in-process fakes. This keeps the suite fast and CI-safe.
"""

from __future__ import annotations

import os
import tempfile

import pytest

# Configure environment BEFORE importing app modules so settings pick it up.
_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()

# These are *assigned*, not defaulted. `setdefault` let whatever happened to be
# exported in the developer's shell silently replace the suite's own
# configuration: a leftover DATABASE_URL pointed the tests at a dead Postgres
# (and later at a deleted SQLite path), failing every test that touches the
# database with an error that looks nothing like the real cause. A leaked
# SANDBOX_PROVIDER=docker or DEMO_REPO_URL is worse — the suite would quietly
# start driving real containers or cloning from somewhere unexpected.
#
# To point the suite at a different database on purpose, set TEST_DATABASE_URL.
_FORCED_ENV = {
    "ENVIRONMENT": "test",
    "DATABASE_URL": os.environ.get(
        "TEST_DATABASE_URL", f"sqlite+aiosqlite:///{_TMP_DB.name}"
    ),
    "SANDBOX_PROVIDER": "local",
    "STORAGE_PROVIDER": "local",
    "STORAGE_LOCAL_DIR": tempfile.mkdtemp(prefix="sbx-storage-"),
    "MODEL_ROUTER": "litellm",  # tests inject fakes; never the offline mock
    "LOG_JSON": "false",
    "JWT_SECRET_KEY": "test-secret-key-that-is-at-least-32-bytes-long",
}
os.environ.update(_FORCED_ENV)
# Settings that must be absent, not merely overridden.
for _leaked in ("DEMO_REPO_URL", "E2B_API_KEY"):
    os.environ.pop(_leaked, None)


@pytest.fixture(scope="session", autouse=True)
def _configure_settings():
    from app.config import get_settings

    get_settings.cache_clear()
    yield


@pytest.fixture
async def db_engine():
    from app.db.base import Base, engine
    from app.db import models  # noqa: F401  (register metadata)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def client(db_engine):
    """An httpx AsyncClient wired to the ASGI app via ASGITransport."""
    import httpx

    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        # trigger lifespan manually for ASGITransport
        async with app.router.lifespan_context(app):
            yield ac


@pytest.fixture(autouse=True)
async def _reset_singletons():
    """Clear process-wide singletons between tests to avoid leakage."""
    from app.services.events import bus
    from app.services.sandbox_manager import manager

    yield
    for sbx in list(manager._live.values()):
        try:
            await sbx.close()
        except Exception:
            pass
    manager._live.clear()
    bus._seq.clear()
    bus._subscribers.clear()


@pytest.fixture
def git_remote(tmp_path):
    """Create a local bare git repo with one commit to act as a clonable remote."""
    import subprocess

    work = tmp_path / "seed"
    work.mkdir()

    def run(*args, cwd):
        subprocess.run(args, cwd=cwd, check=True, capture_output=True)

    run("git", "init", "-q", cwd=work)
    run("git", "config", "user.email", "seed@example.com", cwd=work)
    run("git", "config", "user.name", "Seed", cwd=work)
    (work / "README.md").write_text("# seed repo\n", encoding="utf-8")
    (work / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    run("git", "add", "-A", cwd=work)
    run("git", "commit", "-q", "-m", "initial", cwd=work)
    run("git", "branch", "-M", "main", cwd=work)

    bare = tmp_path / "remote.git"
    run("git", "clone", "-q", "--bare", str(work), str(bare), cwd=tmp_path)
    # Return a file URL git can clone from.
    return bare.as_posix()


@pytest.fixture
def use_local_remote(git_remote, monkeypatch):
    """Point the sandbox manager's clone/push URL at the local bare repo.

    Patches the token-free remote_url() (auth_env() returns {} for local remotes,
    which need no credentials).
    """
    from app.services import github

    monkeypatch.setattr(github, "remote_url", lambda repo: git_remote)
    return git_remote


@pytest.fixture
async def auth_client(client):
    """A client with a registered+logged-in user; returns (client, headers, user_id)."""
    email = "dev@example.com"
    password = "sup3r-secret-pw"
    r = await client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code in (200, 201), r.text
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    user_id = r.json()["user"]["id"]
    return client, headers, user_id
