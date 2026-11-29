"""Regression tests for POSIX-bash resolution in the local sandbox.

The local provider must run its shell through a *real* POSIX ``bash``. On
Windows, ``shutil.which("bash")`` often resolves to the WSL relay launcher
(``C:\\Windows\\System32\\bash.exe``) or its Store alias before Git for Windows'
bash. On a machine with no installed WSL distro those shims fail *every* command
with ``WSL (… - Relay) ERROR: … execvpe(/bin/bash) failed`` — which previously
made 17 tests fail with that cryptic message (and made the timeout test fail as
"DID NOT RAISE", since the shim exits immediately instead of running ``sleep``).

These tests verify the *correct* bash resolves — not merely that some ``bash``
exists — so the shim can never be selected again silently.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from app.sandbox import local
from app.sandbox.base import SandboxError
from app.sandbox.local import (
    LocalSandboxProvider,
    _is_wsl_bash_shim,
    _resolve_bash,
)


def test_resolved_bash_is_a_functional_posix_shell():
    """The resolved shell must run a POSIX-only construct successfully.

    This is the portable guard that would have caught the WSL-shim bug: the
    shim fails this with a relay error and a non-zero exit; a real bash (Git
    for Windows' or Linux') runs ``test -d /`` and prints the marker.
    """
    bash = _resolve_bash()
    if bash is None:
        pytest.skip("no POSIX bash resolved on this machine")

    proc = subprocess.run(
        [bash, "-c", "test -d / && printf __POSIX_OK__"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"resolved bash {bash!r} is not a working POSIX shell; "
        f"stderr={proc.stderr!r}"
    )
    assert "__POSIX_OK__" in proc.stdout
    # A relay/shim would have leaked its signature instead of running the command.
    assert "Relay" not in proc.stderr and "execvpe" not in proc.stderr


@pytest.mark.skipif(os.name != "nt", reason="WSL shim only exists on Windows")
def test_resolved_bash_is_not_the_wsl_shim_on_windows():
    bash = _resolve_bash()
    assert bash is not None
    assert not _is_wsl_bash_shim(bash), (
        f"resolver picked the WSL/Store shim {bash!r} instead of Git bash"
    )


def test_shim_classifier_flags_launchers_and_clears_git_bash():
    # Build paths with the platform separator so the classifier's normcase
    # substring match is exercised the same way it runs in production.
    system32 = os.path.join("C:\\", "Windows", "System32", "bash.exe")
    store = os.path.join(
        "C:\\", "Users", "x", "AppData", "Local",
        "Microsoft", "WindowsApps", "bash.exe",
    )
    git_bash = os.path.join("C:\\", "Program Files", "Git", "bin", "bash.exe")
    git_usr_bash = os.path.join(
        "C:\\", "Program Files", "Git", "usr", "bin", "bash.exe"
    )

    if os.name == "nt":
        # Case-insensitive path handling only applies on Windows.
        assert _is_wsl_bash_shim(system32)
        assert _is_wsl_bash_shim(store)
        assert _is_wsl_bash_shim(system32.lower())
    assert not _is_wsl_bash_shim(git_bash)
    assert not _is_wsl_bash_shim(git_usr_bash)


@pytest.mark.skipif(os.name != "nt", reason="PATH-order shim shadowing is Windows-only")
def test_resolver_skips_shim_even_when_first_on_path(monkeypatch, tmp_path):
    """A shim placed first on PATH must not shadow the real Git bash."""
    # Fake System32 shim directory, listed first on PATH.
    shim_dir = tmp_path / "Windows" / "System32"
    shim_dir.mkdir(parents=True)
    (shim_dir / "bash.exe").write_text("shim")

    real = _resolve_bash()  # what we actually have installed
    if real is None:
        pytest.skip("no real Git bash installed to distinguish from the shim")

    monkeypatch.setenv("PATH", str(shim_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("LOCAL_SANDBOX_BASH", raising=False)

    resolved = _resolve_bash()
    assert resolved is not None
    assert not _is_wsl_bash_shim(resolved)
    assert os.path.normcase(resolved) != os.path.normcase(str(shim_dir / "bash.exe"))


def test_override_env_var_is_honored(monkeypatch, tmp_path):
    fake_bash = tmp_path / "custom-bash"
    fake_bash.write_text("#!/bin/sh\n")
    monkeypatch.setenv("LOCAL_SANDBOX_BASH", str(fake_bash))
    assert _resolve_bash() == str(fake_bash)


def test_missing_override_falls_through_to_detection(monkeypatch):
    # A set-but-nonexistent override must not be returned verbatim (that would
    # surface as an opaque FileNotFoundError at run() time).
    monkeypatch.setenv("LOCAL_SANDBOX_BASH", os.path.join("no", "such", "bash"))
    resolved = _resolve_bash()
    assert resolved != os.path.join("no", "such", "bash")


async def test_run_raises_clear_error_when_no_bash(monkeypatch):
    """With no POSIX bash on Windows, ``run`` names the missing dependency
    instead of surfacing the opaque WSL relay error."""
    if os.name != "nt":
        pytest.skip("clear-error branch is Windows-specific")
    monkeypatch.setattr(local, "_BASH", None)
    sbx = await LocalSandboxProvider().create(workdir="/home/user/repo")
    try:
        with pytest.raises(SandboxError) as ei:
            await sbx.run("echo hi")
        msg = str(ei.value)
        assert "Git for Windows" in msg and "LOCAL_SANDBOX_BASH" in msg
    finally:
        await sbx.close()


async def test_git_auth_env_reaches_git_through_resolved_bash():
    """HIGH-1 guard across the bash-resolution change: the env-based auth header
    (``GIT_CONFIG_*``) must still pass through the *resolved* bash to git.

    Changing which binary runs the command could in principle break how env vars
    reach the subprocess; this pins that the ``run(..., env=)`` plumbing carries
    the injected config all the way into git (applied at ``command`` scope, not
    read from disk), exactly as the git-over-HTTPS auth flow relies on.
    """
    from app.services import github

    if local._BASH is None:
        pytest.skip("no POSIX bash resolved on this machine")

    sbx = await LocalSandboxProvider().create(workdir="/home/user/repo")
    try:
        auth = github.auth_env("github_pat_SECRET123")

        # (a) the env vars themselves survive the trip through resolved bash
        echoed = await sbx.run("echo $GIT_CONFIG_COUNT:$GIT_CONFIG_KEY_0", env=auth)
        assert echoed.stdout.strip() == "2:http.https://github.com/.extraheader"

        # (b) git, invoked through that bash, actually applies the injected
        #     header — surfaced at "command" scope, i.e. from env not disk.
        listed = await sbx.run("git config --list --show-scope", env=auth)
        assert "extraheader" in listed.stdout.lower()
        assert "command\t" in listed.stdout or "command " in listed.stdout
    finally:
        await sbx.close()
