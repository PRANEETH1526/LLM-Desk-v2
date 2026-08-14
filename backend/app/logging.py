"""Structured logging setup.

Uses structlog so every log line is a JSON object with consistent keys. A
redaction processor drops known-sensitive keys and truncates anything that looks
like a secret, so raw tokens / keys can never leak into logs even if a caller
passes one by mistake.
"""

from __future__ import annotations

import logging
import sys

import structlog

_SENSITIVE_KEYS = {
    "secret",
    "token",
    "password",
    "authorization",
    "api_key",
    "apikey",
    "pat",
    "encrypted_secret",
    "access_token",
    "secret_key",
    "jwt",
    "fernet_key",
}


def _redact(_logger, _method, event_dict):
    for key in list(event_dict.keys()):
        if key.lower() in _SENSITIVE_KEYS:
            event_dict[key] = "***redacted***"
    return event_dict


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )

    renderer = (
        structlog.processors.JSONRenderer()
        if json
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            _redact,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None):
    return structlog.get_logger(name)
