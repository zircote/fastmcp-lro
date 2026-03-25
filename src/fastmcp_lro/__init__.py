"""fastmcp-lro — Large Result Offloading for MCP servers.

Demand-driven context management for tool-augmented language models.
When MCP tool responses exceed a configurable threshold, the full dataset
is written to JSONL files and the tool returns a compact descriptor with
file paths, schemas, jq recipes, and a caller-defined summary.

Usage:

    # Decorator (recommended for FastMCP tools)
    @lro_offload(sections=[...], inline_keys=[...])
    async def my_tool(...) -> dict:
        return large_response

    # Explicit call
    offloader = LROOffloader()
    result = offloader.offload_if_needed(data, sections=[...])

    # Context manager
    async with LROContext(sections=[...]) as ctx:
        ctx.set_data(large_response)
    result = ctx.result
"""

from fastmcp_lro._context import LROContext
from fastmcp_lro._decorator import lro_offload
from fastmcp_lro._offloader import LROOffloader, OffloadedResult
from fastmcp_lro._section import JqRecipe, OffloadSection

__all__ = [
    "JqRecipe",
    "LROContext",
    "LROOffloader",
    "OffloadSection",
    "OffloadedResult",
    "lro_offload",
]

__version__ = "0.1.0"
