"""Alembic migrations must produce exactly the schema the ORM models declare.

In development/test the app creates tables straight from the models on boot
(``create_all``), so a model change that ships without a migration passes every
other test and only breaks a real deploy, where the container runs
``alembic upgrade head`` and nothing else. This test runs that same CLI path
against an empty database, then ``alembic check``, which fails if autogenerate
would still emit any operation (a missing table, column, index, or type change).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _alembic(*args: str, db_url: str) -> subprocess.CompletedProcess:
    # A subprocess keeps this hermetic: alembic/env.py reads DATABASE_URL from the
    # (cached) app settings, so an in-process run would hit the suite's shared DB.
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": db_url},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_migrations_match_models(tmp_path):
    db_url = "sqlite+aiosqlite:///" + (tmp_path / "migrated.db").as_posix()

    upgrade = _alembic("upgrade", "head", db_url=db_url)
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    check = _alembic("check", db_url=db_url)
    assert check.returncode == 0, (
        "ORM models and Alembic migrations have drifted. Generate a migration with "
        '`alembic revision --autogenerate -m "..."` and review it.\n'
        + check.stdout
        + check.stderr
    )
