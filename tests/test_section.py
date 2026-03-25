"""Tests for OffloadSection."""

from __future__ import annotations

import pytest

from fastmcp_lro._section import OffloadSection, _auto_jq_recipes, _default_summarize


class TestDefaultSummarize:
    def test_list(self):
        result = _default_summarize("items", [1, 2, 3])
        assert result == {"count": 3}

    def test_dict(self):
        result = _default_summarize("scores", {"a": 1, "b": 2})
        assert result == {"count": 2}

    def test_other(self):
        result = _default_summarize("x", "scalar")
        assert result == {}


class TestAutoRecipes:
    def test_generates_three_recipes(self):
        recipes = _auto_jq_recipes("items", "{items_file}")
        assert len(recipes) == 3
        assert "list_all_items" in recipes
        assert "count_items" in recipes
        assert "first_10_items" in recipes

    def test_placeholder_in_recipes(self):
        recipes = _auto_jq_recipes("data", "{data_file}")
        for cmd in recipes.values():
            assert "{data_file}" in cmd

    def test_placeholder_is_quoted(self):
        """File placeholders should be single-quoted to prevent shell injection."""
        recipes = _auto_jq_recipes("items", "{items_file}")
        for cmd in recipes.values():
            assert "'{items_file}'" in cmd


class TestOffloadSection:
    def test_get_summarize_default(self):
        s = OffloadSection(key="k", filename_prefix="p", schema={})
        fn = s.get_summarize()
        assert fn("k", [1, 2]) == {"count": 2}

    def test_get_summarize_custom(self):
        def custom(_key: str, _items: list) -> dict:
            return {"custom": True}

        s = OffloadSection(key="k", filename_prefix="p", schema={}, summarize=custom)
        assert s.get_summarize()("k", []) == {"custom": True}

    def test_get_jq_recipes_auto(self):
        s = OffloadSection(key="items", filename_prefix="p", schema={})
        recipes = s.get_jq_recipes("{items_file}")
        assert "list_all_items" in recipes

    def test_get_jq_recipes_explicit(self):
        explicit = {"my_recipe": "tail -n +2 {file} | jq '.'"}
        s = OffloadSection(key="items", filename_prefix="p", schema={}, jq_recipes=explicit)
        assert s.get_jq_recipes("{items_file}") == explicit

    def test_frozen(self):
        s = OffloadSection(key="k", filename_prefix="p", schema={})
        with pytest.raises(AttributeError):
            s.key = "other"
