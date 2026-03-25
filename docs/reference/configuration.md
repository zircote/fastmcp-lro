---
title: Configuration Reference
diataxis_type: reference
---

# Configuration Reference

Complete reference for all configuration parameters, environment variables, defaults, and precedence rules in `fastmcp-lro`.

---

## Module-Level Constants

Defined in `fastmcp_lro._offloader`:

| Constant | Value | Type | Description |
|----------|-------|------|-------------|
| `DEFAULT_THRESHOLD` | `50_000` | `int` | Default character-count threshold for offloading. |
| `DEFAULT_HEADER_TYPE` | `"mcp_lro"` | `str` | Default `type` field value in JSONL header lines. |
| `DEFAULT_TTL_SECONDS` | `3600` | `int` | Default time-to-live for offloaded files (1 hour). |
| `DEFAULT_OUTPUT_DIR_NAME` | `"mcp-lro"` | `str` | Directory name appended to the system temp directory when no output directory is configured. |

These constants are not configurable at runtime. They serve as the base defaults when no constructor argument or environment variable overrides them.

---

## LROOffloader Constructor Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `threshold` | `int` | `50_000` | Character count above which responses are offloaded. |
| `output_dir` | `str \| Path \| None` | `None` | Directory for JSONL files. `None` defers to env var, then system temp. |
| `header_type` | `str` | `"mcp_lro"` | Value of the `type` field in JSONL header lines. |
| `env_prefix` | `str` | `"MCP_LRO"` | Prefix for environment variable names. |
| `enabled` | `bool` | `True` | Master switch for offloading. |
| `ttl_seconds` | `int` | `3600` | Time-to-live for offloaded files in seconds. |

---

## Environment Variables

Environment variables are derived from the `env_prefix` parameter. The default prefix is `MCP_LRO`, producing these variable names:

| Variable | Controls | Type | Notes |
|----------|----------|------|-------|
| `{PREFIX}_THRESHOLD` | `threshold` | Integer string | Parsed with `int()`. Invalid values log a warning and fall back to constructor default. |
| `{PREFIX}_DIR` | `output_dir` | Path string | Must be a non-empty string to take effect. Empty string is treated as unset. |
| `{PREFIX}_ENABLED` | `enabled` | Boolean string | Disabled by: `"false"`, `"0"`, `"no"`, `"off"` (case-insensitive). Any other value enables. |

### Custom Prefix Example

With `env_prefix="MY_APP_LRO"`:

| Variable | Controls |
|----------|----------|
| `MY_APP_LRO_THRESHOLD` | Threshold |
| `MY_APP_LRO_DIR` | Output directory |
| `MY_APP_LRO_ENABLED` | Enabled state |

---

## Precedence Rules

Each configurable parameter follows the same precedence order. Higher-numbered sources override lower-numbered ones.

### `threshold`

| Priority | Source | Behavior |
|----------|--------|----------|
| 1 (lowest) | `DEFAULT_THRESHOLD` (50,000) | Used when no constructor arg or env var is set. |
| 2 | Constructor `threshold` parameter | Replaces the default. |
| 3 (highest) | `{PREFIX}_THRESHOLD` env var | Overrides everything. Checked on every property access (not cached). |

**Invalid env var handling:** If `{PREFIX}_THRESHOLD` is set but cannot be parsed as an integer, a warning is logged via the `fastmcp_lro` logger and the constructor value is used instead.

### `output_dir`

| Priority | Source | Behavior |
|----------|--------|----------|
| 1 (lowest) | `{tempfile.gettempdir()}/mcp-lro` | Used when no constructor arg or env var is set. |
| 2 | Constructor `output_dir` parameter | Replaces the default if not `None`. |
| 3 (highest) | `{PREFIX}_DIR` env var | Overrides everything if set and non-empty. |

**Resolution behavior:**

- The directory is created with `mkdir(parents=True, exist_ok=True)` on first access.
- After creation, the path is resolved to an absolute path via `Path.resolve()`.
- If the path is a symlink, `OSError` is raised (security check SEC-002).
- The resolved path is cached for subsequent accesses. It is resolved only once per `LROOffloader` instance.

### `enabled`

| Priority | Source | Behavior |
|----------|--------|----------|
| 1 (lowest) | `True` (hardcoded default) | Used when no constructor arg or env var is set. |
| 2 | Constructor `enabled` parameter | Replaces the default. |
| 3 (highest) | `{PREFIX}_ENABLED` env var | Overrides everything. Checked on every property access (not cached). |

**Env var parsing:** The raw value is lowercased and compared against the set `("false", "0", "no", "off")`. If it matches any of those, `enabled` returns `False`. Any other non-`None` value (including empty string `""`) results in `True`.

### `header_type`

| Priority | Source | Behavior |
|----------|--------|----------|
| 1 | `DEFAULT_HEADER_TYPE` (`"mcp_lro"`) | Used when no constructor arg is set. |
| 2 | Constructor `header_type` parameter | Replaces the default. |

No environment variable override exists for `header_type`. Per-section override is available via `OffloadSection.header_type`.

### `ttl_seconds`

| Priority | Source | Behavior |
|----------|--------|----------|
| 1 | `DEFAULT_TTL_SECONDS` (`3600`) | Used when no constructor arg is set. |
| 2 | Constructor `ttl_seconds` parameter | Replaces the default. |

No environment variable override exists for `ttl_seconds`. The `cleanup()` method accepts a `max_age_seconds` keyword argument to override TTL for a single cleanup run.

---

## Entry Point Configuration Mapping

The `lro_offload` decorator and `LROContext` context manager both create an internal `LROOffloader` instance. Parameters set to `None` are omitted from the constructor call, causing `LROOffloader` defaults to apply.

### `lro_offload` Decorator

| Decorator Parameter | Type | Default | Forwarded to `LROOffloader` |
|---------------------|------|---------|----------------------------|
| `threshold` | `int \| None` | `None` | `threshold` (only if not `None`) |
| `output_dir` | `str \| None` | `None` | `output_dir` (only if not `None`) |
| `header_type` | `str \| None` | `None` | `header_type` (only if not `None`) |
| `enabled` | `bool \| None` | `None` | `enabled` (only if not `None`) |
| `env_prefix` | `str` | `"MCP_LRO"` | `env_prefix` (always forwarded) |

Parameters not forwarded (decorator-specific):

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `sections` | `list[OffloadSection]` | *(required)* | Passed to `offload_if_needed`, not to constructor. |
| `inline_keys` | `list[str] \| None` | `None` | Passed to `offload_if_needed`. |
| `session_id_key` | `str \| None` | `None` | Key in the return dict used to extract `session_id`. |

### `LROContext` Context Manager

| Context Parameter | Type | Default | Forwarded to `LROOffloader` |
|-------------------|------|---------|----------------------------|
| `threshold` | `int \| None` | `None` | `threshold` (only if not `None`) |
| `output_dir` | `str \| None` | `None` | `output_dir` (only if not `None`) |
| `header_type` | `str \| None` | `None` | `header_type` (only if not `None`) |
| `enabled` | `bool \| None` | `None` | `enabled` (only if not `None`) |
| `env_prefix` | `str` | `"MCP_LRO"` | `env_prefix` (always forwarded) |

Parameters not forwarded (context-specific):

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `sections` | `list[OffloadSection]` | *(required)* | Passed to `offload_if_needed`. |
| `inline_keys` | `list[str] \| None` | `None` | Passed to `offload_if_needed`. |
| `session_id` | `str \| None` | `None` | Passed directly as `session_id` (not extracted from data). |

---

## OffloadSection Configuration

`OffloadSection` is a frozen dataclass. Its fields are set at construction and cannot be modified.

| Field | Type | Default | Env Override | Description |
|-------|------|---------|-------------|-------------|
| `key` | `str` | *(required)* | No | Key in the source data dict to offload. |
| `filename_prefix` | `str` | *(required)* | No | Prefix for JSONL filenames. Sanitized before use. |
| `schema` | `dict[str, Any]` | *(required)* | No | JSON schema for data lines. Included in offload response. |
| `schema_description` | `str` | `"Line 1 is header metadata. Lines 2+ are data objects."` | No | Human-readable description. |
| `jq_recipes` | `dict[str, str] \| None` | `None` | No | Custom recipes. `None` triggers auto-generation. |
| `summarize` | `Callable \| None` | `None` | No | Custom summarizer. `None` uses default count-based summarizer. |
| `header_type` | `str \| None` | `None` | No | Per-section override for JSONL header `type` field. `None` inherits from `LROOffloader`. |
| `flatten_dict` | `bool` | `True` | No | Whether to flatten dict values into JSONL lines. |
| `item_key_field` | `str` | `"item_id"` | No | Field name for the dict key when flattening. |

`OffloadSection` fields have no environment variable overrides. All configuration is set at construction time.

---

## Configuration Examples

### Minimal (All Defaults)

```python
from fastmcp_lro import LROOffloader, OffloadSection

offloader = LROOffloader()
# threshold=50000, output_dir={tempdir}/mcp-lro, header_type="mcp_lro",
# env_prefix="MCP_LRO", enabled=True, ttl_seconds=3600
```

### Custom Prefix and Threshold

```python
offloader = LROOffloader(
    threshold=100_000,
    env_prefix="MY_SERVER_LRO",
)
# Env vars: MY_SERVER_LRO_THRESHOLD, MY_SERVER_LRO_DIR, MY_SERVER_LRO_ENABLED
```

### Environment Variable Override

```bash
export MCP_LRO_THRESHOLD=25000
export MCP_LRO_DIR=/var/data/lro-output
export MCP_LRO_ENABLED=false
```

```python
offloader = LROOffloader(threshold=50_000, enabled=True)
offloader.threshold   # Returns 25000 (env var overrides constructor)
offloader.enabled     # Returns False (env var overrides constructor)
offloader.output_dir  # Returns Path("/var/data/lro-output")
```

### Disabling LRO

Three ways to disable:

```python
# 1. Constructor parameter
offloader = LROOffloader(enabled=False)

# 2. Environment variable
# export MCP_LRO_ENABLED=false

# 3. Decorator parameter
@lro_offload(sections=[...], enabled=False)
async def my_tool(): ...
```

When disabled, `offload_if_needed` returns the original `data` dict unchanged without evaluating the threshold or performing any I/O.

---

## Logging

The library uses the `fastmcp_lro` logger (via `logging.getLogger("fastmcp_lro")`).

| Level | Events |
|-------|--------|
| `WARNING` | Invalid `{PREFIX}_THRESHOLD` env var value; file cleanup failure; unknown extraction tool in `server_instructions`. |
| `ERROR` | Output directory error (symlink, creation); JSONL write failure; path traversal detected. |
| `DEBUG` | Successful file cleanup with age. |
