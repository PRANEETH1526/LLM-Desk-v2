"""GitHub integration via REST (httpx) and git-over-HTTPS URL construction.

Every network call has an explicit timeout and bounded retry-with-backoff so a
slow/hanging GitHub can never wedge a session. The PAT is used both for REST
calls (validation, repo metadata) and for authenticated git clone/push URLs.
"""

from __future__ import annotations

import asyncio
import base64

import httpx

from app.config import get_settings
from app.logging import get_logger

log = get_logger("github")


class GitHubError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


async def _request_with_retry(
    method: str,
    url: str,
    *,
    token: str,
    max_retries: int = 2,
    **kwargs,
) -> httpx.Response:
    settings = get_settings()
    timeout = httpx.Timeout(settings.github_request_timeout_seconds)
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(max_retries + 1):
            try:
                resp = await client.request(method, url, headers=headers, **kwargs)
                # Retry only on transient server errors.
                if resp.status_code >= 500 and attempt < max_retries:
                    raise httpx.HTTPStatusError(
                        "server error", request=resp.request, response=resp
                    )
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise GitHubError(f"GitHub request failed: {exc}") from exc
    raise GitHubError(f"GitHub request failed: {last_exc}")  # pragma: no cover


async def validate_token(token: str) -> tuple[bool, str | None]:
    """Return (valid, detail). Hits GET /user."""
    settings = get_settings()
    try:
        resp = await _request_with_retry(
            "GET", f"{settings.github_api_base}/user", token=token
        )
    except GitHubError as exc:
        return False, str(exc)
    if resp.status_code == 200:
        login = resp.json().get("login", "unknown")
        return True, f"authenticated as {login}"
    if resp.status_code in (401, 403):
        return False, "token rejected by GitHub"
    return False, f"unexpected status {resp.status_code}"


def remote_url(repo_full_name: str) -> str:
    """Token-FREE clone/push URL. Auth is supplied out-of-band via :func:`auth_env`
    so the PAT never appears in the URL, in ``.git/config`` on disk, or in the
    process argument list (HIGH-1).

    In demo/offline mode (``DEMO_REPO_URL`` set) this returns the local repo URL.
    """
    demo = get_settings().demo_repo_url
    if demo:
        return demo
    return f"https://github.com/{repo_full_name}.git"


def auth_env(token: str | None) -> dict[str, str]:
    """Environment that injects an HTTP Authorization header for github.com via
    git's env-based config (``GIT_CONFIG_*``).

    The token is passed to the git subprocess through its environment only —
    never on the command line and never written into the repo's config — so it
    is not visible via ``ps`` or persisted to disk. Returns ``{}`` when there is
    no token (e.g. local/demo remotes that need no auth).
    """
    if not token:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        # Never let git block on an interactive credential prompt: on an auth
        # failure (bad/expired/wrong-scope PAT) git must fail fast, not hang until
        # the sandbox op timeout and surface a confusing "timed out". Two things
        # are needed to guarantee that across platforms:
        #   * GIT_TERMINAL_PROMPT=0 disables the terminal username/password prompt.
        #   * Overriding credential.helper to empty disables any configured helper
        #     (e.g. Git Credential Manager on Windows dev hosts) that would
        #     otherwise pop a GUI and block. The Authorization header above is what
        #     actually authenticates, so clearing the helper never affects success.
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        "GIT_CONFIG_KEY_1": "credential.helper",
        "GIT_CONFIG_VALUE_1": "",
    }


def authenticated_clone_url(token: str, repo_full_name: str) -> str:  # pragma: no cover
    """Deprecated: embedded the PAT in the URL (HIGH-1). Retained only so any
    external caller fails loudly rather than silently leaking a token."""
    raise RuntimeError(
        "authenticated_clone_url is removed for security; use remote_url() + auth_env()"
    )
