"""Sandbox package: the ``Sandbox``/``SandboxProvider`` abstraction (``base``)
plus the config-driven selection of a concrete provider.

``get_sandbox_provider`` lives here rather than in ``base`` so the abstraction
module stays dependency-free — it never imports config or the concrete provider
modules. The heavy provider SDKs are imported lazily inside the factory.
"""

from __future__ import annotations

from app.sandbox.base import SandboxError, SandboxProvider


def get_sandbox_provider() -> SandboxProvider:
    """Select the provider from settings. Imports are lazy so the heavy E2B SDK
    is only required when actually using it."""
    from app.config import get_settings

    settings = get_settings()
    provider = settings.sandbox_provider.lower()
    if provider == "e2b":
        from app.sandbox.e2b import E2BSandboxProvider

        return E2BSandboxProvider()
    if provider == "docker":
        # One isolated container per session. A valid production provider
        # (self-hosted, e.g. Oracle Cloud) — unlike "local", it is NOT blocked
        # in production. The docker SDK is imported lazily inside the module.
        from app.sandbox.docker import DockerSandboxProvider

        return DockerSandboxProvider()
    if provider == "local":
        # The local provider runs shell/file ops on the host with no isolation.
        # Never allow it in production, even if misconfigured (HIGH-3).
        if settings.is_production:
            raise SandboxError(
                "SANDBOX_PROVIDER=local is not allowed in production; set it to 'e2b'"
            )
        from app.sandbox.local import LocalSandboxProvider

        return LocalSandboxProvider()
    raise SandboxError(f"Unknown sandbox provider: {provider}")


__all__ = ["get_sandbox_provider"]
