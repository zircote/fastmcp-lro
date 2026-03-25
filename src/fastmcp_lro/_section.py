"""OffloadSection — declares how a data key should be offloaded to JSONL."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


def _default_summarize(key: str, items: Any) -> dict[str, Any]:
    """Default summarizer: count for lists, key count for dicts."""
    if isinstance(items, list):
        return {"count": len(items)}
    if isinstance(items, dict):
        return {"count": len(items)}
    return {}


def _auto_jq_recipes(key: str, file_placeholder: str) -> dict[str, str]:
    """Generate basic jq recipes for a list-of-objects section."""
    f = f"'{file_placeholder}'"
    return {
        f"list_all_{key}": f"tail -n +2 {f} | jq '.'",
        f"count_{key}": f"tail -n +2 {f} | jq -s 'length'",
        f"first_10_{key}": f"tail -n +2 {f} | head -10 | jq '.'",
    }


@dataclass(frozen=True)
class OffloadSection:
    """Declares how a key in the response dict maps to a JSONL file.

    Parameters
    ----------
    key:
        The key in the source data dict whose value will be offloaded.
        The value must be a ``list[dict]`` or ``dict[str, dict]``.
    filename_prefix:
        Prefix for the JSONL filename (e.g. ``"assess-det"``).
        The final filename is ``{prefix}-{session_id}-{timestamp}-{rand}.jsonl``.
    schema:
        JSON schema describing each data line in the JSONL file.
        Used in the ``schemas`` field of the offload response.
    schema_description:
        Human-readable description of this section's JSONL format.
        Defaults to a generic message.
    jq_recipes:
        Mapping of recipe name to jq command template.
        Templates use ``{file}`` as placeholder for the actual path.
        If ``None``, basic recipes are auto-generated.
    summarize:
        Callable ``(key, items) -> dict`` that produces inline summary
        fields for this section. If ``None``, a default count-based
        summarizer is used.
    header_type:
        Override the ``type`` field in the JSONL header line.
        If ``None``, uses the offloader's default (``"mcp_lro"``).
    flatten_dict:
        When the source value is a ``dict[str, dict]``, each entry is
        written as a JSONL line with the dict key injected under
        ``item_key_field``. Defaults to ``True``.
    item_key_field:
        When ``flatten_dict`` is ``True``, the dict key is written
        into each JSONL line under this field name. Defaults to
        ``"item_id"``.
    """

    key: str
    filename_prefix: str
    schema: dict[str, Any]
    schema_description: str = "Line 1 is header metadata. Lines 2+ are data objects."
    jq_recipes: dict[str, str] | None = None
    summarize: Callable[[str, Any], dict[str, Any]] | None = None
    header_type: str | None = None
    flatten_dict: bool = True
    item_key_field: str = "item_id"

    def get_summarize(self) -> Callable[[str, Any], dict[str, Any]]:
        """Return the summarizer, falling back to default."""
        return self.summarize or _default_summarize

    def get_jq_recipes(self, file_placeholder: str) -> dict[str, str]:
        """Return jq recipes, auto-generating if none provided."""
        if self.jq_recipes is not None:
            return self.jq_recipes
        return _auto_jq_recipes(self.key, file_placeholder)
