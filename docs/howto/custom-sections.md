---
diataxis_type: how-to
title: How to Define Custom Offload Sections
---

# How to Define Custom Offload Sections

This guide shows you how to configure `OffloadSection` objects to control
exactly how each key in your response dict is offloaded to JSONL.

## Prerequisites

- `fastmcp-lro` installed
- A tool that returns a dict with one or more large data keys

## Define a section with a custom schema

The `schema` parameter is a dict mapping field names to human-readable type
descriptions. It appears in the offloaded response under `schemas` so that
consumers know what each JSONL line contains.

```python
from fastmcp_lro import OffloadSection

scores_section = OffloadSection(
    key="scores",
    filename_prefix="eval-scores",
    schema={
        "item_id": "string — unique identifier for the evaluated item",
        "domain": "string — evaluation domain (e.g. 'security', 'testing')",
        "score": "number 0.0-1.0 — normalized score",
        "pass": "boolean — whether the item meets the threshold",
    },
    schema_description="One score object per evaluated checklist item.",
)
```

## Add custom jq recipes

Provide a dict of recipe name to jq command template. Use `{file}` as the
placeholder for the actual file path. The offloader substitutes it at runtime.

```python
scores_section = OffloadSection(
    key="scores",
    filename_prefix="eval-scores",
    schema={
        "item_id": "string",
        "domain": "string",
        "score": "number 0.0-1.0",
        "pass": "boolean",
    },
    jq_recipes={
        "failing_items": "tail -n +2 {file} | jq 'select(.pass == false)'",
        "scores_by_domain": (
            "tail -n +2 {file} | jq -s "
            "'group_by(.domain) | map({domain: .[0].domain, avg: (map(.score) | add / length)})'"
        ),
        "top_10_lowest": "tail -n +2 {file} | jq -s 'sort_by(.score) | .[:10]'",
    },
)
```

When `jq_recipes` is `None` (the default), the library auto-generates three
basic recipes: `list_all_{key}`, `count_{key}`, and `first_10_{key}`.

## Add a custom summarize callback

The `summarize` parameter accepts a callable with the signature
`(key: str, items: Any) -> dict[str, Any]`. The returned dict is embedded
inline in the offloaded response under `summary.<key>`.

```python
from typing import Any


def summarize_scores(key: str, items: Any) -> dict[str, Any]:
    """Produce inline summary stats for scores."""
    if isinstance(items, list):
        total = len(items)
        passing = sum(1 for item in items if item.get("pass"))
        avg = sum(item.get("score", 0) for item in items) / total if total else 0
        return {
            "count": total,
            "passing": passing,
            "failing": total - passing,
            "average_score": round(avg, 3),
        }
    return {"count": 0}


scores_section = OffloadSection(
    key="scores",
    filename_prefix="eval-scores",
    schema={"item_id": "string", "score": "number", "pass": "boolean"},
    summarize=summarize_scores,
)
```

Without a custom `summarize`, the default summarizer returns `{"count": N}`
for both lists and dicts.

## Override the JSONL header type

Each JSONL file starts with a header line containing a `type` field. By default
it uses the offloader's `header_type` (which defaults to `"mcp_lro"`). Override
it per-section with `header_type`:

```python
rubrics_section = OffloadSection(
    key="rubrics",
    filename_prefix="eval-rubrics",
    schema={"item_id": "string", "prompt": "string", "scale": "string"},
    header_type="cogitations_rubric",
)
```

## Handle dict values with flatten_dict and item_key_field

When a section's source value is a `dict[str, dict]` rather than a list,
`flatten_dict` controls how it is serialized to JSONL.

**flatten_dict=True (default)** -- each dict entry becomes a separate JSONL
line, with the dict key injected under `item_key_field`:

```python
# Source data: {"scores": {"SEC-001": {"score": 0.8}, "SEC-002": {"score": 0.4}}}
# Produces two JSONL lines:
#   {"item_id": "SEC-001", "score": 0.8}
#   {"item_id": "SEC-002", "score": 0.4}

section = OffloadSection(
    key="scores",
    filename_prefix="scores",
    schema={"item_id": "string", "score": "number"},
    flatten_dict=True,          # default
    item_key_field="item_id",   # default
)
```

Change `item_key_field` to match your data's natural key name:

```python
section = OffloadSection(
    key="metrics",
    filename_prefix="metrics",
    schema={"metric_name": "string", "value": "number"},
    flatten_dict=True,
    item_key_field="metric_name",
)
```

**flatten_dict=False** -- the entire dict is written as a single JSONL line:

```python
# Source data: {"config": {"threshold": 50000, "enabled": true, ...}}
# Produces one JSONL line:
#   {"threshold": 50000, "enabled": true, ...}

config_section = OffloadSection(
    key="config",
    filename_prefix="config",
    schema={"threshold": "number", "enabled": "boolean"},
    flatten_dict=False,
)
```

## Complete multi-section example

Here is a tool that offloads two sections -- scores and rubrics -- each with
their own schema, summarizer, and jq recipes.

```python
from fastmcp_lro import LROOffloader, OffloadSection


def summarize_scores(key, items):
    total = len(items)
    failing = sum(1 for i in items if not i.get("pass"))
    return {"count": total, "failing": failing}


def summarize_rubrics(key, items):
    if isinstance(items, dict):
        return {"count": len(items), "domains": list({v.get("domain") for v in items.values()})}
    return {"count": len(items)}


sections = [
    OffloadSection(
        key="scores",
        filename_prefix="assess-scores",
        schema={
            "item_id": "string",
            "domain": "string",
            "score": "number 0.0-1.0",
            "pass": "boolean",
        },
        schema_description="One row per checklist item with its normalized score.",
        summarize=summarize_scores,
        jq_recipes={
            "failing_items": "tail -n +2 {file} | jq 'select(.pass == false)'",
            "by_domain": (
                "tail -n +2 {file} | jq -s "
                "'group_by(.domain) | map({domain: .[0].domain, count: length})'"
            ),
        },
    ),
    OffloadSection(
        key="rubrics",
        filename_prefix="assess-rubrics",
        schema={
            "item_id": "string",
            "domain": "string",
            "prompt": "string",
            "scale": "string",
        },
        schema_description="Rubric evaluation packages for LLM scoring.",
        summarize=summarize_rubrics,
        flatten_dict=True,
        item_key_field="item_id",
        header_type="cogitations_rubric",
    ),
]

offloader = LROOffloader(threshold=50_000)
result = offloader.offload_if_needed(
    data=large_assessment_response,
    sections=sections,
    inline_keys=["assessment_id", "project_path", "composite_score"],
    session_id="assess-abc123",
)
```

When the response exceeds 50,000 characters, the result contains:

- `offloaded: True`
- `assessment_id`, `project_path`, `composite_score` preserved inline
- `summary.scores` with `count` and `failing`
- `summary.rubrics` with `count` and `domains`
- `files.scores` and `files.rubrics` pointing to JSONL paths
- `schemas` and `jq_recipes` for both sections

## See also

- [How to Configure fastmcp-lro](configuration.md) -- threshold and directory settings
- [How to Generate LRO Instructions for Your MCP Server](server-instructions.md) -- exposing sections to LLM consumers
