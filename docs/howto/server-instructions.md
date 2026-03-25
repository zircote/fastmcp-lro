---
diataxis_type: how-to
title: How to Generate LRO Instructions for Your MCP Server
---

# How to Generate LRO Instructions for Your MCP Server

This guide shows you how to use `server_instructions()` to generate Markdown
documentation that teaches LLM consumers how to handle offloaded responses
from your MCP server.

## Prerequisites

- `fastmcp-lro` installed
- One or more `OffloadSection` objects defined
- A FastMCP server (or any MCP server that accepts an `instructions` string)

## Generate basic instructions

Call `server_instructions()` with your sections to produce a Markdown block
describing the offload format, schemas, and extraction recipes.

```python
from fastmcp_lro import LROOffloader, OffloadSection

offloader = LROOffloader(threshold=50_000)

sections = [
    OffloadSection(
        key="results",
        filename_prefix="search",
        schema={
            "id": "string",
            "title": "string",
            "score": "number",
        },
        schema_description="One search result per line.",
    ),
]

instructions = offloader.server_instructions(sections)
print(instructions)
```

This produces a Markdown document with:

- A preamble explaining that responses over 50,000 characters are offloaded
- A table describing the offloaded response fields (`offloaded`, `summary`,
  `files`, `schemas`, `jq_recipes`, `guidance`)
- JSONL format documentation (header on line 1, data on lines 2+)
- Per-section schema tables and extraction recipes
- jq extraction examples (the default tool)
- Best practices for consuming offloaded data

## Set the server name

Use `server_name` to customize the preamble. It appears in the heading and
descriptive text.

```python
instructions = offloader.server_instructions(
    sections,
    server_name="code-search",
)
# Produces: "## Large Result Offloading (LRO) -- code-search"
# And: "When tool responses from code-search exceed 50,000 characters..."
```

## Choose extraction tools

The `tools` parameter controls which extraction tool examples are included.
Supported values are `"jq"`, `"grep"`, `"python"`, and `"bash"`. Each adds
a section with ready-to-use commands.

```python
# Default: jq only
instructions = offloader.server_instructions(sections)

# jq and grep
instructions = offloader.server_instructions(sections, tools=["jq", "grep"])

# All four tools
instructions = offloader.server_instructions(
    sections,
    tools=["jq", "grep", "python", "bash"],
)
```

### What each tool section includes

**jq** -- `tail -n +2 | jq` patterns for listing, counting, filtering, projecting, and aggregating records.

**grep** -- Quick text search with `grep` and `ripgrep`, including line counting and JSON output.

**python** -- A Python snippet using `json.loads` to read, filter, and aggregate records.

**bash** -- Pure bash with `wc -l` and `while read` loops for environments without jq.

## Include multiple sections with different schemas

When you pass multiple sections, each gets its own schema table and recipe
listing in the generated instructions.

```python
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
        schema_description="One score object per evaluated checklist item.",
        jq_recipes={
            "failing_items": "tail -n +2 {file} | jq 'select(.pass == false)'",
            "scores_by_domain": (
                "tail -n +2 {file} | jq -s "
                "'group_by(.domain) | map({domain: .[0].domain, avg: (map(.score) | add / length)})'"
            ),
        },
    ),
    OffloadSection(
        key="rubrics",
        filename_prefix="assess-rubrics",
        schema={
            "item_id": "string",
            "prompt": "string",
            "scale": "string",
        },
        schema_description="Rubric packages for LLM-based evaluation.",
    ),
]

instructions = offloader.server_instructions(
    sections,
    server_name="cogitations",
    tools=["jq", "python"],
)
```

The output contains two `#### scores` and `#### rubrics` subsections, each
with its own field table. The `scores` section shows the custom jq recipes,
while `rubrics` shows the auto-generated defaults (`list_all_rubrics`,
`count_rubrics`, `first_10_rubrics`).

## Add extra guidance

Use `extra_guidance` to append server-specific instructions. This text
appears in a "Server-specific guidance" section at the end.

```python
instructions = offloader.server_instructions(
    sections,
    server_name="cogitations",
    tools=["jq"],
    extra_guidance=(
        "When an assessment is offloaded, rubric packages are NOT returned "
        "inline. Use the `cogitations_evaluate_rubric` tool to fetch them "
        "in manageable batches.\n\n"
        "Always check the `summary.scores.failing` count before reading "
        "the full scores file -- if zero, no further inspection is needed."
    ),
)
```

## Integrate with FastMCP

Pass the generated instructions to FastMCP's `instructions` parameter.
Combine your own server description with the LRO block:

```python
from fastmcp import FastMCP
from fastmcp_lro import LROOffloader, OffloadSection

offloader = LROOffloader(threshold=50_000)

sections = [
    OffloadSection(
        key="results",
        filename_prefix="search",
        schema={"id": "string", "title": "string", "score": "number"},
        schema_description="One search result per line.",
    ),
]

lro_instructions = offloader.server_instructions(
    sections,
    server_name="code-search",
    tools=["jq", "python"],
    extra_guidance="Always filter by language before reading full results.",
)

mcp = FastMCP(
    "code-search",
    instructions=(
        "Code search server. Searches across all indexed repositories.\n\n"
        + lro_instructions
    ),
)
```

## Understand what changes based on configuration

The generated instructions reflect your offloader's actual configuration:

- **Threshold**: The preamble states the exact character count (e.g.,
  "exceed 50,000 characters" or "exceed 200,000 characters").
- **TTL**: The best-practices section states the file expiration time
  (e.g., "TTL of 3,600 seconds (1h 0m)").
- **Header type**: The JSONL format section documents the configured
  `header_type` value.
- **Sections**: Each section's schema, description, and jq recipes are
  rendered from the actual `OffloadSection` objects.

```python
# Higher threshold, longer TTL
offloader = LROOffloader(threshold=200_000, ttl_seconds=14400)
instructions = offloader.server_instructions(sections, server_name="big-data")
# Preamble says "200,000 characters"
# Best practices says "TTL of 14,400 seconds (4h 0m)"
```

## Full working example

```python
from fastmcp import FastMCP
from fastmcp_lro import LROOffloader, OffloadSection, lro_offload

offloader = LROOffloader(
    threshold=50_000,
    output_dir="/tmp/audit-lro",
    ttl_seconds=3600,
)

sections = [
    OffloadSection(
        key="findings",
        filename_prefix="audit-findings",
        schema={
            "rule_id": "string",
            "severity": "string (critical|high|medium|low)",
            "file": "string -- file path",
            "line": "number",
            "message": "string",
        },
        schema_description="One security finding per line.",
        jq_recipes={
            "critical_findings": "tail -n +2 {file} | jq 'select(.severity == \"critical\")'",
            "findings_by_severity": (
                "tail -n +2 {file} | jq -s "
                "'group_by(.severity) | map({severity: .[0].severity, count: length})'"
            ),
        },
    ),
]

lro_instructions = offloader.server_instructions(
    sections,
    server_name="security-audit",
    tools=["jq", "grep"],
    extra_guidance=(
        "Always check critical findings first using the "
        "`critical_findings` jq recipe before examining lower severities."
    ),
)

mcp = FastMCP(
    "security-audit",
    instructions=(
        "Security audit server for codebase scanning.\n\n"
        + lro_instructions
    ),
)


@mcp.tool()
@lro_offload(
    sections=sections,
    inline_keys=["scan_id", "total_findings", "critical_count"],
    session_id_key="scan_id",
)
async def scan_repository(repo_path: str) -> dict:
    """Scan a repository for security issues."""
    findings = await run_scan(repo_path)
    return {
        "scan_id": "scan-abc123",
        "total_findings": len(findings),
        "critical_count": sum(1 for f in findings if f["severity"] == "critical"),
        "findings": findings,
    }
```

## See also

- [How to Define Custom Offload Sections](custom-sections.md) -- schemas, recipes, and summarizers
- [How to Configure fastmcp-lro](configuration.md) -- threshold, TTL, and directory settings
