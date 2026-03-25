---
title: JSONL File Format Reference
diataxis_type: reference
---

# JSONL File Format Reference

This document specifies the exact structure of JSONL files produced by `fastmcp-lro` when offloading activates.

---

## File Structure

Each offloaded file is a UTF-8 encoded, line-delimited JSON (JSONL) file. It consists of exactly two zones:

| Zone | Lines | Content |
|------|-------|---------|
| Header | Line 1 | Single JSON object with metadata about the offloaded section. |
| Data | Line 2+ | One JSON object per line, compact-serialized. |

Lines are separated by `\n` (newline). Each line is a complete, self-contained JSON object.

---

## Header Line (Line 1)

The header is written with `json.dumps(header)` (default separators, not compact).

### Fields

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| `type` | `string` | Header type marker. Defaults to `"mcp_lro"`. Overridable per-section via `OffloadSection.header_type` or per-offloader via the `header_type` constructor parameter. | `"mcp_lro"` |
| `content` | `string` | Section key name. Matches the key in the offload response's `files` dict. | `"results"` |
| `session_id` | `string` | Sanitized session identifier. Characters outside `[a-zA-Z0-9._-]` are replaced with `_`, truncated to 128 characters. Defaults to `"unknown"` when no session ID is provided. | `"sess_001"` |
| `count` | `integer` | Number of data lines following the header. Equal to the length of the list returned by `_items_to_lines`. | `247` |
| `estimated_tokens` | `integer` | Approximate token count, calculated as `estimate_size(full_data) // 4`. This is the estimated tokens for the **entire** response dict, not just this section. | `12500` |
| `created_at` | `string` | ISO 8601 timestamp with timezone, generated from `datetime.now(timezone.utc).isoformat()`. | `"2026-03-25T22:58:15.123456+00:00"` |

### Example Header

```json
{"type": "mcp_lro", "content": "results", "session_id": "sess_001", "count": 247, "estimated_tokens": 12500, "created_at": "2026-03-25T22:58:15.123456+00:00"}
```

---

## Data Lines (Line 2+)

Each data line is a JSON object written with compact separators:

```python
json.dumps(line, separators=(",", ":"))
```

This produces minimal whitespace -- no spaces after colons or commas.

### Data Line Sources

The items written as data lines depend on the source data type and the `OffloadSection` configuration:

| Source type | `flatten_dict` | Data lines |
|-------------|----------------|------------|
| `list` | *(ignored)* | Each list element becomes one line. |
| `dict` | `True` (default) | Each `(key, value)` pair (sorted alphabetically by key) becomes one line. If `value` is a dict: `{item_key_field: key, **value}`. If `value` is not a dict: `{item_key_field: key, "value": value}`. |
| `dict` | `False` | The entire dict is written as a single line. |
| Other | *(ignored)* | Written as `{"value": items}` (single line). |

### Example Data Lines

For a list of dicts:

```
{"id":"abc-001","title":"First result","score":0.95}
{"id":"abc-002","title":"Second result","score":0.87}
```

For a dict with `flatten_dict=True` and `item_key_field="item_id"`:

```
{"item_id":"alpha","name":"Alpha Item","status":"active"}
{"item_id":"beta","name":"Beta Item","status":"pending"}
```

---

## File Naming

Files are named using the pattern:

```
{sanitized_prefix}-{sanitized_session}-{timestamp}-{uuid8}.jsonl
```

### Components

| Component | Source | Format | Max Length |
|-----------|--------|--------|------------|
| `sanitized_prefix` | `OffloadSection.filename_prefix` | `[a-zA-Z0-9._-]` only; other characters replaced with `_`; `..` collapsed to `_` | 128 chars |
| `sanitized_session` | `session_id` parameter (or `"unknown"`) | Same sanitization rules as prefix | 128 chars |
| `timestamp` | `datetime.now(timezone.utc)` | `%Y%m%dT%H%M%SZ` (e.g., `20260325T225815Z`) | 16 chars |
| `uuid8` | `uuid.uuid4().hex[:8]` | 8 lowercase hex characters | 8 chars |

### Example Filenames

```
search-sess_001-20260325T225815Z-a1b2c3d4.jsonl
assess-det-unknown-20260325T230000Z-ef567890.jsonl
my_prefix-my_session-20260325T120000Z-12345678.jsonl
```

### Security Constraints

- **Filename sanitization (SEC-001):** All prefix and session ID components are sanitized through `_sanitize_filename_part`, which strips unsafe characters and collapses `..` sequences.
- **Path traversal check (SEC-001):** After constructing the file path, it is resolved and verified to remain under `output_dir`. If the resolved path escapes the output directory, the section is skipped.
- **Symlink check (SEC-002):** The output directory itself is checked for symlinks on first access. Symlinked directories are rejected with an `OSError`.

---

## Encoding

- **Character encoding:** UTF-8
- **JSON serialization:** Header uses default `json.dumps` separators; data lines use compact separators `(",", ":")`.
- **Newlines:** `\n` (Unix-style line endings). Each line, including the last data line, is terminated with `\n`.
- **Non-serializable data:** If `json.dumps` raises `TypeError` during the write phase, the entire offload fails for that invocation and falls back to inline response with an `lro_warning` field.

---

## Comparison with the LRO Specification's OffloadHeader

The [LRO specification](https://zircote.github.io/LRO/paper/specification/) defines an `OffloadHeader` struct for the Atlatl memory system. The `fastmcp-lro` Python library implements a generalized variant suitable for any MCP tool. The following table compares the two:

| LRO Spec Field | fastmcp-lro Field | Notes |
|----------------|-------------------|-------|
| `type` (`"lro_header"`) | `type` (default `"mcp_lro"`) | Both present. The spec uses `"lro_header"`; the library defaults to `"mcp_lro"` but this is configurable via `header_type`. |
| `operation` | *(not included)* | Atlatl-specific. The spec records the operation name (`"recall"`, `"search"`, `"inject"`, `"list"`). The library is operation-agnostic; users can encode operation context in `header_type` or `content` if needed. |
| `query` | *(not included)* | Atlatl-specific. The spec optionally records the query string that produced the results. |
| `count` | `count` | Both present. Identical semantics: number of data lines following the header. |
| `schema_version` | *(not included)* | Atlatl-specific. The spec records the MIF schema version of serialized memories. |
| `timestamp` | `created_at` | Both present. Both use ISO 8601 format. Different field names. |
| `estimated_tokens` | `estimated_tokens` | Both present. Identical semantics. The spec uses `chars / 4`; the library uses `estimate_size(data) // 4`. |
| `detail` | *(not included)* | Atlatl-specific. The spec records the detail level (`"light"`, `"medium"`, `"full"`) used for serialization. |
| *(not in spec)* | `content` | Library-specific. Records the section key name for multi-section offloads. |
| *(not in spec)* | `session_id` | Library-specific. Records the session identifier for file grouping and identification. |

### Summary of Differences

The LRO specification header is designed for Atlatl's memory system and includes domain-specific fields (`operation`, `query`, `schema_version`, `detail`). The `fastmcp-lro` library omits these in favor of generic fields (`content`, `session_id`) that apply to any MCP tool. The library adds multi-section support (a single offload can produce multiple JSONL files, one per section), which the spec does not address.

---

## Complete File Example

A file named `search-sess_001-20260325T225815Z-a1b2c3d4.jsonl`:

```
{"type": "mcp_lro", "content": "results", "session_id": "sess_001", "count": 3, "estimated_tokens": 500, "created_at": "2026-03-25T22:58:15.123456+00:00"}
{"id":"r-001","title":"First match","score":0.95,"namespace":"docs"}
{"id":"r-002","title":"Second match","score":0.88,"namespace":"code"}
{"id":"r-003","title":"Third match","score":0.72,"namespace":"docs"}
```

**Reading this file:**

```bash
# Skip header, process data lines
tail -n +2 search-sess_001-20260325T225815Z-a1b2c3d4.jsonl | jq '.'

# Read header only
head -1 search-sess_001-20260325T225815Z-a1b2c3d4.jsonl | jq '.'
```
