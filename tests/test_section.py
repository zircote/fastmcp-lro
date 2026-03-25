"""Tests for OffloadSection and JqRecipe."""

from __future__ import annotations

import pytest

from fastmcp_lro._section import JqRecipe, OffloadSection, _auto_jq_recipes, _default_summarize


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


class TestJqRecipe:
    def test_frozen(self):
        recipe = JqRecipe(description="List all", command="jq '.'")
        with pytest.raises(AttributeError):
            recipe.description = "other"

    def test_fields(self):
        recipe = JqRecipe(description="Count items", command="jq -s 'length'")
        assert recipe.description == "Count items"
        assert recipe.command == "jq -s 'length'"

    def test_equality(self):
        r1 = JqRecipe(description="d", command="c")
        r2 = JqRecipe(description="d", command="c")
        assert r1 == r2

    def test_hashable(self):
        """Frozen dataclass should be hashable."""
        recipe = JqRecipe(description="d", command="c")
        assert hash(recipe) is not None


class TestAutoRecipes:
    def test_generates_ten_recipes(self):
        recipes = _auto_jq_recipes("items", "{items_file}")
        assert len(recipes) == 10

    def test_recipe_names(self):
        recipes = _auto_jq_recipes("items", "{items_file}")
        expected_names = {
            "list_all_items",
            "count_items",
            "first_10_items",
            "last_10_items",
            "filter_by_field_items",
            "unique_values_items",
            "group_by_items",
            "sort_by_items",
            "field_projection_items",
            "summary_stats_items",
        }
        assert set(recipes.keys()) == expected_names

    def test_returns_jqrecipe_instances(self):
        recipes = _auto_jq_recipes("data", "{data_file}")
        for recipe in recipes.values():
            assert isinstance(recipe, JqRecipe)
            assert recipe.description
            assert recipe.command

    def test_placeholder_in_recipes(self):
        recipes = _auto_jq_recipes("data", "{data_file}")
        for recipe in recipes.values():
            assert "{data_file}" in recipe.command

    def test_placeholder_is_quoted(self):
        """File placeholders should be single-quoted to prevent shell injection."""
        recipes = _auto_jq_recipes("items", "{items_file}")
        for recipe in recipes.values():
            assert "'{items_file}'" in recipe.command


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
        assert isinstance(recipes["list_all_items"], JqRecipe)

    def test_get_jq_recipes_explicit(self):
        explicit = {
            "my_recipe": JqRecipe(
                description="Custom recipe",
                command="tail -n +2 {file} | jq '.'",
            ),
        }
        s = OffloadSection(key="items", filename_prefix="p", schema={}, jq_recipes=explicit)
        assert s.get_jq_recipes("{items_file}") == explicit

    def test_frozen(self):
        s = OffloadSection(key="k", filename_prefix="p", schema={})
        with pytest.raises(AttributeError):
            s.key = "other"

    def test_extra_header_default_none(self):
        s = OffloadSection(key="k", filename_prefix="p", schema={})
        assert s.extra_header is None

    def test_extra_header_set(self):
        s = OffloadSection(key="k", filename_prefix="p", schema={}, extra_header={"tool": "test"})
        assert s.extra_header == {"tool": "test"}
