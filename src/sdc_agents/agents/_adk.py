"""Wraps an SDC Agents toolset as a Google ADK toolset, for the deprecated agent factories.

Imported only by the factories in this package, so ADK is loaded only when one
is used. Removed in 4.10.0 with them.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool
from google.adk.tools.base_toolset import BaseToolset

from sdc_agents.common.toolset import Toolset, adk_deprecated


class _ADKToolset(BaseToolset):
    def __init__(self, toolset: Toolset):
        super().__init__()
        self._toolset = toolset

    async def get_tools(self, readonly_context=None) -> list:
        return [FunctionTool(m) for m in self._toolset.tool_methods().values()]

    async def close(self) -> None:
        await self._toolset.close()


def adk_toolset(toolset: Toolset) -> BaseToolset:
    """The toolset's tools as an ADK ``BaseToolset``."""
    return _ADKToolset(toolset)


def make_agent(factory: str, toolset: Toolset, **kwargs) -> LlmAgent:
    """An ``LlmAgent`` over the toolset, with the factory's deprecation warning."""
    adk_deprecated(f"{factory}()", stacklevel=4)
    return LlmAgent(tools=[adk_toolset(toolset)], **kwargs)
