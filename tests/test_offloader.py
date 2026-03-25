"""Tests for LROOffloader core functionality."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from fastmcp_lro import LROOffloader, OffloadedResult, OffloadSection
from fastmcp_lro._section import JqRecipe

# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture
def tmp_output(tmp_path: Path) -> Path:
    d = tmp_path / "lro-out"
    d.mkdir()
    return d


@pytest.fixture
def offloader(tmp_output: Path) -> LROOffloader:
    return LROOffloader(threshold=100, output_dir=tmp_output)


@pytest.fixture
def big_data() -> dict:
    """Data that exceeds 100 chars when serialized."""
    return {
        "meta": {"id": "test-session", "version": "1.0"},
        "results": [
            {"item_id": f"ITEM-{i:03d}", "score": i / 10, "evidence": [f"ev-{i}"]}
            for i in range(20)
        ],
    }


@pytest.fixture
def small_data() -> dict:
    return {"results": [{"id": "a"}]}


@pytest.fixture
def results_section() -> OffloadSection:
    return OffloadSection(
        key="results",
        filename_prefix="test-results",
        schema={
            "item_id": "string",
            "score": "number",
            "evidence": "array of strings",
        },
    )


# ── Threshold ────────────────────────────────────────────────────────────────


class TestThreshold:
    def test_returns_data_unchanged_when_under_threshold(
        self, offloader: LROOffloader, small_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(small_data, sections=[results_section])
        assert result == small_data
        assert "offloaded" not in result

    def test_offloads_when_over_threshold(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(
            big_data,
            sections=[results_section],
            inline_keys=["meta"],
        )
        assert result["offloaded"] is True
        assert "results" in result["files"]

    def test_exact_threshold_boundary(self, tmp_output: Path, results_section: OffloadSection):
        """Data exactly at threshold should NOT be offloaded (uses <=)."""
        data = {"results": [{"id": "x"}]}
        size = LROOffloader.estimate_size(data)
        offloader = LROOffloader(threshold=size, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[results_section])
        assert "offloaded" not in result

    def test_one_over_threshold(self, tmp_output: Path, results_section: OffloadSection):
        data = {"results": [{"id": "x"}]}
        size = LROOffloader.estimate_size(data)
        offloader = LROOffloader(threshold=size - 1, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[results_section])
        assert result["offloaded"] is True

    def test_env_threshold_override(
        self,
        tmp_output: Path,
        big_data: dict,
        results_section: OffloadSection,
    ):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output, env_prefix="TEST_LRO")
        os.environ["TEST_LRO_THRESHOLD"] = "999999"
        try:
            result = offloader.offload_if_needed(big_data, sections=[results_section])
            assert "offloaded" not in result
        finally:
            del os.environ["TEST_LRO_THRESHOLD"]

    def test_env_threshold_invalid_falls_back_with_warning(self, tmp_output: Path):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output, env_prefix="TEST_LRO")
        os.environ["TEST_LRO_THRESHOLD"] = "not-a-number"
        try:
            assert offloader.threshold == 100
        finally:
            del os.environ["TEST_LRO_THRESHOLD"]

    def test_env_dir_override(self, tmp_path: Path):
        custom = tmp_path / "custom-lro"
        offloader = LROOffloader(env_prefix="TEST_LRO")
        os.environ["TEST_LRO_DIR"] = str(custom)
        try:
            assert offloader.output_dir == custom.resolve()
            assert custom.exists()
        finally:
            del os.environ["TEST_LRO_DIR"]

    def test_default_temp_dir_fallback(self):
        """When no output_dir and no env var, uses system temp."""
        offloader = LROOffloader(env_prefix="NOENV_LRO")
        d = offloader.output_dir
        assert d.exists()
        assert "mcp-lro" in str(d)


# ── Enabled flag (#8) ────────────────────────────────────────────────────────


class TestEnabled:
    def test_disabled_passes_through(
        self,
        tmp_output: Path,
        big_data: dict,
        results_section: OffloadSection,
    ):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output, enabled=False)
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        assert result == big_data

    def test_env_disabled(self, tmp_output: Path, big_data: dict, results_section: OffloadSection):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output, env_prefix="TEST_LRO")
        os.environ["TEST_LRO_ENABLED"] = "false"
        try:
            result = offloader.offload_if_needed(big_data, sections=[results_section])
            assert result == big_data
        finally:
            del os.environ["TEST_LRO_ENABLED"]

    def test_env_enabled_values(self, tmp_output: Path):
        offloader = LROOffloader(output_dir=tmp_output, env_prefix="TEST_LRO")
        for val in ("false", "0", "no", "off", "False", "OFF"):
            os.environ["TEST_LRO_ENABLED"] = val
            assert not offloader.enabled, f"Expected disabled for {val!r}"
        for val in ("true", "1", "yes", "on"):
            os.environ["TEST_LRO_ENABLED"] = val
            assert offloader.enabled, f"Expected enabled for {val!r}"
        del os.environ["TEST_LRO_ENABLED"]


# ── Security: path traversal (#1) ───────────────────────────────────────────


class TestSecurity:
    def test_session_id_sanitized(
        self,
        offloader: LROOffloader,
        big_data: dict,
        results_section: OffloadSection,
    ):
        result = offloader.offload_if_needed(
            big_data, sections=[results_section], session_id="../../etc/evil"
        )
        filepath = result["files"]["results"]
        assert ".." not in Path(filepath).name
        assert "/" not in Path(filepath).name.replace(str(offloader.output_dir), "")

    def test_filename_prefix_sanitized(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(
            key="results",
            filename_prefix="../../../tmp/evil",
            schema={},
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section])
        filepath = result["files"]["results"]
        assert Path(filepath).parent == tmp_output

    def test_symlink_rejected(self, tmp_path: Path):
        target = tmp_path / "real-dir"
        target.mkdir()
        link = tmp_path / "symlinked"
        link.symlink_to(target)
        offloader = LROOffloader(output_dir=link)
        # Reset cached dir
        offloader._resolved_output_dir = None
        with pytest.raises(OSError, match="symlink"):
            _ = offloader.output_dir

    def test_filename_collision_prevented(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """Two rapid calls should produce different filenames."""
        r1 = offloader.offload_if_needed(big_data, sections=[results_section], session_id="s1")
        # Reset cached dir so second call works
        r2 = offloader.offload_if_needed(big_data, sections=[results_section], session_id="s1")
        assert r1["files"]["results"] != r2["files"]["results"]


# ── JSONL Format ─────────────────────────────────────────────────────────────


class TestJSONLFormat:
    def test_jsonl_header_line(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(
            big_data, sections=[results_section], session_id="sess-1"
        )
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["type"] == "mcp_lro"
        assert header["content"] == "results"
        assert header["session_id"] == "sess-1"
        assert header["count"] == 20
        assert "created_at" in header
        assert "estimated_tokens" in header

    def test_jsonl_data_lines(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        filepath = result["files"]["results"]
        with open(filepath) as f:
            lines = f.readlines()
        assert len(lines) == 21
        for line in lines[1:]:
            obj = json.loads(line)
            assert "item_id" in obj
            assert "score" in obj

    def test_jsonl_utf8_encoding(self, tmp_output: Path):
        data = {
            "results": [
                {"id": "1", "title": "日本語テスト"},
                {"id": "2", "title": "émojis 🎉"},
            ]
        }
        section = OffloadSection(key="results", filename_prefix="utf8", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        filepath = result["files"]["results"]
        with open(filepath, encoding="utf-8") as f:
            lines = f.readlines()
        item = json.loads(lines[1])
        assert item["title"] == "日本語テスト"

    def test_custom_header_type(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(
            key="results",
            filename_prefix="test",
            schema={},
            header_type="my_custom_type",
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section])
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["type"] == "my_custom_type"

    def test_offloader_default_header_type(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(key="results", filename_prefix="test", schema={})
        offloader = LROOffloader(
            threshold=100, output_dir=tmp_output, header_type="cogitations_lro"
        )
        result = offloader.offload_if_needed(big_data, sections=[section])
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["type"] == "cogitations_lro"


# ── Dict flattening ──────────────────────────────────────────────────────────


class TestDictFlattening:
    def test_dict_items_flattened(self, tmp_output: Path):
        data = {
            "scores": {
                "SEC-001": {"score": 1.0, "evidence": ["ok"]},
                "SEC-002": {"score": 0.0, "evidence": ["fail"]},
            }
        }
        section = OffloadSection(
            key="scores",
            filename_prefix="scores",
            schema={"item_id": "string", "score": "number"},
            item_key_field="item_id",
        )
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        filepath = result["files"]["scores"]
        with open(filepath) as f:
            lines = f.readlines()
        assert len(lines) == 3
        first_item = json.loads(lines[1])
        assert first_item["item_id"] == "SEC-001"
        assert first_item["score"] == 1.0
        second_item = json.loads(lines[2])
        assert second_item["item_id"] == "SEC-002"

    def test_dict_non_dict_values(self, tmp_output: Path):
        data = {"tags": {"alpha": "first", "beta": "second"}}
        section = OffloadSection(key="tags", filename_prefix="tags", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        filepath = result["files"]["tags"]
        with open(filepath) as f:
            lines = f.readlines()
        first_item = json.loads(lines[1])
        assert first_item["item_id"] == "alpha"
        assert first_item["value"] == "first"

    def test_flatten_dict_false(self, tmp_output: Path):
        """flatten_dict=False wraps dict as single JSONL line."""
        data = {"config": {"key1": "val1", "key2": "val2"}}
        section = OffloadSection(key="config", filename_prefix="cfg", schema={}, flatten_dict=False)
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        filepath = result["files"]["config"]
        with open(filepath) as f:
            lines = f.readlines()
        assert len(lines) == 2  # header + 1 dict line
        item = json.loads(lines[1])
        assert item == {"key1": "val1", "key2": "val2"}

    def test_scalar_value(self, tmp_output: Path):
        """Scalar section value wrapped as {value: ...}."""
        data = {"count": 42}
        section = OffloadSection(key="count", filename_prefix="cnt", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        filepath = result["files"]["count"]
        with open(filepath) as f:
            lines = f.readlines()
        item = json.loads(lines[1])
        assert item == {"value": 42}


# ── Inline keys ──────────────────────────────────────────────────────────────


class TestInlineKeys:
    def test_inline_keys_preserved(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(
            big_data, sections=[results_section], inline_keys=["meta"]
        )
        assert result["meta"] == big_data["meta"]

    def test_missing_inline_keys_ignored(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(
            big_data, sections=[results_section], inline_keys=["nonexistent"]
        )
        assert "nonexistent" not in result


# ── Schemas, recipes, and guidance ───────────────────────────────────────────


class TestSchemasRecipesGuidance:
    def test_schemas_in_response(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        assert "results" in result["schemas"]
        schema = result["schemas"]["results"]
        assert "line_schema" in schema
        assert schema["line_schema"]["item_id"] == "string"

    def test_auto_generated_recipes_structured(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """Auto-generated recipes are serialized as {description, command} dicts."""
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        recipes = result["jq_recipes"]
        assert "list_all_results" in recipes
        assert "count_results" in recipes
        # Structured format
        recipe = recipes["list_all_results"]
        assert "description" in recipe
        assert "command" in recipe
        assert "{results_file}" in recipe["command"]

    def test_auto_generated_recipes_count(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """Auto-generated recipes should produce 10 recipes."""
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        recipes = result["jq_recipes"]
        assert len(recipes) == 10

    def test_custom_recipes_structured(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(
            key="results",
            filename_prefix="test",
            schema={},
            jq_recipes={
                "failing": JqRecipe(
                    description="Find failing items",
                    command="tail -n +2 {file} | jq 'select(.score == 0)'",
                ),
            },
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section])
        recipe = result["jq_recipes"]["failing"]
        assert recipe["description"] == "Find failing items"
        assert recipe["command"] == "tail -n +2 {file} | jq 'select(.score == 0)'"

    def test_guidance_field_present(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        assert "guidance" in result
        assert "offloaded to JSONL" in result["guidance"]
        assert "results" in result["guidance"]


# ── Summary ──────────────────────────────────────────────────────────────────


class TestSummary:
    def test_default_summary(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        assert result["summary"]["results"]["count"] == 20

    def test_custom_summarizer(self, tmp_output: Path, big_data: dict):
        def my_summarize(key: str, items: list) -> dict:
            return {"total": len(items), "max_score": max(i["score"] for i in items)}

        section = OffloadSection(
            key="results",
            filename_prefix="test",
            schema={},
            summarize=my_summarize,
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section])
        assert result["summary"]["results"]["total"] == 20
        assert result["summary"]["results"]["max_score"] == 1.9


# ── Multiple sections ────────────────────────────────────────────────────────


class TestMultipleSections:
    def test_two_sections(self, tmp_output: Path):
        data = {
            "scores": [{"id": f"s{i}", "val": i} for i in range(15)],
            "rubrics": [{"id": f"r{i}", "text": f"rubric {i}"} for i in range(10)],
            "meta": {"session": "abc"},
        }
        sections = [
            OffloadSection(key="scores", filename_prefix="scores", schema={"id": "string"}),
            OffloadSection(key="rubrics", filename_prefix="rubrics", schema={"id": "string"}),
        ]
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=sections, inline_keys=["meta"])
        assert result["offloaded"] is True
        assert "scores" in result["files"]
        assert "rubrics" in result["files"]
        assert result["meta"] == {"session": "abc"}
        assert result["summary"]["scores"]["count"] == 15
        assert result["summary"]["rubrics"]["count"] == 10


# ── Empty / None sections ───────────────────────────────────────────────────


class TestEmptySections:
    def test_missing_key_skipped(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(key="nonexistent_key", filename_prefix="empty", schema={})
        results_section = OffloadSection(key="results", filename_prefix="test", schema={})
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section, results_section])
        assert "nonexistent_key" not in result["files"]
        assert "results" in result["files"]

    def test_none_value_skipped(self, tmp_output: Path):
        """Section key present but value is None — should be skipped."""
        data = {"results": None, "other": [{"id": "1"}] * 20}
        s1 = OffloadSection(key="results", filename_prefix="r", schema={})
        s2 = OffloadSection(key="other", filename_prefix="o", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[s1, s2])
        assert "results" not in result.get("files", {})

    def test_empty_list_still_offloaded(self, tmp_output: Path):
        """Empty list is a valid result — section should be offloaded with count=0."""
        data = {"results": [], "padding": "x" * 200}
        section = OffloadSection(key="results", filename_prefix="r", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section], inline_keys=["padding"])
        assert "results" in result["files"]
        assert result["summary"]["results"]["count"] == 0


# ── Error handling (#4, #5) ──────────────────────────────────────────────────


class TestErrorHandling:
    def test_estimate_size_non_serializable(self):
        """estimate_size handles non-serializable data via default=str."""
        data = {"dt": datetime(2026, 1, 1, tzinfo=timezone.utc), "s": {1, 2, 3}}
        size = LROOffloader.estimate_size(data)
        assert size > 0

    def test_write_failure_falls_back_inline(
        self,
        tmp_output: Path,
        big_data: dict,
        results_section: OffloadSection,
    ):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        with patch("builtins.open", side_effect=OSError("disk full")):
            result = offloader.offload_if_needed(big_data, sections=[results_section])
        assert "lro_warning" in result
        assert "disk full" in result["lro_warning"]
        assert result["results"] == big_data["results"]

    def test_non_serializable_items_fall_back(self, tmp_output: Path):
        data = {"items": [{"id": 1, "val": datetime(2026, 1, 1)}]}
        section = OffloadSection(key="items", filename_prefix="bad", schema={})
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        result = offloader.offload_if_needed(data, sections=[section])
        assert "lro_warning" in result

    def test_output_dir_error_falls_back(self, big_data: dict, results_section: OffloadSection):
        offloader = LROOffloader(threshold=100, output_dir="/nonexistent/root/path")
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        # Should return data inline since output_dir creation fails
        assert result == big_data or "lro_warning" in result


# ── Cleanup (#7) ─────────────────────────────────────────────────────────────


class TestCleanup:
    def test_cleanup_deletes_old_files(self, tmp_output: Path):
        old_file = tmp_output / "old-test.jsonl"
        old_file.write_text("{}\n")
        # Set mtime to 2 hours ago
        import time

        old_mtime = time.time() - 7200
        os.utime(old_file, (old_mtime, old_mtime))

        offloader = LROOffloader(output_dir=tmp_output, ttl_seconds=3600)
        deleted = offloader.cleanup()
        assert old_file in deleted
        assert not old_file.exists()

    def test_cleanup_keeps_fresh_files(self, tmp_output: Path):
        fresh_file = tmp_output / "fresh-test.jsonl"
        fresh_file.write_text("{}\n")

        offloader = LROOffloader(output_dir=tmp_output, ttl_seconds=3600)
        deleted = offloader.cleanup()
        assert fresh_file not in deleted
        assert fresh_file.exists()

    def test_cleanup_custom_max_age(self, tmp_output: Path):
        f = tmp_output / "test.jsonl"
        f.write_text("{}\n")
        offloader = LROOffloader(output_dir=tmp_output)
        deleted = offloader.cleanup(max_age_seconds=0)
        assert f in deleted


# ── estimate_size ────────────────────────────────────────────────────────────


class TestEstimateSize:
    def test_estimate_matches_json(self):
        data = {"key": [1, 2, 3], "nested": {"a": "b"}}
        expected = len(json.dumps(data, separators=(",", ":")))
        assert LROOffloader.estimate_size(data) == expected

    def test_empty_dict(self):
        assert LROOffloader.estimate_size({}) == 2

    def test_large_list(self):
        data = list(range(1000))
        size = LROOffloader.estimate_size(data)
        assert size > 3000


# ── OffloadedResult tracking (#10) ───────────────────────────────────────────


class TestOffloadedResult:
    def test_offloaded_result_frozen(self):
        r = OffloadedResult(
            path=Path("/tmp/test.jsonl"),
            header={"type": "mcp_lro"},
            ttl_seconds=3600,
            created_at=datetime.now(timezone.utc),
        )
        with pytest.raises(AttributeError):
            r.path = Path("/other")

    def test_last_offload_results_empty_initially(self, tmp_output: Path):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        assert offloader.last_offload_results == []

    def test_last_offload_results_populated(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        offloader.offload_if_needed(big_data, sections=[results_section])
        results = offloader.last_offload_results
        assert len(results) == 1
        r = results[0]
        assert isinstance(r, OffloadedResult)
        assert r.path.exists()
        assert r.header["type"] == "mcp_lro"
        assert r.header["content"] == "results"
        assert r.ttl_seconds == 3600
        assert isinstance(r.created_at, datetime)

    def test_last_offload_results_multiple_sections(self, tmp_output: Path):
        data = {
            "scores": [{"id": f"s{i}"} for i in range(15)],
            "rubrics": [{"id": f"r{i}"} for i in range(10)],
        }
        sections = [
            OffloadSection(key="scores", filename_prefix="scores", schema={}),
            OffloadSection(key="rubrics", filename_prefix="rubrics", schema={}),
        ]
        offloader = LROOffloader(threshold=10, output_dir=tmp_output)
        offloader.offload_if_needed(data, sections=sections)
        results = offloader.last_offload_results
        assert len(results) == 2
        keys = {r.header["content"] for r in results}
        assert keys == {"scores", "rubrics"}

    def test_last_offload_results_cleared_on_under_threshold(
        self, tmp_output: Path, big_data: dict, results_section: OffloadSection
    ):
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        offloader.offload_if_needed(big_data, sections=[results_section])
        assert len(offloader.last_offload_results) == 1
        # Under threshold call clears results
        offloader.offload_if_needed({"results": [{"id": "a"}]}, sections=[results_section])
        assert offloader.last_offload_results == []

    def test_last_offload_results_is_copy(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """Returned list should be a copy, not the internal list."""
        offloader.offload_if_needed(big_data, sections=[results_section])
        results1 = offloader.last_offload_results
        results2 = offloader.last_offload_results
        assert results1 == results2
        assert results1 is not results2


# ── extra_header (#11) ───────────────────────────────────────────────────────


class TestExtraHeader:
    def test_extra_header_in_jsonl(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        result = offloader.offload_if_needed(
            big_data,
            sections=[results_section],
            extra_header={"tool_name": "test-tool", "version": "1.0"},
        )
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["tool_name"] == "test-tool"
        assert header["version"] == "1.0"

    def test_extra_header_cannot_override_standard(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """extra_header should not be able to override standard fields."""
        result = offloader.offload_if_needed(
            big_data,
            sections=[results_section],
            extra_header={"type": "hacked", "content": "evil"},
        )
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["type"] == "mcp_lro"
        assert header["content"] == "results"

    def test_section_extra_header(self, tmp_output: Path, big_data: dict):
        section = OffloadSection(
            key="results",
            filename_prefix="test",
            schema={},
            extra_header={"section_tag": "from-section"},
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(big_data, sections=[section])
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["section_tag"] == "from-section"

    def test_call_extra_header_overrides_section(self, tmp_output: Path, big_data: dict):
        """Call-level extra_header takes precedence over section-level for same key."""
        section = OffloadSection(
            key="results",
            filename_prefix="test",
            schema={},
            extra_header={"tag": "section-value", "section_only": "yes"},
        )
        offloader = LROOffloader(threshold=100, output_dir=tmp_output)
        result = offloader.offload_if_needed(
            big_data,
            sections=[section],
            extra_header={"tag": "call-value"},
        )
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        assert header["tag"] == "call-value"
        assert header["section_only"] == "yes"

    def test_no_extra_header(
        self, offloader: LROOffloader, big_data: dict, results_section: OffloadSection
    ):
        """Without extra_header, standard header fields only."""
        result = offloader.offload_if_needed(big_data, sections=[results_section])
        filepath = result["files"]["results"]
        with open(filepath) as f:
            header = json.loads(f.readline())
        expected_keys = {"type", "content", "session_id", "count", "estimated_tokens", "created_at"}
        assert set(header.keys()) == expected_keys
