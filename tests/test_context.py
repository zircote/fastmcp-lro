"""Tests for the LROContext context manager."""

from __future__ import annotations

from pathlib import Path

import pytest

from fastmcp_lro import LROContext, OffloadSection


@pytest.fixture
def tmp_output(tmp_path: Path) -> Path:
    d = tmp_path / "lro-ctx"
    d.mkdir()
    return d


@pytest.fixture
def section() -> OffloadSection:
    return OffloadSection(
        key="results",
        filename_prefix="ctx-test",
        schema={"id": "string"},
    )


def _big_data() -> dict:
    return {"results": [{"id": f"r{i}", "val": "x" * 50} for i in range(20)]}


def _small_data() -> dict:
    return {"results": [{"id": "r0"}]}


# ── Sync context manager ─────────────────────────────────────────────────────


class TestSyncContext:
    def test_offloads_on_exit(self, tmp_output: Path, section: OffloadSection):
        with LROContext(sections=[section], threshold=100, output_dir=str(tmp_output)) as ctx:
            ctx.set_data(_big_data())
        assert ctx.result["offloaded"] is True
        assert "results" in ctx.result["files"]

    def test_passthrough_under_threshold(self, tmp_output: Path, section: OffloadSection):
        with LROContext(sections=[section], threshold=999999, output_dir=str(tmp_output)) as ctx:
            ctx.set_data(_small_data())
        assert ctx.result == _small_data()

    def test_raises_if_no_data_set(self, tmp_output: Path, section: OffloadSection):
        with (
            pytest.raises(RuntimeError, match="set_data"),
            LROContext(sections=[section], threshold=100, output_dir=str(tmp_output)),
        ):
            pass

    def test_raises_if_result_accessed_before_exit(self, tmp_output: Path, section: OffloadSection):
        ctx = LROContext(sections=[section], output_dir=str(tmp_output))
        with pytest.raises(RuntimeError, match="not been exited"):
            _ = ctx.result

    def test_no_finalize_on_exception(self, tmp_output: Path, section: OffloadSection):
        ctx = LROContext(sections=[section], threshold=100, output_dir=str(tmp_output))
        with pytest.raises(ValueError), ctx:
            ctx.set_data(_big_data())
            raise ValueError("oops")
        with pytest.raises(RuntimeError, match="not been exited"):
            _ = ctx.result


# ── Async context manager ────────────────────────────────────────────────────


class TestAsyncContext:
    @pytest.mark.asyncio
    async def test_offloads_on_async_exit(self, tmp_output: Path, section: OffloadSection):
        async with LROContext(sections=[section], threshold=100, output_dir=str(tmp_output)) as ctx:
            ctx.set_data(_big_data())
        assert ctx.result["offloaded"] is True

    @pytest.mark.asyncio
    async def test_passthrough_async(self, tmp_output: Path, section: OffloadSection):
        async with LROContext(
            sections=[section], threshold=999999, output_dir=str(tmp_output)
        ) as ctx:
            ctx.set_data(_small_data())
        assert ctx.result == _small_data()

    @pytest.mark.asyncio
    async def test_no_finalize_on_async_exception(self, tmp_output: Path, section: OffloadSection):
        ctx = LROContext(sections=[section], threshold=100, output_dir=str(tmp_output))
        with pytest.raises(ValueError):
            async with ctx:
                ctx.set_data(_big_data())
                raise ValueError("async oops")
        with pytest.raises(RuntimeError, match="not been exited"):
            _ = ctx.result


# ── Options forwarding ───────────────────────────────────────────────────────


class TestContextOptions:
    def test_session_id(self, tmp_output: Path, section: OffloadSection):
        with LROContext(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            session_id="my-session",
        ) as ctx:
            ctx.set_data(_big_data())
        filepath = ctx.result["files"]["results"]
        assert "my-session" in filepath

    def test_inline_keys(self, tmp_output: Path, section: OffloadSection):
        data = {**_big_data(), "meta": {"version": "1.0"}}
        with LROContext(
            sections=[section],
            inline_keys=["meta"],
            threshold=100,
            output_dir=str(tmp_output),
        ) as ctx:
            ctx.set_data(data)
        assert ctx.result["meta"] == {"version": "1.0"}

    def test_header_type_forwarded(self, tmp_output: Path, section: OffloadSection):
        import json

        with LROContext(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            header_type="custom",
        ) as ctx:
            ctx.set_data(_big_data())
        with open(ctx.result["files"]["results"]) as f:
            header = json.loads(f.readline())
        assert header["type"] == "custom"

    def test_enabled_false(self, tmp_output: Path, section: OffloadSection):
        with LROContext(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            enabled=False,
        ) as ctx:
            ctx.set_data(_big_data())
        assert ctx.result == _big_data()

    def test_extra_header_forwarded(self, tmp_output: Path, section: OffloadSection):
        import json

        with LROContext(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
            extra_header={"tool": "context-test"},
        ) as ctx:
            ctx.set_data(_big_data())
        with open(ctx.result["files"]["results"]) as f:
            header = json.loads(f.readline())
        assert header["tool"] == "context-test"

    def test_extra_header_none(self, tmp_output: Path, section: OffloadSection):
        import json

        with LROContext(
            sections=[section],
            threshold=100,
            output_dir=str(tmp_output),
        ) as ctx:
            ctx.set_data(_big_data())
        with open(ctx.result["files"]["results"]) as f:
            header = json.loads(f.readline())
        assert "tool" not in header
