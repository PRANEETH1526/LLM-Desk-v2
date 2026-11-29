"""FastAPI application factory.

Wires config, logging, exception handling, and routers. Uses an async lifespan
to (optionally) bootstrap the schema in dev/test. Production relies on Alembic.
"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.logging import configure_logging, get_logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    log = get_logger("startup")
    # Refuse to boot with insecure production configuration (HIGH-2 / HIGH-3).
    from app.config import validate_production_security

    validate_production_security(settings)
    log.info("service.start", environment=settings.environment, app=settings.app_name)

    # In dev/test we create tables on boot for convenience. Production migrates.
    if settings.environment.lower() in {"development", "test"}:
        from app.db.base import create_all

        await create_all()
    yield
    log.info("service.stop")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    app = FastAPI(
        title="Mobile AI Coding Agent — Backend",
        version="0.1.0",
        lifespan=lifespan,
    )

    # CORS: a browser-based client (e.g. the Flutter web build) is served from a
    # different origin than the API, so it needs CORS to call it and to read the
    # SSE stream. Permissive only in dev/test; production must set explicit
    # origins via CORS_ALLOW_ORIGINS (comma-separated) or browsers are blocked.
    from fastapi.middleware.cors import CORSMiddleware

    if settings.environment.lower() in {"development", "test"}:
        allow_origins = ["*"]
    else:
        allow_origins = [o.strip() for o in settings.cors_allow_origins.split(",") if o.strip()]
    if allow_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allow_origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["x-request-id"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        log = get_logger("http")
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("http.error")
            raise
        finally:
            structlog.contextvars.unbind_contextvars("method", "path")
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        log.info("http.request", status_code=response.status_code, elapsed_ms=elapsed_ms)
        response.headers["x-request-id"] = request_id
        return response

    # --- Routers ---
    from app.api.routes import (
        attachments,
        auth,
        chat,
        credentials,
        health,
        messages,
        providers,
        sessions,
    )

    app.include_router(health.router)
    app.include_router(auth.router, prefix="/auth")
    app.include_router(credentials.router, prefix="/credentials")
    app.include_router(providers.router, prefix="/providers")
    app.include_router(sessions.router, prefix="/sessions")
    app.include_router(messages.router)
    app.include_router(chat.router)
    app.include_router(attachments.router, prefix="/attachments")

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        get_logger("http").exception("unhandled")
        # In production the detail is deliberately opaque so internal errors never
        # leak stack/context to clients. In development/test we surface the real
        # exception type + message — otherwise a bare "Internal server error" on
        # the client is undebuggable without tailing the server logs.
        if settings.is_production:
            detail = "Internal server error"
        else:
            detail = f"{type(exc).__name__}: {exc}"
        return JSONResponse(
            status_code=500,
            content={"detail": detail},
        )

    return app


app = create_app()
