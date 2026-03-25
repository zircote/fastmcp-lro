# fastmcp-lro

[![CI](https://github.com/zircote/fastmcp-lro/actions/workflows/ci.yml/badge.svg)](https://github.com/zircote/fastmcp-lro/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Coverage: 97%](https://img.shields.io/badge/coverage-97%25-brightgreen.svg)](pyproject.toml)

Large Result Offloading for MCP servers — demand-driven context management for tool-augmented language models.

When MCP tool responses exceed a configurable character threshold, the full dataset is written to JSONL files and the tool returns a compact descriptor with file paths, schemas, jq recipes, and a caller-defined summary.

Based on the [LRO specification](https://github.com/zircote/LRO).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/social-preview-dark.svg">
  <img alt="How fastmcp-lro works" src=".github/readme-infographic.svg" width="800">
</picture>

## Installation

```bash
pip install fastmcp-lro
```

## Quick Start

### Decorator (recommended for FastMCP tools)

```python
from fastmcp_lro import lro_offload, OffloadSection

@lro_offload(
    sections=[
        OffloadSection(
            key="results",
            filename_prefix="search",
            schema={"id": "string", "title": "string", "score": "number"},
        ),
    ],
    inline_keys=["query", "total_count"],
    session_id_key="request_id",
)
async def search_tool(query: str) -> dict:
    return {
        "request_id": "req-123",
        "query": query,
        "total_count": 500,
        "results": [...]  # large list
    }
```

### Explicit call

```python
from fastmcp_lro import LROOffloader, OffloadSection

offloader = LROOffloader(threshold=50000)

section = OffloadSection(
    key="results",
    filename_prefix="search",
    schema={"id": "string", "score": "number"},
)

result = offloader.offload_if_needed(
    data=large_response,
    sections=[section],
    inline_keys=["query"],
    session_id="req-123",
)
```

### Context manager

```python
from fastmcp_lro import LROContext, OffloadSection

section = OffloadSection(key="results", filename_prefix="search", schema={})

with LROContext(sections=[section], threshold=50000) as ctx:
    ctx.set_data(large_response)
offloaded = ctx.result
```

## Configuration

| Parameter | Default | Env Override | Description |
|-----------|---------|--------------|-------------|
| `threshold` | 50,000 | `{PREFIX}_THRESHOLD` | Character count threshold |
| `output_dir` | system temp | `{PREFIX}_DIR` | JSONL output directory |
| `header_type` | `"mcp_lro"` | — | JSONL header `type` field |
| `env_prefix` | `"MCP_LRO"` | — | Prefix for env overrides |
| `enabled` | `True` | `{PREFIX}_ENABLED` | Enable/disable LRO |
| `ttl_seconds` | 3,600 | — | File expiry for cleanup |

## Documentation

Full [Diataxis](https://diataxis.fr/) documentation:

| Type | Docs |
|------|------|
| Tutorials | [Getting Started](docs/tutorials/getting-started.md) · [FastMCP Integration](docs/tutorials/fastmcp-integration.md) |
| How-to | [Custom Sections](docs/howto/custom-sections.md) · [Error Handling](docs/howto/error-handling.md) · [Cleanup](docs/howto/cleanup.md) · [Configuration](docs/howto/configuration.md) · [Server Instructions](docs/howto/server-instructions.md) |
| Reference | [API](docs/reference/api.md) · [JSONL Format](docs/reference/jsonl-format.md) · [Offload Response](docs/reference/offload-response.md) · [Configuration](docs/reference/configuration.md) |
| Explanation | [Why LRO?](docs/explanation/why-lro.md) · [Architecture](docs/explanation/architecture.md) · [Security Model](docs/explanation/security-model.md) · [Interface Comparison](docs/explanation/decorator-vs-explicit-vs-context.md) |

## License

MIT
