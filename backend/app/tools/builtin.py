"""Built-in tools the agent invokes against the sandbox.

Seven plain function-calling tools: read_file, write_file, list_dir, run_shell,
git_diff, git_commit, git_push. Every file path is jailed to the session workdir
before touching the sandbox (defense in depth). File-mutating tools record a
proposed diff via the injected recorder so the approval flow can commit later —
they never commit on their own.

``git_commit`` commits exactly the paths it is given (the approved diffs) with
repository hooks disabled, so an approved commit can only ever contain reviewed
files. See :func:`BuiltinToolProvider._tool_git_commit`.
"""

from __future__ import annotations

import shlex
from typing import Any

from app.logging import get_logger
from app.sandbox.base import SandboxError, SandboxTimeout
from app.security.paths import PathEscapeError, relative_to_workdir
from app.services import github
from app.tools.base import ToolContext, ToolResult, ToolSpec

log = get_logger("tools")

_MAX_FILE_BYTES = 512 * 1024  # cap read/write payloads fed to the model

# Git-level options used by the approval commit. Both are load-bearing for the
# "only approved content is committed" invariant:
#
# * ``core.hooksPath`` pointing at a non-directory disables every repository
#   hook. Without it a ``pre-commit`` hook can ``git add`` extra files into the
#   commit being created, and the agent can install one through ``run_shell``
#   (``.git/hooks/pre-commit``, or ``core.hooksPath`` aimed at a tracked
#   directory) — unreviewed content in an approved commit. Verified both ways on
#   git 2.45: with a hook the commit gains the hook's file, with this override it
#   does not. ``/dev/null`` is not a directory on Linux and does not exist on
#   Windows, so hook lookup fails on both.
# * ``--literal-pathspecs`` makes each approved path a literal filename rather
#   than a glob, so a file named e.g. ``[ab].txt`` cannot widen the commit.
_GIT_SAFE_OPTS = "-c core.hooksPath=/dev/null"
_LITERAL = "--literal-pathspecs"


def _normalize_commit_paths(raw: Any, workdir: str) -> list[str]:
    """Jail and de-duplicate the approved paths for a commit.

    Raises :class:`PathEscapeError` (traversal) or :class:`ValueError` (anything
    that must never be committed) so the caller can report a precise reason.
    """
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError(
            "git_commit requires 'paths': the approved files to commit. "
            "Commits are limited to the files the user reviewed."
        )
    paths: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Approved paths must be non-empty strings")
        rel = relative_to_workdir(workdir, item)  # re-jail: defense in depth
        if rel == ".":
            raise ValueError("Refusing to commit the whole working directory")
        if rel == ".git" or rel.startswith(".git/"):
            raise ValueError(f"Refusing to commit a path inside .git: {item!r}")
        if rel not in paths:
            paths.append(rel)
    return paths


class BuiltinToolProvider:
    """The default ToolProvider. Conforms to app.tools.base.ToolProvider."""

    # Tool names the model may call autonomously. git_commit / git_push are
    # intentionally excluded — they run only through the explicit approval flow,
    # so the agent can never auto-commit.
    AUTONOMOUS = {"read_file", "write_file", "list_dir", "run_shell", "git_diff"}

    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="read_file",
                description="Read a UTF-8 text file from the repository.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Repo-relative file path"}
                    },
                    "required": ["path"],
                },
            ),
            ToolSpec(
                name="write_file",
                description=(
                    "Create or overwrite a text file with new contents. This "
                    "proposes a change; it is not committed until the user approves."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Repo-relative file path"},
                        "content": {"type": "string", "description": "Full new file contents"},
                    },
                    "required": ["path", "content"],
                },
            ),
            ToolSpec(
                name="list_dir",
                description="List entries in a repository directory.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Repo-relative directory (default repo root)",
                            "default": ".",
                        }
                    },
                },
            ),
            ToolSpec(
                name="run_shell",
                description=(
                    "Run a shell command in the repository (e.g. run tests, a "
                    "linter, or a build). Returns exit code, stdout, stderr."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "Shell command to run"}
                    },
                    "required": ["command"],
                },
            ),
            ToolSpec(
                name="git_diff",
                description="Show the current uncommitted changes as a unified diff.",
                parameters={"type": "object", "properties": {}},
            ),
            ToolSpec(
                name="git_commit",
                description=(
                    "Commit exactly the given approved files (approval-gated). "
                    "Anything else in the working tree is left uncommitted."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string", "description": "Commit message"},
                        "paths": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Repo-relative paths the user approved. Required: "
                                "only these files are committed."
                            ),
                        },
                    },
                    "required": ["message", "paths"],
                },
            ),
            ToolSpec(
                name="git_push",
                description="Push committed changes to the remote branch (approval-gated).",
                parameters={"type": "object", "properties": {}},
            ),
        ]

    def handles(self, name: str) -> bool:
        return name in {s.name for s in self.specs()}

    async def invoke(
        self, name: str, arguments: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return ToolResult.error(f"Unknown tool: {name}")
        try:
            return await handler(arguments, context)
        except PathEscapeError as exc:
            return ToolResult.error(f"Path rejected: {exc}")
        except SandboxTimeout as exc:
            return ToolResult.error(f"Operation timed out: {exc}")
        except SandboxError as exc:
            return ToolResult.error(str(exc))
        except Exception as exc:  # pragma: no cover - defensive catch-all
            log.exception("tool.unexpected_error", tool=name)
            return ToolResult.error(f"Tool error: {exc}")

    # --- individual tools ---

    async def _tool_read_file(self, args, ctx: ToolContext) -> ToolResult:
        rel = relative_to_workdir(ctx.workdir, args["path"])
        content = await ctx.sandbox.read_file(rel)
        if len(content.encode("utf-8")) > _MAX_FILE_BYTES:
            content = content[:_MAX_FILE_BYTES]
            truncated = True
        else:
            truncated = False
        return ToolResult.success(
            display=f"read {rel} ({len(content)} chars)",
            path=rel,
            content=content,
            truncated=truncated,
        )

    async def _tool_write_file(self, args, ctx: ToolContext) -> ToolResult:
        rel = relative_to_workdir(ctx.workdir, args["path"])
        # The path jail stops traversal out of the workdir, but `.git` lives
        # inside it. Writing there is never a legitimate source edit and is how a
        # hook or a rewritten remote would be planted, so refuse it outright.
        if rel == ".git" or rel.startswith(".git/"):
            return ToolResult.error(
                "Refusing to write inside .git — source files only"
            )
        new_content = args["content"]
        if len(new_content.encode("utf-8")) > _MAX_FILE_BYTES:
            return ToolResult.error("File content exceeds size limit")

        before: str | None = None
        if await ctx.sandbox.exists(rel):
            try:
                before = await ctx.sandbox.read_file(rel)
            except SandboxError:
                before = None

        await ctx.sandbox.write_file(rel, new_content)

        if ctx.record_diff is not None:
            await ctx.record_diff(rel, before, new_content)

        return ToolResult.success(
            display=f"wrote {rel} ({len(new_content)} chars)",
            path=rel,
            created=before is None,
        )

    async def _tool_list_dir(self, args, ctx: ToolContext) -> ToolResult:
        rel = relative_to_workdir(ctx.workdir, args.get("path", "."))
        entries = await ctx.sandbox.list_dir(rel)
        listing = [{"name": e.name, "type": e.type} for e in entries]
        return ToolResult.success(
            display=f"listed {rel} ({len(listing)} entries)",
            path=rel,
            entries=listing,
        )

    async def _tool_run_shell(self, args, ctx: ToolContext) -> ToolResult:
        command = args["command"]
        result = await ctx.sandbox.run(command, timeout=ctx.op_timeout)
        display = f"$ {command}\n(exit {result.exit_code})"
        return ToolResult(
            ok=result.exit_code == 0,
            output={
                "exit_code": result.exit_code,
                "stdout": result.stdout[-_MAX_FILE_BYTES:],
                "stderr": result.stderr[-_MAX_FILE_BYTES:],
            },
            display=display,
        )

    async def _tool_git_diff(self, args, ctx: ToolContext) -> ToolResult:
        # -N marks untracked files so new files appear in the diff.
        await ctx.sandbox.run("git add -A -N", timeout=ctx.op_timeout)
        result = await ctx.sandbox.run("git --no-pager diff", timeout=ctx.op_timeout)
        return ToolResult.success(
            display="git diff",
            diff=result.stdout,
        )

    async def _tool_git_commit(self, args, ctx: ToolContext) -> ToolResult:
        """Commit ONLY the approved paths.

        This used to run ``git add -A``, which staged whatever happened to be in
        the working tree — build artifacts from ``run_shell``, editor backups, a
        stray credential file — and committed them alongside the diff the user
        actually approved. Staging the approved paths explicitly keeps the
        approval gate meaningful: the commit contains the reviewed files and
        nothing else.

        ``--only`` restricts the commit to the named paths even if the agent
        staged other files itself (``run_shell`` can call ``git add``); those
        stay staged and uncommitted.
        """
        message = args["message"]
        try:
            paths = _normalize_commit_paths(args.get("paths"), ctx.workdir)
        except PathEscapeError:
            raise  # handled by invoke() -> "Path rejected: ..."
        except ValueError as exc:
            return ToolResult.error(str(exc))

        quoted = " ".join(shlex.quote(p) for p in paths)

        # Fail before touching git if an approved path is gone (e.g. a later
        # run_shell deleted it): `git add` would abort with a bare "pathspec did
        # not match any files". One command instead of one probe per path.
        probe = await ctx.sandbox.run(
            f'for p in {quoted}; do [ -e "$p" ] || printf "%s\\n" "$p"; done',
            timeout=ctx.op_timeout,
        )
        missing = [line.strip() for line in probe.stdout.splitlines() if line.strip()]
        if missing:
            return ToolResult.error(
                "Approved files are no longer present in the sandbox: "
                + ", ".join(missing),
                missing=missing,
            )

        add = await ctx.sandbox.run(
            f"git {_GIT_SAFE_OPTS} {_LITERAL} add -- {quoted}", timeout=ctx.op_timeout
        )
        if add.exit_code != 0:
            # Most common cause: an approved path is covered by .gitignore. We do
            # not force-add it — silently tracking an ignored file is worse than
            # a clear failure the user can act on.
            return ToolResult.error(
                f"git add failed for the approved paths: {add.stderr or add.stdout}",
                stdout=add.stdout,
                stderr=add.stderr,
            )

        # Identity is passed per-invocation rather than written into .git/config:
        # one less mutation of the repo, and it cannot be overwritten by the agent.
        identity = (
            f"-c user.name={shlex.quote(ctx.git_author_name)} "
            f"-c user.email={shlex.quote(ctx.git_author_email)}"
        )
        commit = await ctx.sandbox.run(
            f"git {_GIT_SAFE_OPTS} {identity} {_LITERAL} commit --only "
            f"-m {shlex.quote(message)} -- {quoted}",
            timeout=ctx.op_timeout,
        )
        if commit.exit_code != 0:
            combined = commit.stderr or commit.stdout
            if "nothing to commit" in combined.lower():
                return ToolResult.error(
                    "Nothing to commit: the approved files match the last commit "
                    "already.",
                    stdout=commit.stdout,
                    stderr=commit.stderr,
                )
            return ToolResult.error(
                f"git commit failed: {combined}",
                stdout=commit.stdout,
                stderr=commit.stderr,
            )
        sha = await ctx.sandbox.run("git rev-parse HEAD", timeout=ctx.op_timeout)
        commit_sha = sha.stdout.strip()
        return ToolResult.success(
            display=f"committed {commit_sha[:8]} ({len(paths)} file(s))",
            commit_sha=commit_sha,
            paths=paths,
        )

    async def _tool_git_push(self, args, ctx: ToolContext) -> ToolResult:
        if not ctx.git_token:
            return ToolResult.error("No GitHub token available for push")
        url = github.remote_url(ctx.repo_full_name)  # token-free
        auth = github.auth_env(ctx.git_token)  # token via env, not argv/disk
        push = await ctx.sandbox.run(
            f"git push {shlex.quote(url)} HEAD:{shlex.quote(ctx.branch)}",
            timeout=ctx.op_timeout,
            env=auth,
        )
        if push.exit_code != 0:
            # Redact token from any echoed URL in errors (defense in depth).
            stderr = push.stderr.replace(ctx.git_token, "***")
            return ToolResult.error(f"git push failed: {stderr}")
        return ToolResult.success(display=f"pushed to {ctx.branch}")
