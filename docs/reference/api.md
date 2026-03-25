---
title: API Reference
diataxis_type: reference
---

# API Reference

Complete reference for all public classes, functions, and methods in the `fastmcp-lro` library (v0.1.0).

**Module:** `fastmcp_lro`

**Public exports:**

```python
from fastmcp_lro import LROOffloader, OffloadSection, lro_offload, LROContext
```

---

## LROOffloader

```python
class fastmcp_lro.LROOffloader(
    threshold: int = 50_000,
    output_dir: str | Path | None = None,
    header_type: str = "mcp_lro",
    env_prefix: str = "MCP_LRO",
    enabled: bool = True,
    ttl_seconds: int = 3600,
)
```

Core engine for Large Result Offloading. Evaluates response size against a threshold and writes oversized sections to JSONL files, returning a compact descriptor.

**Defined in:** `fastmcp_lro._offloader`

### Constructor Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `threshold` | `int` | `50_000` | Character count above which responses are offloaded. Overridden by the `{env_prefix}_THRESHOLD` environment variable. |
| `output_dir` | `str \| Path \| None` | `None` | Directory for JSONL files. When `None`, falls back to `{env_prefix}_DIR` env var, then to `{tempdir}/mcp-lro`. Created automatically with `parents=True, exist_ok=True`. |
| `header_type` | `str` | `"mcp_lro"` | Value of the `type` field in JSONL header lines. |
| `env_prefix` | `str` | `"MCP_LRO"` | Prefix for environment variable overrides. Produces keys `{PREFIX}_THRESHOLD`, `{PREFIX}_DIR`, `{PREFIX}_ENABLED`. |
| `enabled` | `bool` | `True` | Master switch. When `False`, `offload_if_needed` returns data unchanged. Overridden by `{env_prefix}_ENABLED` env var. |
| `ttl_seconds` | `int` | `3600` | Time-to-live for offloaded files in seconds. Used by `cleanup()` and recorded in JSONL headers. |

### Properties

#### `enabled`

```python
@property
def enabled(self) -> bool
```

Whether LRO is active, after applying environment variable override.

**Resolution order:**

1. If `{env_prefix}_ENABLED` is set, its value is compared (case-insensitive) against `("false", "0", "no", "off")`. If it matches any of those, returns `False`; otherwise returns `True`.
2. If the env var is not set, returns the constructor's `enabled` value.

#### `threshold`

```python
@property
def threshold(self) -> int
```

Effective character threshold, after applying environment variable override.

**Resolution order:**

1. If `{env_prefix}_THRESHOLD` is set, attempts `int()` conversion. On `ValueError`, logs a warning and falls back to the constructor value.
2. If the env var is not set, returns the constructor's `threshold` value.

#### `output_dir`

```python
@property
def output_dir(self) -> Path
```

Effective output directory. Created on first access and cached for subsequent calls.

**Resolution order:**

1. If `{env_prefix}_DIR` is set and non-empty, uses that path.
2. Else if constructor `output_dir` was provided, uses that path.
3. Else uses `{tempfile.gettempdir()}/mcp-lro`.

The directory is created with `mkdir(parents=True, exist_ok=True)`. After creation, the path is resolved and checked for symlinks. If the directory is a symlink, raises `OSError`.

**Raises:**

- `OSError` -- If the resolved directory is a symlink (security check SEC-002).

### Methods

#### `estimate_size`

```python
@staticmethod
def estimate_size(data: Any) -> int
```

Estimate the JSON-serialized size of `data` in characters.

Uses `json.dumps(data, separators=(",", ":"))` for compact serialization. If a `TypeError` occurs (non-serializable objects), retries with `default=str`.

**Parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `data` | `Any` | The object to estimate. |

**Returns:** `int` -- Character count of the compact JSON representation.

**Example:**

```python
size = LROOffloader.estimate_size({"results": [{"id": 1}] * 1000})
# Returns the character count of the compact JSON string
```

#### `offload_if_needed`

```python
def offload_if_needed(
    self,
    data: dict[str, Any],
    sections: list[OffloadSection],
    inline_keys: list[str] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]
```

Evaluate `data` against the threshold and offload declared sections to JSONL if exceeded.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `data` | `dict[str, Any]` | *(required)* | The full response dict from the MCP tool. |
| `sections` | `list[OffloadSection]` | *(required)* | Section descriptors declaring which keys to offload. |
| `inline_keys` | `list[str] \| None` | `None` | Keys from `data` to preserve verbatim in the offload response. Keys not in `sections` or `inline_keys` are dropped. |
| `session_id` | `str \| None` | `None` | Identifier embedded in filenames and JSONL headers. Defaults to `"unknown"` when `None`. |

**Returns:** `dict[str, Any]` -- One of three outcomes:

1. **Original data** (unchanged) -- when `enabled` is `False` or `estimate_size(data) <= threshold`.
2. **Offload descriptor** -- when threshold exceeded and write succeeds. See [Offload Response Structure](offload-response.md).
3. **Fallback response** -- `{**data, "lro_warning": "Offload failed: {error}"}` when the JSONL write fails (disk full, `TypeError`, etc.). Partial files are cleaned up.

**Behavior details:**

- Sections whose `key` is not present in `data` are silently skipped.
- Filename components are sanitized: characters outside `[a-zA-Z0-9._-]` are replaced with `_`, truncated to 128 characters, and `..` sequences are collapsed.
- The resolved file path is checked for path traversal (must remain under `output_dir`). Sections that fail this check are skipped with a logged error.
- The `estimated_tokens` in the JSONL header is calculated as `estimate_size(data) // 4` (full response size, not per-section).

**Example:**

```python
offloader = LROOffloader(threshold=10_000)
section = OffloadSection(
    key="results",
    filename_prefix="search",
    schema={"id": "string", "title": "string"},
)
response = offloader.offload_if_needed(
    data={"query": "test", "results": large_list},
    sections=[section],
    inline_keys=["query"],
    session_id="sess-001",
)
```

#### `server_instructions`

```python
def server_instructions(
    self,
    sections: list[OffloadSection],
    *,
    server_name: str = "this server",
    tools: list[str] | None = None,
    extra_guidance: str = "",
) -> str
```

Generate a Markdown instruction block describing LRO behavior for inclusion in an MCP server's `instructions` field.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `sections` | `list[OffloadSection]` | *(required)* | Same sections passed to `offload_if_needed`. Used to render per-section schema descriptions, field lists, and extraction examples. |
| `server_name` | `str` | `"this server"` | Display name used in the generated preamble. Keyword-only. |
| `tools` | `list[str] \| None` | `None` | Extraction tool names to document. Supported: `"jq"`, `"grep"`, `"python"`, `"bash"`. Defaults to `["jq"]` when `None`. Keyword-only. |
| `extra_guidance` | `str` | `""` | Free-form text appended in a "Server-specific guidance" section. Keyword-only. |

**Returns:** `str` -- Complete Markdown instruction block.

**Generated sections include:**

- Offloaded response field table
- JSONL file format with header field descriptions
- Per-section schema tables and extraction recipes
- Tool-specific extraction examples (jq, grep, python, bash)
- Best practices (5 items including TTL warning)
- Server-specific guidance (if `extra_guidance` provided)

**Example:**

```python
instructions = offloader.server_instructions(
    sections=[section],
    server_name="my-server",
    tools=["jq", "python"],
    extra_guidance="Always filter by namespace before reading full records.",
)
```

#### `cleanup`

```python
def cleanup(
    self,
    *,
    max_age_seconds: int | None = None,
) -> list[Path]
```

Delete offloaded JSONL files older than the TTL.

Scans `output_dir` for `*.jsonl` files and deletes those whose filesystem modification time exceeds the TTL.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `max_age_seconds` | `int \| None` | `None` | Override TTL for this cleanup run. When `None`, uses `self._ttl_seconds`. Keyword-only. |

**Returns:** `list[Path]` -- Paths of successfully deleted files.

**Behavior:**

- If `output_dir` raises `OSError` (e.g., symlink check fails), returns an empty list.
- Individual file deletion failures are logged as warnings and skipped.
- Successfully deleted files are logged at DEBUG level.

#### `_items_to_lines` (static, internal)

```python
@staticmethod
def _items_to_lines(
    items: Any,
    section: OffloadSection,
) -> list[dict[str, Any]]
```

Convert a section's data into a flat list of dicts suitable for JSONL serialization.

**Conversion rules:**

| Input type | `flatten_dict` | Output |
|------------|----------------|--------|
| `list` | *(ignored)* | Returned as-is. |
| `dict` | `True` | Each `(key, value)` pair (sorted by key) becomes one dict. If `value` is a dict, output is `{item_key_field: key, **value}`. Otherwise, output is `{item_key_field: key, "value": value}`. |
| `dict` | `False` | Wrapped in a single-element list: `[items]`. |
| Other | *(ignored)* | Wrapped as `[{"value": items}]`. |

---

## OffloadSection

```python
@dataclass(frozen=True)
class fastmcp_lro.OffloadSection(
    key: str,
    filename_prefix: str,
    schema: dict[str, Any],
    schema_description: str = "Line 1 is header metadata. Lines 2+ are data objects.",
    jq_recipes: dict[str, str] | None = None,
    summarize: Callable[[str, Any], dict[str, Any]] | None = None,
    header_type: str | None = None,
    flatten_dict: bool = True,
    item_key_field: str = "item_id",
)
```

Declares how a key in the response dict maps to a JSONL file. Immutable (frozen dataclass).

**Defined in:** `fastmcp_lro._section`

### Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `key` | `str` | *(required)* | Key in the source data dict whose value is offloaded. |
| `filename_prefix` | `str` | *(required)* | Prefix for the JSONL filename. Final name: `{prefix}-{session_id}-{timestamp}-{rand}.jsonl`. |
| `schema` | `dict[str, Any]` | *(required)* | JSON schema describing each data line. Included in the `schemas` field of the offload response. |
| `schema_description` | `str` | `"Line 1 is header metadata. Lines 2+ are data objects."` | Human-readable description of this section's JSONL format. |
| `jq_recipes` | `dict[str, str] \| None` | `None` | Custom jq recipe mapping (name -> command template). Templates use `{file}` as placeholder. When `None`, auto-generated recipes are used. |
| `summarize` | `Callable[[str, Any], dict[str, Any]] \| None` | `None` | Callable `(key, items) -> dict` producing inline summary fields. When `None`, the default count-based summarizer is used. |
| `header_type` | `str \| None` | `None` | Override the `type` field in the JSONL header line. When `None`, uses the offloader's default (`"mcp_lro"`). |
| `flatten_dict` | `bool` | `True` | When the source value is a `dict[str, dict]`, flatten each entry into a JSONL line with the dict key injected under `item_key_field`. |
| `item_key_field` | `str` | `"item_id"` | Field name for the injected dict key when `flatten_dict` is `True`. |

### Methods

#### `get_summarize`

```python
def get_summarize(self) -> Callable[[str, Any], dict[str, Any]]
```

Return the summarizer callable, falling back to the default.

**Default summarizer behavior:**

| Input type | Output |
|------------|--------|
| `list` | `{"count": len(items)}` |
| `dict` | `{"count": len(items)}` |
| Other | `{}` |

**Returns:** The `summarize` callable if set, otherwise `_default_summarize`.

#### `get_jq_recipes`

```python
def get_jq_recipes(self, file_placeholder: str) -> dict[str, str]
```

Return jq recipes, auto-generating if none were provided.

**Parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `file_placeholder` | `str` | Placeholder string for the file path in recipe commands. |

**Returns:** `dict[str, str]` -- Mapping of recipe name to command string.

**Auto-generated recipes** (when `jq_recipes` is `None`):

For a section with `key="results"` and `file_placeholder="{results_file}"`:

| Recipe name | Command |
|-------------|---------|
| `list_all_results` | `tail -n +2 '{results_file}' \| jq '.'` |
| `count_results` | `tail -n +2 '{results_file}' \| jq -s 'length'` |
| `first_10_results` | `tail -n +2 '{results_file}' \| head -10 \| jq '.'` |

---

## lro_offload

```python
def fastmcp_lro.lro_offload(
    sections: list[OffloadSection],
    inline_keys: list[str] | None = None,
    session_id_key: str | None = None,
    threshold: int | None = None,
    output_dir: str | None = None,
    header_type: str | None = None,
    enabled: bool | None = None,
    env_prefix: str = "MCP_LRO",
) -> Callable
```

Decorator that wraps an MCP tool function's return value with LRO.

Creates an internal `LROOffloader` instance with the provided configuration. Only parameters explicitly set (not `None`) are forwarded to the offloader constructor; unset parameters use `LROOffloader` defaults.

**Defined in:** `fastmcp_lro._decorator`

### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `sections` | `list[OffloadSection]` | *(required)* | Section descriptors for keys to offload. |
| `inline_keys` | `list[str] \| None` | `None` | Keys to keep inline in the offload response. |
| `session_id_key` | `str \| None` | `None` | Key in the returned dict whose value becomes the `session_id` in filenames and headers. When `None`, session ID defaults to `"unknown"`. |
| `threshold` | `int \| None` | `None` | Override default threshold (50,000 chars). When `None`, uses `LROOffloader` default. |
| `output_dir` | `str \| None` | `None` | Override default output directory. |
| `header_type` | `str \| None` | `None` | Override default JSONL header type. |
| `enabled` | `bool \| None` | `None` | Override default enabled state. |
| `env_prefix` | `str` | `"MCP_LRO"` | Prefix for environment variable overrides. |

### Behavior

- Detects whether the wrapped function is async (`asyncio.iscoroutinefunction`). Returns an async wrapper for coroutines and a sync wrapper for regular functions.
- If the wrapped function returns a non-`dict` value, it is returned unchanged (no offload evaluation).
- The session ID is extracted from the return dict using `result.get(session_id_key)` if `session_id_key` is set.
- The wrapper preserves the original function's metadata via `functools.wraps`.

### Example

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
    return {"query": query, "request_id": "abc", "total_count": 500, "results": [...]}
```

---

## LROContext

```python
class fastmcp_lro.LROContext(
    sections: list[OffloadSection],
    inline_keys: list[str] | None = None,
    session_id: str | None = None,
    threshold: int | None = None,
    output_dir: str | None = None,
    header_type: str | None = None,
    enabled: bool | None = None,
    env_prefix: str = "MCP_LRO",
)
```

Context manager that offloads data on exit. Supports both synchronous and asynchronous context manager protocols.

**Defined in:** `fastmcp_lro._context`

### Constructor Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `sections` | `list[OffloadSection]` | *(required)* | Section descriptors for keys to offload. |
| `inline_keys` | `list[str] \| None` | `None` | Keys to keep inline in the offload response. |
| `session_id` | `str \| None` | `None` | Session identifier for filenames and headers. |
| `threshold` | `int \| None` | `None` | Override default threshold. When `None`, uses `LROOffloader` default. |
| `output_dir` | `str \| None` | `None` | Override default output directory. |
| `header_type` | `str \| None` | `None` | Override default JSONL header type. |
| `enabled` | `bool \| None` | `None` | Override default enabled state. |
| `env_prefix` | `str` | `"MCP_LRO"` | Prefix for environment variable overrides. |

Only parameters explicitly set (not `None`) are forwarded to the internal `LROOffloader`.

### Methods

#### `set_data`

```python
def set_data(self, data: dict[str, Any]) -> None
```

Set the data to be evaluated and potentially offloaded when the context exits.

**Parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `data` | `dict[str, Any]` | The full response dict. |

Must be called before the context manager exits. Calling it multiple times replaces the previously set data.

### Properties

#### `result`

```python
@property
def result(self) -> dict[str, Any]
```

The (possibly offloaded) result. Available only after context exit.

**Returns:** `dict[str, Any]` -- The offload descriptor or original data.

**Raises:**

- `RuntimeError` -- `"LROContext has not been exited yet"` if accessed before the context manager has exited.

### Context Manager Protocol

#### Synchronous

```python
def __enter__(self) -> LROContext
def __exit__(self, exc_type, exc_val, exc_tb) -> None
```

On exit without exception, calls `offload_if_needed` on the data set via `set_data()`. If an exception occurred inside the `with` block, finalization is skipped.

**Raises:**

- `RuntimeError` -- `"set_data() was not called before exiting LROContext"` if no data was set and exit is clean (no exception).

#### Asynchronous

```python
async def __aenter__(self) -> LROContext
async def __aexit__(self, exc_type, exc_val, exc_tb) -> None
```

Identical behavior to the synchronous protocol. The underlying `offload_if_needed` call is synchronous; the async wrapper enables use with `async with` syntax.

### Example

```python
from fastmcp_lro import LROContext, OffloadSection

section = OffloadSection(
    key="items",
    filename_prefix="export",
    schema={"id": "string", "name": "string"},
)

# Synchronous
with LROContext(sections=[section], session_id="s1") as ctx:
    ctx.set_data({"items": large_list})
result = ctx.result

# Asynchronous
async with LROContext(sections=[section], session_id="s1") as ctx:
    ctx.set_data({"items": large_list})
result = ctx.result
```

---

## Module-Level Constants

Defined in `fastmcp_lro._offloader`:

| Constant | Value | Description |
|----------|-------|-------------|
| `DEFAULT_THRESHOLD` | `50_000` | Default character threshold for offloading. |
| `DEFAULT_HEADER_TYPE` | `"mcp_lro"` | Default `type` field value in JSONL header lines. |
| `DEFAULT_TTL_SECONDS` | `3600` | Default time-to-live for offloaded files (1 hour). |
| `DEFAULT_OUTPUT_DIR_NAME` | `"mcp-lro"` | Directory name appended to the system temp dir when no output directory is configured. |

---

## Internal Helpers

### `_sanitize_filename_part`

```python
def _sanitize_filename_part(value: str) -> str
```

Replaces characters outside `[a-zA-Z0-9._-]` with `_`, truncates to 128 characters, and collapses `..` sequences to `_`. Used on filename prefix and session ID components.

### `_default_summarize`

```python
def _default_summarize(key: str, items: Any) -> dict[str, Any]
```

Default summarizer used when `OffloadSection.summarize` is `None`. Returns `{"count": len(items)}` for `list` and `dict` inputs, `{}` for all other types.

### `_auto_jq_recipes`

```python
def _auto_jq_recipes(key: str, file_placeholder: str) -> dict[str, str]
```

Generates three basic jq recipes (`list_all_{key}`, `count_{key}`, `first_10_{key}`) when `OffloadSection.jq_recipes` is `None`.
