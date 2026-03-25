"""Tests for the @lro_offload decorator."""

from __future__ import annotations

from pathlib import Path

import pytest

from fastmcp_lro import OffloadSection, lro_offload


@pytest.fixture
def tmp_output(tmp_path: Path) -> Path:
    d = tmp_path / "lro-dec"
    d.mkdir()
    return d


@pytest.fixture
def section() -> OffloadSection:
    return OffloadSection(
        key="items",
        filename_prefix="dec-test",
        schema={"id": "string", "data": "string"},
    )


def _big_result() -> dict:
    return {
        "request_id": "req-42",
        "query": "test",
        "items": [{"id": f"i{i}", "data": "x" * 50} for i in range(20)],
    }


def _small_result() -> dict:
    return {"query": "test", "items": [{"id": "i0"}]}


# ── Async decorator ──────────────────────────────────────────────────────────


class TestAsyncDecorator:
    @pytest.mark.asyncio
    async def test_offloads_large_async_result(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            inline_keys=["query"],
            session_id_key="request_id",
            threshold=100,
            output_dir=str(tmp_output),
        )
        async def my_tool() -> dict:
            return _big_result()

        result = await my_tool()
        assert result["offloaded"] is True
        assert result["query"] == "test"
        assert "items" in result["files"]

    @pytest.mark.asyncio
    async def test_passes_through_small_result(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=999999,
            output_dir=str(tmp_output),
        )
        async def my_tool() -> dict:
            return _small_result()

        result = await my_tool()
        assert result == _small_result()

    @pytest.mark.asyncio
    async def test_non_dict_passthrough(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(sections=[section], threshold=100, output_dir=str(tmp_output))
        async def my_tool() -> str:
            return "not a dict"

        result = await my_tool()
        assert result == "not a dict"


# ── Sync decorator ───────────────────────────────────────────────────────────


class TestSyncDecorator:
    def test_offloads_large_sync_result(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            inline_keys=["query"],
            threshold=100,
            output_dir=str(tmp_output),
        )
        def my_tool() -> dict:
            return _big_result()

        result = my_tool()
        assert result["offloaded"] is True

    def test_passes_through_small_sync_result(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(sections=[section], threshold=999999, output_dir=str(tmp_output))
        def my_tool() -> dict:
            return _small_result()

        result = my_tool()
        assert result == _small_result()

    def test_sync_session_id_key(self, tmp_output: Path, section: OffloadSection):
        """Sync path with session_id_key triggers extraction."""

        @lro_offload(
            sections=[section],
            session_id_key="request_id",
            threshold=100,
            output_dir=str(tmp_output),
        )
        def my_tool() -> dict:
            return _big_result()

        result = my_tool()
        filepath = result["files"]["items"]
        assert "req-42" in filepath


# ── Decorator preserves metadata ─────────────────────────────────────────────


class TestDecoratorMetadata:
    def test_preserves_function_name(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(sections=[section], output_dir=str(tmp_output))
        def my_named_tool() -> dict:
            """My docstring."""
            return {}

        assert my_named_tool.__name__ == "my_named_tool"
        assert my_named_tool.__doc__ == "My docstring."

    @pytest.mark.asyncio
    async def test_preserves_async_function_name(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(sections=[section], output_dir=str(tmp_output))
        async def my_async_tool() -> dict:
            """Async docstring."""
            return {}

        assert my_async_tool.__name__ == "my_async_tool"
        assert my_async_tool.__doc__ == "Async docstring."


# ── Session ID extraction ────────────────────────────────────────────────────


class TestSessionIdExtraction:
    def test_session_id_from_result(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            session_id_key="request_id",
            threshold=100,
            output_dir=str(tmp_output),
        )
        async def my_tool() -> dict:
            return _big_result()

        import asyncio

        result = asyncio.get_event_loop().run_until_complete(my_tool())
        filepath = result["files"]["items"]
        assert "req-42" in filepath

    def test_no_session_id_key(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
        )
        def my_tool() -> dict:
            return _big_result()

        result = my_tool()
        filepath = result["files"]["items"]
        assert "unknown" in filepath


# ── Enabled/header_type forwarding ───────────────────────────────────────────


class TestDecoratorForwarding:
    def test_header_type_forwarded(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            header_type="custom_type",
        )
        def my_tool() -> dict:
            return _big_result()

        import json

        result = my_tool()
        with open(result["files"]["items"]) as f:
            header = json.loads(f.readline())
        assert header["type"] == "custom_type"

    def test_enabled_false_passthrough(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            enabled=False,
        )
        def my_tool() -> dict:
            return _big_result()

        result = my_tool()
        assert "offloaded" not in result
        assert result == _big_result()


# ── extra_header forwarding (#11) ────────────────────────────────────────────


class TestDecoratorExtraHeader:
    def test_extra_header_forwarded_sync(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            extra_header={"tool": "decorator-test"},
        )
        def my_tool() -> dict:
            return _big_result()

        import json

        result = my_tool()
        assert result["offloaded"] is True
        with open(result["files"]["items"]) as f:
            header = json.loads(f.readline())
        assert header["tool"] == "decorator-test"

    @pytest.mark.asyncio
    async def test_extra_header_forwarded_async(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            extra_header={"tool": "async-test"},
        )
        async def my_tool() -> dict:
            return _big_result()

        import json

        result = await my_tool()
        assert result["offloaded"] is True
        with open(result["files"]["items"]) as f:
            header = json.loads(f.readline())
        assert header["tool"] == "async-test"

    def test_no_extra_header(self, tmp_output: Path, section: OffloadSection):
        @lro_offload(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
        )
        def my_tool() -> dict:
            return _big_result()

        import json

        result = my_tool()
        with open(result["files"]["items"]) as f:
            header = json.loads(f.readline())
        # Only standard keys
        assert "tool" not in header
