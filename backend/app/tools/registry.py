"""Tool registry: merges one or more ToolProviders into a single dispatch table.

The agent loop holds a registry, asks it for the model-facing tool schemas, and
routes each tool call to the owning provider. Adding an MCP-backed provider later
is a one-line registration here — the agent loop is untouched.
"""

from __future__ import annotations

from app.tools.base import ToolContext, ToolProvider, ToolResult, ToolSpec
from app.tools.builtin import BuiltinToolProvider


class ToolRegistry:
    def __init__(self, providers: list[ToolProvider] | None = None):
        self._providers: list[ToolProvider] = list(providers) if providers else []

    def register(self, provider: ToolProvider) -> None:
        self._providers.append(provider)

    def specs(self, *, only: set[str] | None = None) -> list[ToolSpec]:
        specs: list[ToolSpec] = []
        for provider in self._providers:
            for spec in provider.specs():
                if only is None or spec.name in only:
                    specs.append(spec)
        return specs

    def openai_tools(self, *, only: set[str] | None = None) -> list[dict]:
        return [s.to_openai_tool() for s in self.specs(only=only)]

    async def invoke(
        self, name: str, arguments: dict, context: ToolContext
    ) -> ToolResult:
        for provider in self._providers:
            if provider.handles(name):
                return await provider.invoke(name, arguments, context)
        return ToolResult.error(f"No provider handles tool: {name}")


def default_registry() -> ToolRegistry:
    return ToolRegistry([BuiltinToolProvider()])
