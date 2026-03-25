---
diataxis_type: how-to
title: How to Handle LRO Errors Gracefully
---

# How to Handle LRO Errors Gracefully

This guide explains what happens when offloading fails and how to detect
and respond to errors in your code.

## Prerequisites

- `fastmcp-lro` installed
- Familiarity with `LROOffloader.offload_if_needed()`

## Understand the error model

fastmcp-lro follows a "never crash, always return data" policy (LRO-023).
When offloading fails, the library falls back to returning your original data
inline rather than raising an exception. This keeps your MCP tool functional
even when the filesystem is unavailable.

There are three failure scenarios, each handled differently.

## Scenario 1: Disk full or permission denied (write failure)

When the JSONL write fails due to an `OSError` (disk full, permission denied,
read-only filesystem) or a `TypeError` (non-serializable data that survives
`estimate_size` but fails on actual write), the offloader:

1. Logs the error at `ERROR` level.
2. Removes any partially written file.
3. Returns the original data dict with an extra `lro_warning` key.

The returned dict looks like:

```python
{**original_data, "lro_warning": "Offload failed: [Errno 28] No space left on device"}
```

### Check for lro_warning in your response handler

```python
from fastmcp_lro import LROOffloader, OffloadSection

offloader = LROOffloader(threshold=50_000)
sections = [
    OffloadSection(
        key="results",
        filename_prefix="search",
        schema={"id": "string", "title": "string"},
    ),
]

result = offloader.offload_if_needed(data, sections=sections)

if "lro_warning" in result:
    # Offloading failed -- data is inline but oversized.
    # Log the warning, alert monitoring, or adjust behavior.
    print(f"LRO degraded: {result['lro_warning']}")

if result.get("offloaded"):
    # Normal offload path -- data is in JSONL files.
    print(f"Files: {result['files']}")
else:
    # Data returned inline (either under threshold or offload failed).
    print(f"Inline keys: {list(result.keys())}")
```

### Detect this in an MCP client

If you consume LRO-enabled tools from an LLM or MCP client, check for
`lro_warning` in the response:

```python
response = await session.call_tool("my_tool", arguments={...})
data = response.content[0].text  # parse as JSON

if "lro_warning" in data:
    # The full data is present inline but may be very large.
    # Consider truncating or summarizing before putting it in context.
    pass
```

## Scenario 2: Non-serializable data

The `estimate_size` method uses `json.dumps(data, default=str)` as a fallback
when standard serialization fails. This means size estimation succeeds even
for objects like `datetime`, `Path`, or custom classes -- they are coerced to
strings for the size check.

However, the actual JSONL write uses strict `json.dumps` without `default=str`.
If non-serializable objects are nested in section data, the write raises a
`TypeError` and the offloader falls back to the `lro_warning` path described
above.

### Prevent this by serializing before returning

```python
import json
from datetime import datetime


def my_tool():
    raw_results = fetch_data()  # may contain datetime objects

    # Ensure all values are JSON-serializable before returning
    serializable = json.loads(json.dumps(raw_results, default=str))

    return {
        "query": "example",
        "results": serializable,
    }
```

## Scenario 3: Output directory creation failure

When the offloader cannot create or resolve `output_dir` (for example, the
parent path does not exist or is a symlink), `offload_if_needed` catches the
`OSError` and returns the original data dict unchanged -- no `lro_warning`
key is added and no exception is raised.

```python
# If /nonexistent/path cannot be created, data passes through unchanged.
offloader = LROOffloader(output_dir="/nonexistent/path")
result = offloader.offload_if_needed(data, sections=sections)
# result == data (unchanged)
```

The error is logged at `ERROR` level:

```
ERROR fastmcp_lro: LRO output directory error: ... Returning data inline.
```

### Monitor for silent fallbacks with logging

Since directory failures return data silently (without `lro_warning`), use
logging to detect them:

```python
import logging

logging.basicConfig(level=logging.WARNING)
# Or target the fastmcp_lro logger specifically:
logging.getLogger("fastmcp_lro").setLevel(logging.DEBUG)
```

## Summary of failure modes

| Failure | Returns | `lro_warning` key | Logged at |
|---------|---------|-------------------|-----------|
| Write error (disk full, permissions) | `{**data, "lro_warning": "..."}` | Yes | ERROR |
| Non-serializable data in write | `{**data, "lro_warning": "..."}` | Yes | ERROR |
| Output directory cannot be created | `data` (unchanged) | No | ERROR |
| Symlink detected on output directory | `data` (unchanged) | No | raised as `OSError` before `offload_if_needed` |
| Offloading disabled (`enabled=False`) | `data` (unchanged) | No | -- |
| Data under threshold | `data` (unchanged) | No | -- |

## Robust response handling pattern

This pattern handles all cases:

```python
def handle_lro_response(result: dict) -> None:
    """Handle any response from an LRO-enabled tool."""
    if "lro_warning" in result:
        logging.warning("LRO degraded: %s", result["lro_warning"])
        # Data is inline but oversized. Process carefully.

    if result.get("offloaded"):
        # Use files and jq_recipes to extract data.
        for section, path in result["files"].items():
            print(f"  {section}: {path}")
        return

    # Inline data -- either under threshold, disabled, or fallback.
    # Process normally.
    pass
```

## See also

- [How to Configure fastmcp-lro](configuration.md) -- setting output directories and thresholds
- [How to Clean Up Expired Offload Files](cleanup.md) -- managing disk usage
