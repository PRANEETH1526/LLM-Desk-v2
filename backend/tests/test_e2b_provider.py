"""Tests for the E2B provider reconnect contract (E2B-0).

These do NOT hit the E2B API. They (a) prove our provider's connect() wraps a
successful reconnect and gracefully falls back to None on failure, and (b)
statically assert the installed SDK still exposes a by-id reconnect classmethod,
so a future SDK that drops it fails loudly here instead of silently.
"""

from __future__ import annotations

import pytest

from app.sandbox.e2b import E2BSandbox, E2BSandboxProvider


class _FakeInner:
    sandbox_id = "sbx-reconnected"

    class commands:  # noqa: N801
        @staticmethod
        async def run(*a, **k):
            class R:
                exit_code = 0
                stdout = ""
                stderr = ""
            return R()


async def test_provider_connect_wraps_reconnected_sandbox(monkeypatch):
    class FakeAsyncSandbox:
        @classmethod
        async def connect(cls, sandbox_id, **opts):
            assert sandbox_id == "sbx-123"  # by-id reconnect
            return _FakeInner()

    monkeypatch.setattr("app.sandbox.e2b._import_e2b", lambda: FakeAsyncSandbox)
    monkeypatch.setattr("app.sandbox.e2b.get_settings",
                        lambda: type("S", (), {"e2b_api_key": "e2b_x"})())

    provider = E2BSandboxProvider()
    sbx = await provider.connect("sbx-123", workdir="/home/user/repo")
    assert isinstance(sbx, E2BSandbox)
    assert sbx.id == "sbx-reconnected"


async def test_provider_connect_falls_back_to_none_on_failure(monkeypatch):
    class FailingAsyncSandbox:
        @classmethod
        async def connect(cls, sandbox_id, **opts):
            raise RuntimeError("sandbox expired")

    monkeypatch.setattr("app.sandbox.e2b._import_e2b", lambda: FailingAsyncSandbox)
    monkeypatch.setattr("app.sandbox.e2b.get_settings",
                        lambda: type("S", (), {"e2b_api_key": "e2b_x"})())

    provider = E2BSandboxProvider()
    # Deliberate graceful fallback: manager then provisions a fresh sandbox.
    assert await provider.connect("sbx-123", workdir="/home/user/repo") is None


def test_installed_sdk_has_by_id_reconnect_classmethod():
    """Guard: the real SDK must expose a by-id reconnect. If a future e2b drops
    it, our connect() call form is wrong and this test flags it."""
    import inspect

    try:
        from e2b_code_interpreter import AsyncSandbox
    except ImportError:
        pytest.skip("e2b SDK not installed")

    # The dual-dispatch classmethod backing AsyncSandbox.connect on the class.
    cls_connect = None
    for klass in AsyncSandbox.__mro__:
        if "_cls_connect_sandbox" in vars(klass):
            cls_connect = vars(klass)["_cls_connect_sandbox"]
            break
    assert cls_connect is not None, "SDK no longer exposes _cls_connect_sandbox"
    fn = getattr(cls_connect, "__func__", cls_connect)
    params = inspect.signature(fn).parameters
    assert "sandbox_id" in params, "reconnect classmethod lost its sandbox_id param"
