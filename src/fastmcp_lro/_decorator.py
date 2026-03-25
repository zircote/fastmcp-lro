"""Decorator for automatic LRO wrapping of FastMCP tool functions."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Callable
from typing import Any

from fastmcp_lro._offloader import LROOffloader
from fastmcp_lro._section import OffloadSection


def lro_offload(
    sections: list[OffloadSection],
    inline_keys: list[str] | None = None,
    session_id_key: str | None = None,
    threshold: int | None = None,
    output_dir: str | None = None,
    header_type: str | None = None,
    enabled: bool | None = None,
    env_prefix: str = "MCP_LRO",
    extra_header: dict[str, Any] | None = None,
) -> Callable:
    """Decorator that wraps an MCP tool's return value with LRO.

    If the tool's return dict exceeds the threshold, sections are offloaded
    to JSONL and a compact descriptor is returned instead.

    Parameters
    ----------
    sections:
        ``OffloadSection`` descriptors for keys to offload.
    inline_keys:
        Keys to keep inline in the offload response.
    session_id_key:
        Key in the returned dict to use as ``session_id`` in filenames.
        If ``None``, defaults to ``"unknown"``.
    threshold:
        Override the default threshold (50,000 chars).
    output_dir:
        Override the default output directory.
    header_type:
        Override the default JSONL header type.
    env_prefix:
        Prefix for environment variable overrides.
    extra_header:
        Additional fields to merge into every JSONL header dict.

    Example
    -------
    ::

        @lro_offload(
            sections=[
                OffloadSection(
                    key="results",
                    filename_prefix="search",
                    schema={"id": "string", "title": "string", "score": "number"},
                ),
            ],
            inline_keys=["query", "total_count"],
            session_id_key="request_id",
        )
        async def search_tool(query: str) -> dict:
            return {"query": query, "total_count": 500, "results": [...]}
    """
    offloader_kwargs: dict[str, Any] = {"env_prefix": env_prefix}
    if threshold is not None:
        offloader_kwargs["threshold"] = threshold
    if output_dir is not None:
        offloader_kwargs["output_dir"] = output_dir
    if header_type is not None:
        offloader_kwargs["header_type"] = header_type
    if enabled is not None:
        offloader_kwargs["enabled"] = enabled

    offloader = LROOffloader(**offloader_kwargs)

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> dict:
            result = await fn(*args, **kwargs)
            if not isinstance(result, dict):
                return result
            sid = result.get(session_id_key) if session_id_key else None
            return offloader.offload_if_needed(
                result,
                sections=sections,
                inline_keys=inline_keys,
                session_id=sid,
                extra_header=extra_header,
            )

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> dict:
            result = fn(*args, **kwargs)
            if not isinstance(result, dict):
                return result
            sid = result.get(session_id_key) if session_id_key else None
            return offloader.offload_if_needed(
                result,
                sections=sections,
                inline_keys=inline_keys,
                session_id=sid,
                extra_header=extra_header,
            )

        if asyncio.iscoroutinefunction(fn):
            return async_wrapper
        return sync_wrapper

    return decorator
