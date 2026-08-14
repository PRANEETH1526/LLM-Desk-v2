"""Built-in tools the agent invokes against the sandbox.

Seven plain function-calling tools: read_file, write_file, list_dir, run_shell,
git_diff, git_commit, git_push. Every file path is jailed to the session workdir
before touching the sandbox (defense in depth). File-mutating tools record a
proposed diff via the injected recorder so the approval flow can commit later —
they never commit on their own.
"""

from __future__ import annotations

import shlex
from typing import Any

from app.logging import get_logger
from app.sandbox.base import SandboxError, SandboxTimeout
from app.security.paths import PathEscapeError, relative_to_workdir
from app.tools.base import ToolContext, ToolResult, ToolSpec

log = get_logger("tools")

_MAX_FILE_BYTES = 512 * 1024  # cap read/write payloads fed to the model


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
                description="Stage all changes and create a commit (approval-gated).",
                parameters={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string", "description": "Commit message"}
                    },
                    "required": ["message"],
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
        message = args["message"]
        # Configure identity locally for this repo.
        await ctx.sandbox.run(
            f"git config user.name {shlex.quote(ctx.git_author_name)}", timeout=ctx.op_timeout
        )
        await ctx.sandbox.run(
            f"git config user.email {shlex.quote(ctx.git_author_email)}", timeout=ctx.op_timeout
        )
        await ctx.sandbox.run("git add -A", timeout=ctx.op_timeout)
        commit = await ctx.sandbox.run(
            f"git commit -m {shlex.quote(message)}", timeout=ctx.op_timeout
        )
        if commit.exit_code != 0:
            return ToolResult.error(
                f"git commit failed: {commit.stderr or commit.stdout}",
                stdout=commit.stdout,
                stderr=commit.stderr,
            )
        sha = await ctx.sandbox.run("git rev-parse HEAD", timeout=ctx.op_timeout)
        commit_sha = sha.stdout.strip()
        return ToolResult.success(
            display=f"committed {commit_sha[:8]}",
            commit_sha=commit_sha,
        )

    async def _tool_git_push(self, args, ctx: ToolContext) -> ToolResult:
        if not ctx.git_token:
            return ToolResult.error("No GitHub token available for push")
        from app.services import github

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
