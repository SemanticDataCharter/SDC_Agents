"""The base class every SDC Agents toolset derives from.

A toolset is a class of async methods, each one tool, with its own
credentials and its own audit log. ``TOOLS`` names the methods it serves,
in order. The MCP server (``sdc-agents serve <toolset>``) reads the tool
schemas from the toolset's manifest and calls these methods; nothing here
depends on an agent framework.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional, Sequence


class Toolset:
    """A purpose-scoped set of tools: async methods named in ``TOOLS``."""

    #: The method names this toolset serves, in the order they are listed.
    TOOLS: tuple[str, ...] = ()

    def __init__(self, *, tool_filter: Optional[Sequence[str]] = None):
        # ``tool_filter`` limits the tools served to the names given.
        self.tool_filter = list(tool_filter) if tool_filter is not None else None

    def tool_methods(self) -> dict[str, Callable[..., Awaitable[Any]]]:
        """The tools this instance serves, by name, after ``tool_filter``."""
        names = self.tool_filter
        return {n: getattr(self, n) for n in self.TOOLS if names is None or n in names}

    async def close(self) -> None:
        """Release what the toolset holds (HTTP clients, connections)."""
