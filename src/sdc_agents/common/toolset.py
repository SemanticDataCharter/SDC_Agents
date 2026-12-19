"""The base class every SDC Agents toolset derives from.

A toolset is a class of async methods, each one tool, with its own
credentials and its own audit log. ``TOOLS`` names the methods it serves,
in order. The MCP server (``sdc-agents serve <toolset>``) reads the tool
schemas from the toolset's manifest and calls these methods; nothing here
depends on an agent framework.

Until 4.10.0, code that builds Google ADK agents from the toolsets keeps
working: when ADK is installed, ``Toolset`` derives from ADK's ``BaseToolset``,
so ``LlmAgent(tools=[CatalogToolset(config=config)])`` is accepted, and
``get_tools()`` returns ``FunctionTool`` instances. Both are deprecated and go
in 4.10.0 with the agent factories. Without ADK, ``Toolset`` is a plain class
and the MCP servers do not need it.
"""

from __future__ import annotations

import warnings
from typing import Any, Awaitable, Callable, Optional, Sequence

try:  # Deprecated: removed in 4.10.0 with the dependency on Google ADK.
    from google.adk.tools.base_toolset import BaseToolset as _Base
except Exception:  # absent or broken: the MCP servers need nothing from ADK
    _Base = object  # type: ignore[assignment,misc]

SERVE_OVER_MCP = (
    "Serve the toolset over MCP (sdc-agents serve <toolset>) and drive it from any MCP client; "
    "ADK users can connect with ADK's own MCP client."
)
DISCOVER_WITH_YOUR_MODEL = (
    "Component discovery is work your own model can do with the catalog and assembly servers."
)


def adk_deprecated(what: str, stacklevel: int = 3, instead: str = SERVE_OVER_MCP) -> None:
    """Warn that an ADK path is deprecated and will be removed in 4.10.0."""
    message = f"{what} is deprecated and will be removed in sdc-agents 4.10.0. {instead}"
    warnings.warn(message, DeprecationWarning, stacklevel=stacklevel)


class Toolset(_Base):
    """A purpose-scoped set of tools: async methods named in ``TOOLS``."""

    #: The method names this toolset serves, in the order they are listed.
    TOOLS: tuple[str, ...] = ()

    def __init__(self, *, tool_filter: Optional[Sequence[str]] = None, **adk_kwargs: Any):
        # ``tool_filter`` limits the tools served to the names given. With ADK
        # installed, it and ADK's other BaseToolset arguments go to ADK as well.
        if _Base is not object:
            super().__init__(tool_filter=tool_filter, **adk_kwargs)
        names = tool_filter if isinstance(tool_filter, (list, tuple, set, frozenset)) else None
        self.tool_filter = list(names) if names is not None else tool_filter

    def tool_methods(self) -> dict[str, Callable[..., Awaitable[Any]]]:
        """The tools this instance serves, by name, after a list ``tool_filter``."""
        names = self.tool_filter if isinstance(self.tool_filter, list) else None
        return {n: getattr(self, n) for n in self.TOOLS if names is None or n in names}

    async def get_tools(self, readonly_context: Any = None) -> list:
        """Deprecated: the tools as Google ADK ``FunctionTool`` instances."""
        adk_deprecated("Toolset.get_tools()")
        from google.adk.tools import FunctionTool

        tools = [FunctionTool(m) for m in self.tool_methods().values()]
        if readonly_context is not None and callable(self.tool_filter):
            tools = [t for t in tools if self._is_tool_selected(t, readonly_context)]
        return tools

    async def close(self) -> None:
        """Release what the toolset holds (HTTP clients, connections)."""
