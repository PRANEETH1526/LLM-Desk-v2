"""The suite must configure itself, not inherit the developer's shell.

`conftest.py` used to apply its settings with `os.environ.setdefault`, so an
exported value won whenever one happened to be present. That turned an unrelated
shell variable into a suite-wide failure: a leftover `DATABASE_URL` pointed every
database test at a dead Postgres, and the resulting `ConnectionRefusedError`
looked like a code fault rather than a stray export. A leaked
`SANDBOX_PROVIDER=docker` or `DEMO_REPO_URL` is worse than noisy — the tests
would drive real containers, or clone and push somewhere unintended.

These checks run against the live settings object the app actually uses.
"""

from __future__ import annotations

import os

from app.config import get_settings


def test_database_is_the_suites_own_sqlite_file():
    url = get_settings().database_url
    assert url.startswith("sqlite+aiosqlite:///"), url
    # Guards the specific breakage: a Postgres URL exported in the shell.
    assert "postgresql" not in url
    assert "asyncpg" not in url


def test_environment_is_test():
    settings = get_settings()
    assert settings.environment == "test"
    assert settings.is_production is False


def test_sandbox_and_storage_stay_in_process():
    settings = get_settings()
    # Not "docker" or "e2b": the suite must never touch a real daemon or the
    # E2B API, whatever is exported.
    assert settings.sandbox_provider == "local"
    assert settings.storage_provider == "local"


def test_no_demo_repo_override_is_in_effect():
    # DEMO_REPO_URL redirects every clone/push; tests set their own remote via
    # the `use_local_remote` fixture instead.
    assert get_settings().demo_repo_url is None
    assert "DEMO_REPO_URL" not in os.environ


def test_model_router_is_not_the_offline_mock():
    # Tests inject their own fake routers. Falling back to MODEL_ROUTER=mock
    # would make an unconfigured test silently "pass" against canned replies.
    assert get_settings().model_router == "litellm"


def test_jwt_secret_is_not_the_insecure_default():
    from app.config import INSECURE_JWT_DEFAULT

    assert get_settings().jwt_secret_key != INSECURE_JWT_DEFAULT
