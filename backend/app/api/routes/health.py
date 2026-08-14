"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.deps import get_db
from app.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict:
    """Liveness: process is up."""
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
async def readyz(db: AsyncSession = Depends(get_db)) -> dict:
    """Readiness: dependencies (database) reachable."""
    settings = get_settings()
    db_ok = True
    try:
        await db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - defensive
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "environment": settings.environment,
        "checks": {"database": db_ok},
    }
