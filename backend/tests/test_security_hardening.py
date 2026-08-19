"""Regression tests for the security review fixes (HIGH-2, HIGH-3, MED-4, HIGH-1)."""

from __future__ import annotations

import jwt as pyjwt
import pytest

from app.config import INSECURE_JWT_DEFAULT, Settings, validate_production_security


def _prod_settings(**over):
    base = dict(environment="production", jwt_secret_key="a-strong-secret",
                sandbox_provider="e2b")
    base.update(over)
    return Settings(**base)


# ---- HIGH-2: JWT production guard ----

def test_jwt_default_secret_rejected_in_production(monkeypatch):
    """A token signed with the shipped default secret is rejected in production."""
    from app.security import jwt as jwtmod

    prod = _prod_settings(jwt_secret_key=INSECURE_JWT_DEFAULT)
    monkeypatch.setattr(jwtmod, "get_settings", lambda: prod)

    # Forge a token with the default secret (as an attacker would).
    forged = pyjwt.encode({"sub": "attacker", "type": "access"},
                          INSECURE_JWT_DEFAULT, algorithm="HS256")
    with pytest.raises(jwtmod.TokenError):
        jwtmod.decode_access_token(forged)


def test_jwt_signing_refused_with_default_in_production(monkeypatch):
    from app.security import jwt as jwtmod
    monkeypatch.setattr(jwtmod, "get_settings",
                        lambda: _prod_settings(jwt_secret_key=INSECURE_JWT_DEFAULT))
    with pytest.raises(jwtmod.TokenError):
        jwtmod.create_access_token("user-1")


def test_jwt_works_with_strong_secret_in_production(monkeypatch):
    from app.security import jwt as jwtmod
    monkeypatch.setattr(jwtmod, "get_settings", lambda: _prod_settings())
    tok = jwtmod.create_access_token("user-1")
    assert jwtmod.decode_access_token(tok) == "user-1"


def test_validate_production_security_flags_default_jwt():
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_production_security(_prod_settings(jwt_secret_key=INSECURE_JWT_DEFAULT))


# ---- HIGH-3: local sandbox blocked in production ----

def test_local_provider_blocked_in_production(monkeypatch):
    # get_sandbox_provider imports get_settings lazily from app.config.
    monkeypatch.setattr("app.config.get_settings",
                        lambda: _prod_settings(sandbox_provider="local"))
    from app.sandbox import get_sandbox_provider
    from app.sandbox.base import SandboxError
    with pytest.raises(SandboxError, match="not allowed in production"):
        get_sandbox_provider()


def test_validate_production_security_flags_local_sandbox():
    with pytest.raises(RuntimeError, match="SANDBOX_PROVIDER=local"):
        validate_production_security(_prod_settings(sandbox_provider="local"))


def test_startup_validation_passes_for_safe_prod():
    # strong secret + e2b -> no error
    validate_production_security(_prod_settings())


def test_local_provider_allowed_in_development(monkeypatch):
    monkeypatch.setattr("app.config.get_settings",
                        lambda: Settings(environment="development", sandbox_provider="local"))
    from app.sandbox import get_sandbox_provider
    from app.sandbox.local import LocalSandboxProvider
    assert isinstance(get_sandbox_provider(), LocalSandboxProvider)


# ---- MED-4: sandbox timeout exception must not echo the command ----

async def test_sandbox_timeout_excludes_command():
    from app.sandbox.base import SandboxTimeout
    from app.sandbox.local import LocalSandboxProvider
    sbx = await LocalSandboxProvider().create(workdir="/home/user/repo")
    try:
        secret = "https://x-access-token:SUPERSECRETTOKEN@github.com/x/y.git"
        with pytest.raises(SandboxTimeout) as ei:
            await sbx.run(f"sleep 3 # {secret}", timeout=0.3)
        assert "SUPERSECRETTOKEN" not in str(ei.value)
        assert "sleep" not in str(ei.value)
    finally:
        await sbx.close()


# ---- HIGH-1: PAT never in the git URL / argv / .git/config ----

def test_remote_url_is_token_free_and_auth_via_env():
    from app.services import github
    url = github.remote_url("owner/repo")
    assert url == "https://github.com/owner/repo.git"
    assert "token" not in url and "@" not in url

    env = github.auth_env("github_pat_SECRET123")
    # token must NOT be plaintext-embedded; it's base64 inside an auth header env
    assert "github_pat_SECRET123" not in env["GIT_CONFIG_VALUE_0"]
    assert env["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic ")
    assert github.auth_env(None) == {}  # local/demo remotes need no auth


def test_authenticated_clone_url_is_removed():
    from app.services import github
    with pytest.raises(RuntimeError, match="removed for security"):
        github.authenticated_clone_url("tok", "o/r")


async def test_clone_leaves_no_token_in_git_config(git_remote, monkeypatch):
    """After a real clone (local remote), the token appears nowhere in .git/config
    or the origin URL — proving the URL-embedding leak is closed."""
    import os

    from app.db.models import Session as SessionModel
    from app.services import github
    from app.services.sandbox_manager import SessionSandboxManager

    # Force github.com URL + auth env even though we clone a local bare repo:
    # the point is to prove the token never lands on disk regardless.
    monkeypatch.setattr(github, "remote_url", lambda repo: git_remote)
    TOKEN = "github_pat_SHOULD_NEVER_TOUCH_DISK"

    mgr = SessionSandboxManager()
    sbx = await mgr._provider.create(workdir="/home/user/repo")
    try:
        session = SessionModel(id="s1", user_id="u1", repo_full_name="o/r",
                               branch="main", model_provider="gemini", model_name="m")
        await mgr._clone_and_prepare(sbx, session, TOKEN)
        # read the cloned repo's .git/config off disk
        cfg = await sbx.read_file(".git/config")
        assert TOKEN not in cfg
        assert "x-access-token" not in cfg
        # origin url is token-free
        assert "@" not in [l for l in cfg.splitlines() if "url =" in l][0]
    finally:
        await sbx.close()


# ---- MED-5: message endpoint rate limit ----

async def test_message_endpoint_rate_limited(auth_client, use_local_remote, monkeypatch):
    from app.agent.loop import AgentRunner
    from app.services.model_router import AssistantTurn

    class NoopRouter:
        async def stream(self, **kw):
            return AssistantTurn(content="ok")

    monkeypatch.setattr("app.api.routes.messages.build_runner",
                        lambda: AgentRunner(router=NoopRouter()))
    client, headers, _ = auth_client
    await client.post("/credentials", headers=headers,
                      json={"kind": "llm_provider", "provider_name": "gemini", "secret": "k"})
    await client.post("/credentials", headers=headers,
                      json={"kind": "git_host", "provider_name": "github", "secret": "t"})
    sid = (await client.post("/sessions", headers=headers, json={
        "repo_full_name": "me/repo", "model_provider": "gemini", "model_name": "m"})).json()["id"]

    from app.config import get_settings
    get_settings().rate_limit_messages_per_hour = 1
    try:
        r1 = await client.post(f"/sessions/{sid}/messages", headers=headers, json={"content": "one"})
        assert r1.status_code == 202, r1.text
        r2 = await client.post(f"/sessions/{sid}/messages", headers=headers, json={"content": "two"})
        assert r2.status_code == 429
    finally:
        get_settings().rate_limit_messages_per_hour = 120
