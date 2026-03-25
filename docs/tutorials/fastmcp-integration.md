---
title: "Integrating LRO into a FastMCP Server"
diataxis_type: tutorial
---

# Integrating LRO into a FastMCP Server

In this tutorial you will build a FastMCP server with a tool that returns
large datasets, then add fastmcp-lro so that oversized responses are
automatically offloaded to JSONL files. You will also use
`server_instructions()` to generate LRO guidance that gets embedded in the
server's instructions field, teaching LLM clients how to handle offloaded
responses.

## Prerequisites

- Completion of [Getting Started with fastmcp-lro](getting-started.md)
- Python 3.10 or later
- `jq` installed for inspecting JSONL output

## What you will build

An MCP server called `inventory-server` with a single tool,
`search_inventory`, that returns product records. When the result set is
large, the response is offloaded to JSONL and the tool returns a compact
descriptor. The server's instructions field includes auto-generated LRO
documentation so that any LLM client connecting to the server knows how to
extract data from offloaded files.

## Step 1 -- Create a basic FastMCP server

Start with a minimal FastMCP server that has one tool returning inventory
data. Create a file called `inventory_server.py`:

```python
# inventory_server.py  --  Step 1
from fastmcp import FastMCP

mcp = FastMCP(
    "inventory-server",
    instructions="Inventory management server. Use search_inventory to find products.",
)


@mcp.tool()
async def search_inventory(query: str, limit: int = 100) -> dict:
    """Search the product inventory.

    Args:
        query: Search term to match against product names.
        limit: Maximum number of results to return (default 100).
    """
    products = [
        {
            "sku": f"SKU-{i:06d}",
            "name": f"Widget {query.title()} Model {i}",
            "category": ["electronics", "hardware", "accessories"][i % 3],
            "price": round(9.99 + i * 0.5, 2),
            "stock": 100 - (i % 50),
            "description": f"High-quality {query} product variant {i}. " * 4,
        }
        for i in range(limit)
    ]
    return {
        "request_id": f"inv-{query[:8]}-001",
        "query": query,
        "total_count": len(products),
        "products": products,
    }


if __name__ == "__main__":
    mcp.run()
```

Test it locally:

```bash
pip install fastmcp
python inventory_server.py
```

The server starts and accepts MCP connections. Press `Ctrl+C` to stop it.

At this point, calling `search_inventory(query="sensor", limit=1000)` would
return roughly 200,000 characters of JSON inline -- far more than an LLM
context window should absorb.

## Step 2 -- Add fastmcp-lro as a dependency

Install the package if you have not already:

```bash
pip install fastmcp-lro
```

If you use a `pyproject.toml`, add it to your dependencies:

```toml
[project]
dependencies = [
    "fastmcp>=2.0",
    "fastmcp-lro>=0.1.0",
]
```

## Step 3 -- Define OffloadSections for the tool response

Each key in the response that may contain large data gets its own
`OffloadSection`. The `products` key is the obvious candidate.

Add the section definition above the tool function:

```python
# inventory_server.py  --  Step 3 (top of file)
from fastmcp import FastMCP
from fastmcp_lro import OffloadSection

mcp = FastMCP(
    "inventory-server",
    instructions="Inventory management server. Use search_inventory to find products.",
)

PRODUCTS_SECTION = OffloadSection(
    key="products",
    filename_prefix="inv-products",
    schema={
        "sku": "string",
        "name": "string",
        "category": "string",
        "price": "number",
        "stock": "integer",
        "description": "string",
    },
    schema_description="One product record per line. Line 1 is header metadata; lines 2+ are product objects.",
    jq_recipes={
        "list_all_products": "tail -n +2 '{products_file}' | jq '.'",
        "count_products": "tail -n +2 '{products_file}' | jq -s 'length'",
        "low_stock": "tail -n +2 '{products_file}' | jq 'select(.stock < 10)'",
        "by_category": "tail -n +2 '{products_file}' | jq -s 'group_by(.category) | map({category: .[0].category, count: length})'",
        "price_range": "tail -n +2 '{products_file}' | jq -s '[.[].price] | {min: min, max: max, avg: (add / length)}'",
    },
)
```

Key decisions in this section definition:

- **`schema`** documents the fields in each JSONL data line. LLM clients use
  this to understand the file format without reading it.
- **`jq_recipes`** provides custom extraction commands. When omitted, the
  library auto-generates basic recipes (`list_all`, `count`, `first_10`).
  Here you provide domain-specific recipes for low-stock filtering and
  category grouping.
- **`filename_prefix`** controls the JSONL filename. The final name includes
  the session ID, timestamp, and a random suffix.

## Step 4 -- Apply @lro_offload to the tool function

Import the decorator and wrap the tool. The `inline_keys` argument keeps
`query` and `total_count` in the compact response so the LLM always sees
them, even when the full product list is offloaded.

```python
# inventory_server.py  --  Step 4 (complete file)
from fastmcp import FastMCP
from fastmcp_lro import lro_offload, OffloadSection

mcp = FastMCP(
    "inventory-server",
    instructions="Inventory management server. Use search_inventory to find products.",
)

PRODUCTS_SECTION = OffloadSection(
    key="products",
    filename_prefix="inv-products",
    schema={
        "sku": "string",
        "name": "string",
        "category": "string",
        "price": "number",
        "stock": "integer",
        "description": "string",
    },
    schema_description="One product record per line. Line 1 is header metadata; lines 2+ are product objects.",
    jq_recipes={
        "list_all_products": "tail -n +2 '{products_file}' | jq '.'",
        "count_products": "tail -n +2 '{products_file}' | jq -s 'length'",
        "low_stock": "tail -n +2 '{products_file}' | jq 'select(.stock < 10)'",
        "by_category": "tail -n +2 '{products_file}' | jq -s 'group_by(.category) | map({category: .[0].category, count: length})'",
        "price_range": "tail -n +2 '{products_file}' | jq -s '[.[].price] | {min: min, max: max, avg: (add / length)}'",
    },
)


@mcp.tool()
@lro_offload(
    sections=[PRODUCTS_SECTION],
    inline_keys=["query", "total_count"],
    session_id_key="request_id",
    threshold=50000,
    output_dir="/tmp/inventory-lro",
)
async def search_inventory(query: str, limit: int = 100) -> dict:
    """Search the product inventory.

    Args:
        query: Search term to match against product names.
        limit: Maximum number of results to return (default 100).
    """
    products = [
        {
            "sku": f"SKU-{i:06d}",
            "name": f"Widget {query.title()} Model {i}",
            "category": ["electronics", "hardware", "accessories"][i % 3],
            "price": round(9.99 + i * 0.5, 2),
            "stock": 100 - (i % 50),
            "description": f"High-quality {query} product variant {i}. " * 4,
        }
        for i in range(limit)
    ]
    return {
        "request_id": f"inv-{query[:8]}-001",
        "query": query,
        "total_count": len(products),
        "products": products,
    }


if __name__ == "__main__":
    mcp.run()
```

Note the decorator stacking order: `@mcp.tool()` is outermost, `@lro_offload`
is innermost. This means FastMCP registers the function, and the LRO wrapper
intercepts the return value before it reaches the MCP transport.

The `threshold=50000` and `output_dir` arguments are optional. Without them,
the library uses its defaults (50,000 characters, system temp directory).
You can also override them at runtime with environment variables:

```bash
export MCP_LRO_THRESHOLD=100000
export MCP_LRO_DIR=/var/data/lro
```

## Step 5 -- Add server_instructions() to the MCP server

The `server_instructions()` method generates a Markdown block that describes
the LRO behavior, JSONL format, per-section schemas, and extraction commands.
Append it to the server's `instructions` field so that any LLM client
connecting to the server automatically learns how to handle offloaded
responses.

Here is the complete server with instructions amended:

```python
# inventory_server.py  --  Step 5 (final version)
from fastmcp import FastMCP
from fastmcp_lro import LROOffloader, lro_offload, OffloadSection

# -- Section definitions --------------------------------------------------

PRODUCTS_SECTION = OffloadSection(
    key="products",
    filename_prefix="inv-products",
    schema={
        "sku": "string",
        "name": "string",
        "category": "string",
        "price": "number",
        "stock": "integer",
        "description": "string",
    },
    schema_description="One product record per line. Line 1 is header metadata; lines 2+ are product objects.",
    jq_recipes={
        "list_all_products": "tail -n +2 '{products_file}' | jq '.'",
        "count_products": "tail -n +2 '{products_file}' | jq -s 'length'",
        "low_stock": "tail -n +2 '{products_file}' | jq 'select(.stock < 10)'",
        "by_category": "tail -n +2 '{products_file}' | jq -s 'group_by(.category) | map({category: .[0].category, count: length})'",
        "price_range": "tail -n +2 '{products_file}' | jq -s '[.[].price] | {min: min, max: max, avg: (add / length)}'",
    },
)

ALL_SECTIONS = [PRODUCTS_SECTION]

# -- Offloader instance (shared for decorator + instructions) --------------

offloader = LROOffloader(
    threshold=50000,
    output_dir="/tmp/inventory-lro",
    ttl_seconds=3600,
)

# -- Generate LRO instructions --------------------------------------------

lro_instructions = offloader.server_instructions(
    ALL_SECTIONS,
    server_name="inventory-server",
    tools=["jq", "grep", "python"],
    extra_guidance=(
        "For inventory analysis, filter by category first to reduce data volume. "
        "Use the `low_stock` recipe to find products needing replenishment."
    ),
)

# -- FastMCP server --------------------------------------------------------

mcp = FastMCP(
    "inventory-server",
    instructions=(
        "Inventory management server. Use search_inventory to find products.\n\n"
        + lro_instructions
    ),
)


@mcp.tool()
@lro_offload(
    sections=ALL_SECTIONS,
    inline_keys=["query", "total_count"],
    session_id_key="request_id",
    threshold=50000,
    output_dir="/tmp/inventory-lro",
)
async def search_inventory(query: str, limit: int = 100) -> dict:
    """Search the product inventory.

    Args:
        query: Search term to match against product names.
        limit: Maximum number of results to return (default 100).
    """
    products = [
        {
            "sku": f"SKU-{i:06d}",
            "name": f"Widget {query.title()} Model {i}",
            "category": ["electronics", "hardware", "accessories"][i % 3],
            "price": round(9.99 + i * 0.5, 2),
            "stock": 100 - (i % 50),
            "description": f"High-quality {query} product variant {i}. " * 4,
        }
        for i in range(limit)
    ]
    return {
        "request_id": f"inv-{query[:8]}-001",
        "query": query,
        "total_count": len(products),
        "products": products,
    }


if __name__ == "__main__":
    mcp.run()
```

The pattern is:

1. Create a shared `LROOffloader` instance with your configuration.
2. Call `offloader.server_instructions()` with your sections, server name,
   and the extraction tools your clients have access to.
3. Concatenate the returned string into the FastMCP `instructions` parameter.

The `tools` argument controls which extraction examples appear in the
instructions. The supported values are `"jq"`, `"grep"`, `"python"`, and
`"bash"`. Each generates a block of ready-to-use commands.

To see what the generated instructions look like, add this temporarily:

```python
print(lro_instructions)
```

The output includes sections for detecting offloaded responses, the JSONL
file format, per-section schemas with field tables, extraction recipes, and
best practices. When an LLM client reads these instructions, it knows exactly
how to handle an offloaded response without any prior knowledge of LRO.

## Step 6 -- Test the complete server

You can test the server without a full MCP client by calling the tool
function directly. Create a test script called `test_inventory.py`:

```python
# test_inventory.py
import asyncio
import json


async def main():
    # Import the decorated tool from the server module
    from inventory_server import search_inventory

    # Small request -- should return inline (under threshold)
    small = await search_inventory(query="sensor", limit=10)
    print("=== Small request (10 products) ===")
    print(f"Offloaded: {small.get('offloaded', False)}")
    print(f"Keys: {list(small.keys())}")
    print(f"Product count: {len(small.get('products', []))}")
    print()

    # Large request -- should trigger offloading
    large = await search_inventory(query="sensor", limit=1000)
    print("=== Large request (1000 products) ===")
    print(f"Offloaded: {large.get('offloaded', False)}")
    print(f"Keys: {list(large.keys())}")
    print()

    if large.get("offloaded"):
        print(f"Query (inline): {large['query']}")
        print(f"Total count (inline): {large['total_count']}")
        print(f"Summary: {json.dumps(large['summary'], indent=2)}")
        print()

        # Show the file path
        products_file = large["files"]["products"]
        print(f"JSONL file: {products_file}")
        print()

        # Show available jq recipes
        print("Available jq recipes:")
        for name, cmd in large["jq_recipes"].items():
            print(f"  {name}: {cmd}")
        print()

        # Show the guidance text
        print(f"Guidance:\n{large['guidance']}")


asyncio.run(main())
```

Run it:

```bash
python test_inventory.py
```

Expected output:

```
=== Small request (10 products) ===
Offloaded: False
Keys: ['request_id', 'query', 'total_count', 'products']
Product count: 10

=== Large request (1000 products) ===
Offloaded: True
Keys: ['offloaded', 'query', 'total_count', 'summary', 'files', 'schemas', 'jq_recipes', 'guidance']

Query (inline): sensor
Total count (inline): 1000
Summary: {
  "products": {
    "count": 1000
  }
}

JSONL file: /tmp/inventory-lro/inv-products-inv-sensor-001-20260325T140000Z-a1b2c3d4.jsonl

Available jq recipes:
  list_all_products: tail -n +2 '{products_file}' | jq '.'
  count_products: tail -n +2 '{products_file}' | jq -s 'length'
  low_stock: tail -n +2 '{products_file}' | jq 'select(.stock < 10)'
  by_category: tail -n +2 '{products_file}' | jq -s 'group_by(.category) | map({category: .[0].category, count: length})'
  price_range: tail -n +2 '{products_file}' | jq -s '[.[].price] | {min: min, max: max, avg: (add / length)}'

Guidance:
Results offloaded to JSONL (1 section(s): products).
...
```

Now extract data from the JSONL file using the recipes. Replace the path
with the one from your output:

```bash
FILE="/tmp/inventory-lro/inv-products-inv-sensor-001-20260325T140000Z-a1b2c3d4.jsonl"

# Count products
tail -n +2 "$FILE" | jq -s 'length'

# Find low-stock items
tail -n +2 "$FILE" | jq 'select(.stock < 10)'

# Category breakdown
tail -n +2 "$FILE" | jq -s 'group_by(.category) | map({category: .[0].category, count: length})'

# Price statistics
tail -n +2 "$FILE" | jq -s '[.[].price] | {min: min, max: max, avg: (add / length)}'
```

## Step 7 -- Configure with environment variables

Every parameter can be overridden at runtime without changing code. The
environment variable names use the `env_prefix` (default `MCP_LRO`):

| Variable | Effect |
|----------|--------|
| `MCP_LRO_THRESHOLD` | Override the character threshold |
| `MCP_LRO_DIR` | Override the output directory |
| `MCP_LRO_ENABLED` | Set to `false` or `0` to disable offloading entirely |

For example, to disable LRO during development:

```bash
MCP_LRO_ENABLED=false python test_inventory.py
```

The large request now returns the full inline response, identical to the
behavior before adding fastmcp-lro.

To use a custom prefix (useful when running multiple MCP servers in the same
process), set `env_prefix` in both the decorator and the offloader:

```python
offloader = LROOffloader(env_prefix="INVENTORY_LRO")

@lro_offload(sections=ALL_SECTIONS, env_prefix="INVENTORY_LRO")
async def search_inventory(...):
    ...
```

Then control it with `INVENTORY_LRO_THRESHOLD`, `INVENTORY_LRO_DIR`, etc.

## Step 8 -- Clean up expired files

Offloaded JSONL files accumulate over time. Use `cleanup()` to remove files
older than the configured TTL. You can call this on a schedule, on server
startup, or as a separate maintenance task.

```python
from fastmcp_lro import LROOffloader

offloader = LROOffloader(output_dir="/tmp/inventory-lro", ttl_seconds=3600)

# Remove files older than TTL (1 hour)
deleted = offloader.cleanup()
print(f"Removed {len(deleted)} expired file(s)")

# Or override TTL for this run (e.g., clean everything older than 5 minutes)
deleted = offloader.cleanup(max_age_seconds=300)
```

## Complete server listing

Here is the final `inventory_server.py` in one block, ready to copy and run:

```python
#!/usr/bin/env python3
"""Inventory MCP server with Large Result Offloading."""

from fastmcp import FastMCP
from fastmcp_lro import LROOffloader, lro_offload, OffloadSection

# ---------------------------------------------------------------------------
# Section definitions
# ---------------------------------------------------------------------------

PRODUCTS_SECTION = OffloadSection(
    key="products",
    filename_prefix="inv-products",
    schema={
        "sku": "string",
        "name": "string",
        "category": "string",
        "price": "number",
        "stock": "integer",
        "description": "string",
    },
    schema_description=(
        "One product record per line. "
        "Line 1 is header metadata; lines 2+ are product objects."
    ),
    jq_recipes={
        "list_all_products": "tail -n +2 '{products_file}' | jq '.'",
        "count_products": "tail -n +2 '{products_file}' | jq -s 'length'",
        "low_stock": "tail -n +2 '{products_file}' | jq 'select(.stock < 10)'",
        "by_category": (
            "tail -n +2 '{products_file}' | jq -s "
            "'group_by(.category) | map({category: .[0].category, count: length})'"
        ),
        "price_range": (
            "tail -n +2 '{products_file}' | jq -s "
            "'[.[].price] | {min: min, max: max, avg: (add / length)}'"
        ),
    },
)

ALL_SECTIONS = [PRODUCTS_SECTION]

# ---------------------------------------------------------------------------
# Shared offloader (used for decorator config + instruction generation)
# ---------------------------------------------------------------------------

offloader = LROOffloader(
    threshold=50000,
    output_dir="/tmp/inventory-lro",
    ttl_seconds=3600,
)

# ---------------------------------------------------------------------------
# Generate LRO instructions for the MCP server
# ---------------------------------------------------------------------------

lro_instructions = offloader.server_instructions(
    ALL_SECTIONS,
    server_name="inventory-server",
    tools=["jq", "grep", "python"],
    extra_guidance=(
        "For inventory analysis, filter by category first to reduce data volume. "
        "Use the `low_stock` recipe to find products needing replenishment."
    ),
)

# ---------------------------------------------------------------------------
# FastMCP server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "inventory-server",
    instructions=(
        "Inventory management server. Use search_inventory to find products.\n\n"
        + lro_instructions
    ),
)


@mcp.tool()
@lro_offload(
    sections=ALL_SECTIONS,
    inline_keys=["query", "total_count"],
    session_id_key="request_id",
    threshold=50000,
    output_dir="/tmp/inventory-lro",
)
async def search_inventory(query: str, limit: int = 100) -> dict:
    """Search the product inventory.

    Args:
        query: Search term to match against product names.
        limit: Maximum number of results to return (default 100).
    """
    products = [
        {
            "sku": f"SKU-{i:06d}",
            "name": f"Widget {query.title()} Model {i}",
            "category": ["electronics", "hardware", "accessories"][i % 3],
            "price": round(9.99 + i * 0.5, 2),
            "stock": 100 - (i % 50),
            "description": f"High-quality {query} product variant {i}. " * 4,
        }
        for i in range(limit)
    ]
    return {
        "request_id": f"inv-{query[:8]}-001",
        "query": query,
        "total_count": len(products),
        "products": products,
    }


if __name__ == "__main__":
    # Optional: clean up expired files on startup
    deleted = offloader.cleanup()
    if deleted:
        print(f"Cleaned up {len(deleted)} expired LRO file(s)")

    mcp.run()
```

## What you learned

1. **Decorator stacking** -- `@mcp.tool()` goes outermost; `@lro_offload`
   wraps the return value before it reaches the MCP transport.
2. **server_instructions()** generates a complete Markdown description of the
   LRO behavior, JSONL format, schemas, and extraction recipes. Append it to
   the FastMCP `instructions` parameter so LLM clients learn the protocol
   automatically.
3. **Inline keys** survive offloading. Use them for metadata the LLM always
   needs (query terms, counts, status codes).
4. **Custom jq_recipes** give domain-specific extraction commands. When
   omitted, the library auto-generates basic recipes.
5. **Environment variables** override threshold, output directory, and
   enabled state without code changes. Use a custom `env_prefix` when running
   multiple MCP servers.
6. **cleanup()** removes expired JSONL files. Call it on startup, on a
   schedule, or as a maintenance task.

## Next steps

- [Getting Started with fastmcp-lro](getting-started.md) -- if you skipped
  the basics, start here.
- [Configuration Reference](../reference/) -- full parameter documentation
  for `LROOffloader`, `OffloadSection`, `@lro_offload`, and `LROContext`.
- [How LRO Works](../explanation/) -- background on why inline pagination
  fails and how file-based offloading solves it.
