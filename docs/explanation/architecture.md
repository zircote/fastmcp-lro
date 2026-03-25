---
title: "Architecture: From LRO Spec to fastmcp-lro"
diataxis_type: explanation
---

# Architecture: From LRO Spec to fastmcp-lro

The LRO specification was designed for Atlatl, a Rust-based MCP memory server with a specific domain model (memories, namespaces, provenance chains). fastmcp-lro generalizes the protocol for any Python MCP server built with FastMCP. This document explains what was preserved from the spec, what was generalized, and why.

## What the spec defines

The LRO specification (a companion to the LRO paper) defines a protocol where tool results exceeding a token threshold are written to a temporary JSONL file and the tool returns a compact descriptor with the file path, schema, and extraction recipes. The spec covers threshold detection, JSONL file format (header + data lines), the `OffloadResponse` structure, a standard library of 10 `jq` recipes, guidance prompts, lifecycle management (TTL, cleanup), and conformance levels.

The spec is normative for Atlatl. fastmcp-lro is a generalized implementation that preserves the protocol's essential properties while removing Atlatl-specific assumptions.

## What was preserved

The following elements carry over from the spec without structural change:

**JSONL format.** The file structure is identical: line 1 is a metadata header, lines 2+ are data objects. This preserves compatibility with the `tail -n +2 | jq ...` extraction pattern that the spec's recipe library assumes. The header contains `type`, `content` (section name), `session_id`, `count`, `estimated_tokens`, and `created_at` fields.

**Offload response structure.** The returned descriptor contains the same top-level fields the spec defines: `offloaded` (boolean flag), `files` (section-to-path mapping), `schemas` (per-section line schema), `jq_recipes` (extraction commands), and `guidance` (human-readable instructions). The `summary` field provides inline metrics so agents can answer high-level questions without reading files.

**Threshold detection.** The decision flow matches the spec's Architecture section: the operation executes normally, the result size is estimated, and if the estimate exceeds the threshold, the data is materialized to JSONL and a compact descriptor is returned. Results below the threshold pass through inline with zero overhead.

**The tail -n +2 convention.** All auto-generated recipes and server instructions use `tail -n +2` to skip the header line, matching the spec's extraction patterns. This convention is documented in the guidance prompt and server instructions so agents know that data objects start at line 2.

**Lifecycle management.** The `cleanup()` method implements the custodial pattern from the spec's Cleanup and Lifecycle section: scan the output directory for `.jsonl` files, delete those whose age exceeds the TTL. The default TTL is 3,600 seconds (1 hour), matching the spec.

## What was generalized

### Single-section to multi-section

The Atlatl spec operates on a single data type: memories. A `recall_memories` call returns a list of memory objects, and LRO offloads them to one JSONL file. The response has one `file_path`, one `line_schema`, and one set of recipes.

fastmcp-lro generalizes this to **multiple sections**. The caller declares a list of `OffloadSection` objects, each mapping a key in the response dict to its own JSONL file with its own schema, filename prefix, and recipes. A tool that returns both `results` and `audit_log` can offload each to a separate file with independent schemas.

This generalization is why the response uses `files` (a dict of section-name to path) instead of the spec's singular `file_path`, and `schemas` (a dict of section-name to schema) instead of `line_schema`.

### Atlatl-specific fields to generic caller-defined fields

The spec's `OffloadHeader` includes fields specific to Atlatl's domain model: `operation` (recall, search, inject, list), `query`, `schema_version`, and `detail`. The `OffloadSummary` includes `top_namespaces`, `score_range`, and `detail`.

fastmcp-lro replaces these with generic equivalents. The header contains `type`, `content` (section key), `session_id`, `count`, `estimated_tokens`, and `created_at`. There is no `operation` or `query` field because the library does not know what operation produced the data. The summary is caller-defined: each `OffloadSection` provides a `summarize` callable that produces whatever inline metrics make sense for that section's data. The default summarizer returns a simple `count`.

This means Atlatl-specific concepts like namespaces, score ranges, and detail levels are not built into the library. A caller building an Atlatl-compatible server can replicate them through custom summarizers and schemas. A caller building a completely different MCP server (search results, audit logs, metrics) uses the same API with different section definitions.

### Token threshold to character threshold

The spec defines the threshold in tokens: `DEFAULT_OFFLOAD_THRESHOLD_TOKENS = 1600`, with token estimation via the `chars / 4` heuristic. This works for Atlatl because it controls the full pipeline and can apply a consistent heuristic.

fastmcp-lro uses a **character threshold** (default 50,000) instead. The library does not know which model will consume the response, so it cannot apply a tokenizer or even a reliable character-to-token ratio. Characters are the unit the library can measure precisely via `json.dumps`. The default of 50,000 characters (roughly 12,500 tokens at 4 chars/token) is deliberately higher than the spec's 1,600 tokens to account for the imprecision and to avoid triggering on moderately-sized responses.

The threshold is configurable via constructor argument and environment variable (`{env_prefix}_THRESHOLD`), so callers can tune it for their specific use case.

### Fixed 10 recipes to caller-provided or auto-generated recipes

The spec mandates exactly 10 `jq` recipes in every `OffloadResponse`, with recipes 1--8 being universal and recipes 9--10 adapting to the detail level. These recipes are specific to memory objects (filter by namespace, search titles, sort by created date, etc.).

fastmcp-lro takes a different approach. Each `OffloadSection` can provide custom `jq_recipes` tailored to its data shape. If none are provided, the library auto-generates three basic recipes: list all records, count records, and show the first 10. This is intentionally minimal: the spec's empirical findings show that capable models derive no benefit from recipes and formulate their own `jq` commands regardless (the descriptor paradox). The auto-generated recipes serve as scaffolding for weaker models without imposing domain assumptions.

Callers who want the full 10-recipe library can define them in their `OffloadSection`. The library imposes no limit on recipe count or content.

### File naming

The spec uses `atlatl-{operation}-{ulid}.jsonl` with ULIDs for collision resistance and temporal ordering. fastmcp-lro uses `{prefix}-{session_id}-{timestamp}-{random}.jsonl`, where:

- `{prefix}` comes from the `OffloadSection.filename_prefix` (caller-defined)
- `{session_id}` is caller-supplied (defaults to "unknown")
- `{timestamp}` is second-precision UTC (`%Y%m%dT%H%M%SZ`)
- `{random}` is 8 hex characters from `uuid4()` for collision prevention

Both components are sanitized through `_sanitize_filename_part` to prevent path traversal (see the [Security Model](./security-model.md)).

## Conformance level

fastmcp-lro implements roughly **Level 1--2** of the spec's conformance requirements:

- **Level 1 (Basic):** Threshold detection, JSONL output, file reference, and summary statistics are fully implemented.
- **Level 2 (Standard):** Schema definitions and extraction recipes are supported. Custodial cleanup is implemented via `cleanup()`. The library does not mandate exactly 10 recipes (it auto-generates 3 or accepts caller-provided recipes).
- **Level 3 (Full):** Not implemented. Level 3 requires observability events (`OffloadFileExpired`, `OffloadWriteFailed`, etc.) that fastmcp-lro does not emit. The library logs errors and warnings via Python's `logging` module but does not produce structured observability events.

The spec's empirical findings support this conformance posture: Level 1 (file reference + summary) captures the functional value of LRO for current-generation models. The recipe library at Level 2 provides measurable benefit for weaker models. Level 3's observability events are operationally valuable but not functionally necessary for the offloading mechanism to work.

## Server instructions

One addition that goes beyond the spec: `LROOffloader.server_instructions()` generates a complete Markdown instruction block describing the offload behavior, JSONL format, schemas, and extraction recipes. This block is designed to be appended to the MCP server's `instructions` field so that connected agents understand LRO without prior knowledge. The generated instructions are dynamic: they reflect the actual threshold, TTL, sections, and extraction tools configured on the offloader instance.

## Further reading

- [Why Large Result Offloading?](./why-lro.md) for the motivation and empirical evidence
- [Security Model](./security-model.md) for threat model and mitigations
- [Choosing an Interface](./decorator-vs-explicit-vs-context.md) for which API surface to use
