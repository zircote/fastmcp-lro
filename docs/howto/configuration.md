---
diataxis_type: how-to
title: How to Configure fastmcp-lro
---

# How to Configure fastmcp-lro

This guide covers every configuration option for `LROOffloader`, including
constructor parameters, environment variable overrides, and precedence rules.

## Prerequisites

- `fastmcp-lro` installed

## Configuration reference

| Parameter | Type | Default | Env var override | Description |
|-----------|------|---------|------------------|-------------|
| `threshold` | `int` | `50000` | `{PREFIX}_THRESHOLD` | Character count above which responses are offloaded |
| `output_dir` | `str \| Path \| None` | System temp + `mcp-lro/` | `{PREFIX}_DIR` | Directory for JSONL files |
| `header_type` | `str` | `"mcp_lro"` | -- | Default `type` field in JSONL header lines |
| `env_prefix` | `str` | `"MCP_LRO"` | -- | Prefix for all env var lookups |
| `enabled` | `bool` | `True` | `{PREFIX}_ENABLED` | Master switch for offloading |
| `ttl_seconds` | `int` | `3600` | -- | Time-to-live for offloaded files (used by `cleanup()`) |

`{PREFIX}` is the value of `env_prefix`. With the default prefix `"MCP_LRO"`,
the env vars are `MCP_LRO_THRESHOLD`, `MCP_LRO_DIR`, and `MCP_LRO_ENABLED`.

## Set configuration via constructor

```python
from fastmcp_lro import LROOffloader

offloader = LROOffloader(
    threshold=100_000,              # offload above 100k chars
    output_dir="/var/lib/my-lro",   # write files here
    header_type="my_server_lro",    # custom header type marker
    env_prefix="MY_APP",            # env vars: MY_APP_THRESHOLD, MY_APP_DIR, MY_APP_ENABLED
    enabled=True,                   # offloading active
    ttl_seconds=7200,               # files expire after 2 hours
)
```

## Set configuration via environment variables

Environment variables override constructor parameters. This lets you change
behavior at deploy time without modifying code.

```bash
# Override threshold (default 50000)
export MCP_LRO_THRESHOLD=200000

# Override output directory
export MCP_LRO_DIR=/mnt/fast-storage/lro

# Disable offloading entirely
export MCP_LRO_ENABLED=false
```

The `enabled` env var accepts these falsy values (case-insensitive):
`"false"`, `"0"`, `"no"`, `"off"`. Any other value is treated as enabled.

## Understand the precedence order

For each setting that supports env var override, the resolution order is:

1. **Environment variable** (highest priority) -- checked on every property access
2. **Constructor parameter** -- set once at instantiation
3. **Built-in default** -- hardcoded in the library

```python
import os
from fastmcp_lro import LROOffloader

# Constructor says 100k, but env var says 200k.
os.environ["MCP_LRO_THRESHOLD"] = "200000"
offloader = LROOffloader(threshold=100_000)

print(offloader.threshold)  # 200000 (env var wins)
```

Because env vars are read on every property access (not just at init time),
you can change them at runtime and the offloader picks up the new value
immediately:

```python
os.environ["MCP_LRO_THRESHOLD"] = "500000"
print(offloader.threshold)  # 500000 (updated)
```

## Handle invalid environment variable values

If an env var contains a value that cannot be parsed, the offloader logs a
warning and falls back to the constructor parameter (or the built-in default):

```bash
export MCP_LRO_THRESHOLD=not_a_number
```

```python
offloader = LROOffloader(threshold=75_000)
print(offloader.threshold)  # 75000 (fallback after warning)
```

The warning is logged via Python's `logging` module at WARNING level:

```
WARNING fastmcp_lro: Invalid MCP_LRO_THRESHOLD value 'not_a_number', using default 75000
```

## Use a custom env_prefix

When running multiple LRO offloaders in the same process (for example,
two MCP servers with different thresholds), use distinct prefixes:

```python
from fastmcp_lro import LROOffloader

# Server A: uses SEARCH_LRO_THRESHOLD, SEARCH_LRO_DIR, SEARCH_LRO_ENABLED
search_offloader = LROOffloader(
    threshold=50_000,
    env_prefix="SEARCH_LRO",
)

# Server B: uses ANALYTICS_LRO_THRESHOLD, ANALYTICS_LRO_DIR, ANALYTICS_LRO_ENABLED
analytics_offloader = LROOffloader(
    threshold=200_000,
    env_prefix="ANALYTICS_LRO",
)
```

```bash
# Configure each independently
export SEARCH_LRO_THRESHOLD=30000
export ANALYTICS_LRO_ENABLED=false
```

## Configure the output directory

The output directory is resolved in this order:

1. `{PREFIX}_DIR` environment variable (if set and non-empty)
2. `output_dir` constructor parameter (if provided)
3. System temp directory + `mcp-lro/` (fallback)

The directory is created automatically with `parents=True, exist_ok=True`.
If the resolved path is a symlink, an `OSError` is raised for security.

```python
from pathlib import Path

# Explicit directory
offloader = LROOffloader(output_dir=Path.home() / ".cache" / "my-lro")

# Let the env var decide
# export MCP_LRO_DIR=/tmp/custom-lro
offloader = LROOffloader()  # uses env var if set, else /tmp/mcp-lro
```

## Disable offloading

Disable offloading when you want the tool to return full inline data
regardless of size. Useful for debugging or local development.

```python
# Via constructor
offloader = LROOffloader(enabled=False)

# Via environment variable (no code change needed)
# export MCP_LRO_ENABLED=0
```

When disabled, `offload_if_needed()` returns the input `data` dict unchanged.

## Verify your configuration

Print the effective configuration to confirm resolution:

```python
offloader = LROOffloader(
    threshold=80_000,
    env_prefix="MY_APP",
)

print(f"Enabled:   {offloader.enabled}")
print(f"Threshold: {offloader.threshold:,} chars")
print(f"Directory: {offloader.output_dir}")
```

## See also

- [How to Define Custom Offload Sections](custom-sections.md) -- per-section settings like `header_type` and `flatten_dict`
- [How to Clean Up Expired Offload Files](cleanup.md) -- using `ttl_seconds` with cleanup
- [How to Handle LRO Errors Gracefully](error-handling.md) -- what happens when configuration is invalid
