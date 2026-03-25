"""Context manager interface for LRO."""

from __future__ import annotations

from typing import Any

from fastmcp_lro._offloader import LROOffloader
from fastmcp_lro._section import OffloadSection


class LROContext:
    """Context manager that offloads data on exit.

    Usage::

        ctx = LROContext(sections=[...], inline_keys=["query"])
        with ctx:
            ctx.set_data(large_response)
        offloaded = ctx.result

    Also works as an async context manager::

        async with LROContext(sections=[...]) as ctx:
            ctx.set_data(large_response)
        offloaded = ctx.result
    """

    def __init__(
        self,
        sections: list[OffloadSection],
        inline_keys: list[str] | None = None,
        session_id: str | None = None,
        threshold: int | None = None,
        output_dir: str | None = None,
        header_type: str | None = None,
        enabled: bool | None = None,
        env_prefix: str = "MCP_LRO",
        extra_header: dict[str, Any] | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {"env_prefix": env_prefix}
        if threshold is not None:
            kwargs["threshold"] = threshold
        if output_dir is not None:
            kwargs["output_dir"] = output_dir
        if header_type is not None:
            kwargs["header_type"] = header_type
        if enabled is not None:
            kwargs["enabled"] = enabled

        self._offloader = LROOffloader(**kwargs)
        self._sections = sections
        self._inline_keys = inline_keys
        self._session_id = session_id
        self._extra_header = extra_header
        self._data: dict[str, Any] | None = None
        self._result: dict[str, Any] | None = None

    def set_data(self, data: dict[str, Any]) -> None:
        """Set the data to be offloaded on context exit."""
        self._data = data

    @property
    def result(self) -> dict[str, Any]:
        """The (possibly offloaded) result. Available after context exit."""
        if self._result is None:
            raise RuntimeError("LROContext has not been exited yet")
        return self._result

    def _finalize(self) -> None:
        if self._data is None:
            raise RuntimeError("set_data() was not called before exiting LROContext")
        self._result = self._offloader.offload_if_needed(
            self._data,
            sections=self._sections,
            inline_keys=self._inline_keys,
            session_id=self._session_id,
            extra_header=self._extra_header,
        )

    def __enter__(self) -> LROContext:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is None:
            self._finalize()

    async def __aenter__(self) -> LROContext:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is None:
            self._finalize()
