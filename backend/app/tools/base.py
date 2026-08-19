"""Tool provider seam.

The agent loop never talks to concrete tools directly — it talks to
``ToolProvider``s. Built-in tools are one provider; an MCP-backed provider could
be added later conforming to the same protocol, without touching the agent loop.
This is the "build the seam, not the feature" requirement from the brief.

A provider exposes:
  * ``specs()``      -> list[ToolSpec]  (name + JSON-schema for the model)
  * ``invoke(...)``  -> ToolResult      (execute one call against a context)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol, runtime_checkable


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for arguments

    def to_openai_tool(self) -> dict:
        """Render in the function-calling format LiteLLM/OpenAI expect."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolResult:
    ok: bool
    # Structured payload persisted to tool_calls.output and fed back to the model.
    output: dict[str, Any] = field(default_factory=dict)
    # Short human-readable summary for the transcript / SSE display.
    display: str = ""

    @classmethod
    def success(cls, display: str = "", **output) -> "ToolResult":
        return cls(ok=True, output=output, display=display)

    @classmethod
    def error(cls, message: str, **output) -> "ToolResult":
        return cls(ok=False, output={"error": message, **output}, display=message)


# Optional recorder the agent loop injects so file-mutating tools can persist a
# proposed diff (before/after) without the tools importing the DB layer.
DiffRecorder = Callable[[str, str | None, str], Awaitable[None]]  # (path, before, after)


@dataclass
class ToolContext:
    sandbox: Any                      # app.sandbox.base.Sandbox
    workdir: str                      # POSIX workdir used for the path jail
    repo_full_name: str = ""
    branch: str = "main"
    git_token: str | None = None      # GitHub PAT, for push
    git_author_name: str = "Coding Agent"
    git_author_email: str = "agent@example.com"
    record_diff: DiffRecorder | None = None
    op_timeout: float = 120.0

    @classmethod
    def for_session(
        cls,
        *,
        sandbox: Any,
        session: Any,
        user: Any,
        git_token: str | None,
        settings: Any,
        record_diff: DiffRecorder | None = None,
    ) -> "ToolContext":
        """Wire a session + user + settings into a tool context.

        The single builder both the agent loop and the approval endpoint use, so
        the two paths can't drift in how they populate a context. Arguments are
        duck-typed (``Any``) to keep this tool-provider seam free of imports from
        the db/config layers.
        """
        return cls(
            sandbox=sandbox,
            workdir=settings.sandbox_workdir,
            repo_full_name=session.repo_full_name,
            branch=session.branch,
            git_token=git_token,
            git_author_email=user.email,
            record_diff=record_diff,
            op_timeout=settings.sandbox_op_timeout_seconds,
        )


@runtime_checkable
class ToolProvider(Protocol):
    def specs(self) -> list[ToolSpec]: ...

    async def invoke(
        self, name: str, arguments: dict[str, Any], context: ToolContext
    ) -> ToolResult: ...

    def handles(self, name: str) -> bool: ...
