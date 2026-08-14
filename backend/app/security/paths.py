"""Sandbox path jail — defense in depth against path traversal.

Even though sandboxes are isolated, every file path a tool touches is normalized
and confined to the session working directory. This prevents a model-proposed
path like ``../../etc/passwd`` or an absolute ``/etc/shadow`` from escaping the
repo checkout, and keeps tool behavior predictable.

We operate on POSIX semantics because the sandbox filesystem is Linux, regardless
of the host OS running this backend.
"""

from __future__ import annotations

import posixpath


class PathEscapeError(ValueError):
    """Raised when a requested path would resolve outside the working directory."""


def _normalize_workdir(workdir: str) -> str:
    # Absolute, no trailing slash (except root).
    wd = posixpath.normpath("/" + workdir.strip().lstrip("/"))
    return wd


def resolve_in_workdir(workdir: str, user_path: str) -> str:
    """Resolve ``user_path`` (relative to ``workdir``, or absolute) and confine it.

    Returns an absolute POSIX path guaranteed to be inside ``workdir``.
    Raises :class:`PathEscapeError` if the path escapes.
    """
    wd = _normalize_workdir(workdir)
    raw = (user_path or "").strip()
    if not raw:
        raise PathEscapeError("Empty path")

    # Reject NUL and other control characters outright.
    if "\x00" in raw:
        raise PathEscapeError("Path contains NUL byte")

    if posixpath.isabs(raw):
        candidate = posixpath.normpath(raw)
    else:
        candidate = posixpath.normpath(posixpath.join(wd, raw))

    # Confinement check: candidate must equal workdir or be a child of it.
    if candidate != wd and not candidate.startswith(wd + "/"):
        raise PathEscapeError(
            f"Path {user_path!r} resolves outside the working directory"
        )
    return candidate


def relative_to_workdir(workdir: str, user_path: str) -> str:
    """Return the confined path relative to the workdir (no leading slash)."""
    wd = _normalize_workdir(workdir)
    absolute = resolve_in_workdir(workdir, user_path)
    if absolute == wd:
        return "."
    return absolute[len(wd) + 1 :]
