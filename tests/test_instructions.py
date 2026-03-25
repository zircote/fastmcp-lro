"""Tests for LROOffloader.server_instructions()."""

from __future__ import annotations

from fastmcp_lro import LROOffloader, OffloadSection
from fastmcp_lro._section import JqRecipe


def _sections() -> list[OffloadSection]:
    return [
        OffloadSection(
            key="results",
            filename_prefix="search",
            schema={"id": "string", "title": "string", "score": "number"},
            schema_description="Search results, one per line.",
        ),
        OffloadSection(
            key="metadata",
            filename_prefix="meta",
            schema={"key": "string", "value": "string"},
        ),
    ]


class TestServerInstructions:
    def test_returns_string(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert isinstance(text, str)
        assert len(text) > 100

    def test_contains_server_name(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), server_name="my-memory-server")
        assert "my-memory-server" in text

    def test_contains_threshold(self):
        offloader = LROOffloader(threshold=75_000)
        text = offloader.server_instructions(_sections())
        assert "75,000" in text

    def test_contains_section_schemas(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert "results" in text
        assert "metadata" in text
        assert "| `id` | string |" in text
        assert "| `score` | number |" in text
        assert "Search results, one per line." in text

    def test_contains_header_type(self):
        offloader = LROOffloader(header_type="custom_lro")
        text = offloader.server_instructions(_sections())
        assert "custom_lro" in text

    def test_contains_ttl(self):
        offloader = LROOffloader(ttl_seconds=7200)
        text = offloader.server_instructions(_sections())
        assert "7,200" in text

    def test_contains_jq_by_default(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert "#### jq" in text
        assert "tail -n +2" in text
        assert "jq -s 'length'" in text

    def test_jq_only_when_specified(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), tools=["jq"])
        assert "#### jq" in text
        assert "#### grep" not in text
        assert "#### Python" not in text

    def test_multiple_tools(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), tools=["jq", "grep", "python", "bash"])
        assert "#### jq" in text
        assert "#### grep / ripgrep" in text
        assert "#### Python" in text
        assert "#### bash" in text

    def test_grep_tool(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), tools=["grep"])
        assert "grep" in text
        assert "ripgrep" in text

    def test_python_tool(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), tools=["python"])
        assert "import json" in text
        assert "next(f)" in text

    def test_bash_tool(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections(), tools=["bash"])
        assert "wc -l" in text
        assert "while IFS=" in text

    def test_extra_guidance(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(
            _sections(),
            extra_guidance="Always filter by namespace before reading.",
        )
        assert "Server-specific guidance" in text
        assert "Always filter by namespace" in text

    def test_no_extra_guidance_omits_section(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert "Server-specific guidance" not in text

    def test_best_practices_present(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert "Best practices" in text
        assert "offloaded" in text
        assert "skip line 1" in text

    def test_per_section_recipes(self):
        section = OffloadSection(
            key="items",
            filename_prefix="items",
            schema={"id": "string"},
            jq_recipes={
                "failing": JqRecipe(
                    description="Find failing items",
                    command="tail -n +2 {file} | jq 'select(.score == 0)'",
                ),
            },
        )
        offloader = LROOffloader()
        text = offloader.server_instructions([section])
        assert "**failing**" in text
        assert "Find failing items" in text
        assert "select(.score == 0)" in text

    def test_empty_sections(self):
        offloader = LROOffloader()
        text = offloader.server_instructions([])
        assert "offloaded" in text
        assert isinstance(text, str)

    def test_unknown_tool_warns(self, caplog):
        import logging

        offloader = LROOffloader()
        with caplog.at_level(logging.WARNING, logger="fastmcp_lro"):
            offloader.server_instructions(_sections(), tools=["nonexistent_tool"])
        assert "nonexistent_tool" in caplog.text

    def test_offloaded_response_fields_documented(self):
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        for field in ("offloaded", "summary", "files", "schemas", "jq_recipes", "guidance"):
            assert f"`{field}`" in text

    def test_recipe_format_documented(self):
        """Instructions should mention the structured recipe format."""
        offloader = LROOffloader()
        text = offloader.server_instructions(_sections())
        assert "{description, command}" in text


class TestInstructionsIntegration:
    """Verify instructions reflect actual offloader behavior."""

    def test_instructions_match_offloader_config(self):
        offloader = LROOffloader(
            threshold=25_000,
            header_type="atlatl_lro",
            ttl_seconds=1800,
        )
        sections = [
            OffloadSection(
                key="memories",
                filename_prefix="recall",
                schema={
                    "id": "string — UUID",
                    "title": "string",
                    "namespace": "string",
                    "content": "string — markdown",
                },
                schema_description="MIF memory objects at requested detail level.",
            ),
        ]
        text = offloader.server_instructions(
            sections,
            server_name="atlatl",
            tools=["jq", "grep"],
            extra_guidance=(
                "Always filter by namespace before reading full records.\n"
                "Use `detail: light` for browsing, `detail: full` for inspection."
            ),
        )
        assert "25,000" in text
        assert "atlatl_lro" in text
        assert "1,800 seconds" in text
        assert "atlatl" in text
        assert "memories" in text
        assert "| `id` | string — UUID |" in text
        assert "MIF memory objects" in text
        assert "#### jq" in text
        assert "#### grep" in text
        assert "filter by namespace" in text
