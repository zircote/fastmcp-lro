"""LROOffloader — the core engine for Large Result Offloading."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastmcp_lro._section import OffloadSection

logger = logging.getLogger("fastmcp_lro")

DEFAULT_THRESHOLD = 50_000
DEFAULT_HEADER_TYPE = "mcp_lro"
DEFAULT_TTL_SECONDS = 3600
DEFAULT_OUTPUT_DIR_NAME = "mcp-lro"

_UNSAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]")


@dataclass(frozen=True)
class OffloadedResult:
    """Tracks metadata for a single offloaded JSONL file."""

    path: Path
    header: dict[str, Any]
    ttl_seconds: int
    created_at: datetime


def _sanitize_filename_part(value: str) -> str:
    """Strip unsafe characters from a filename component."""
    sanitized = _UNSAFE_FILENAME_RE.sub("_", value)[:128]
    # Collapse any remaining ".." sequences
    while ".." in sanitized:
        sanitized = sanitized.replace("..", "_")
    return sanitized


class LROOffloader:
    """Offloads large MCP tool responses to JSONL files.

    Parameters
    ----------
    threshold:
        Character count above which responses are offloaded.
        Overridden by the ``{env_prefix}_THRESHOLD`` env var.
    output_dir:
        Directory for JSONL files. If ``None``, uses
        ``{env_prefix}_DIR`` env var or system temp.
    header_type:
        Default ``type`` field for JSONL header lines.
    env_prefix:
        Prefix for environment variable overrides.
        E.g. ``"MY_LRO"`` looks for ``MY_LRO_THRESHOLD`` and ``MY_LRO_DIR``.
    enabled:
        If ``False``, ``offload_if_needed`` always returns data unchanged.
        Overridden by ``{env_prefix}_ENABLED`` env var (``"false"``/``"0"``).
    ttl_seconds:
        Time-to-live for offloaded files in seconds. Used in cleanup
        and recorded in JSONL headers. Default 3600 (1 hour).
    """

    def __init__(
        self,
        threshold: int = DEFAULT_THRESHOLD,
        output_dir: str | Path | None = None,
        header_type: str = DEFAULT_HEADER_TYPE,
        env_prefix: str = "MCP_LRO",
        enabled: bool = True,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._base_threshold = threshold
        self._base_output_dir = output_dir
        self._header_type = header_type
        self._env_prefix = env_prefix
        self._base_enabled = enabled
        self._ttl_seconds = ttl_seconds
        self._resolved_output_dir: Path | None = None
        self._last_offload_results: list[OffloadedResult] = []

    @property
    def last_offload_results(self) -> list[OffloadedResult]:
        """Results from the most recent ``offload_if_needed`` call."""
        return list(self._last_offload_results)

    @property
    def enabled(self) -> bool:
        """Whether LRO is enabled, considering env var override."""
        env_key = f"{self._env_prefix}_ENABLED"
        raw = os.environ.get(env_key)
        if raw is not None:
            return raw.lower() not in ("false", "0", "no", "off")
        return self._base_enabled

    @property
    def threshold(self) -> int:
        """Effective threshold, considering env var override."""
        env_key = f"{self._env_prefix}_THRESHOLD"
        raw = os.environ.get(env_key)
        if raw is not None:
            try:
                return int(raw)
            except ValueError:
                logger.warning(
                    "Invalid %s value %r, using default %d",
                    env_key,
                    raw,
                    self._base_threshold,
                )
        return self._base_threshold

    @property
    def output_dir(self) -> Path:
        """Effective output directory, creating it if needed."""
        if self._resolved_output_dir is not None:
            return self._resolved_output_dir

        env_key = f"{self._env_prefix}_DIR"
        raw = os.environ.get(env_key)
        if raw:
            p = Path(raw)
        elif self._base_output_dir:
            p = Path(self._base_output_dir)
        else:
            p = Path(tempfile.gettempdir()) / DEFAULT_OUTPUT_DIR_NAME
        p.mkdir(parents=True, exist_ok=True)

        # Verify resolved path is not a symlink (SEC-002)
        resolved = p.resolve()
        if p.is_symlink():
            raise OSError(
                f"Output directory {p} is a symlink to {resolved}. "
                "Refusing to write to a symlinked directory for security."
            )

        self._resolved_output_dir = resolved
        return resolved

    @staticmethod
    def estimate_size(data: Any) -> int:
        """Estimate JSON serialized size in characters.

        Uses ``default=str`` to handle non-serializable objects gracefully
        in estimation (the actual write may still fail on non-serializable data).
        """
        try:
            return len(json.dumps(data, separators=(",", ":")))
        except TypeError:
            return len(json.dumps(data, separators=(",", ":"), default=str))

    def offload_if_needed(
        self,
        data: dict[str, Any],
        sections: list[OffloadSection],
        inline_keys: list[str] | None = None,
        session_id: str | None = None,
        extra_header: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Offload sections of ``data`` to JSONL if the total size exceeds threshold.

        Parameters
        ----------
        data:
            The full response dict from the MCP tool.
        sections:
            List of ``OffloadSection`` descriptors declaring which keys
            to offload. Keys not listed here and not in ``inline_keys``
            are dropped from the response.
        inline_keys:
            Keys from ``data`` to preserve inline in the summary response.
            These are copied verbatim into the returned dict.
        session_id:
            Optional identifier embedded in filenames and headers.
            Defaults to ``"unknown"``.
        extra_header:
            Additional fields to merge into every JSONL header dict.
            Merged after standard fields and section-level extra_header,
            so caller fields take precedence over section defaults but
            cannot override standard fields (type, content, etc.).

        Returns
        -------
        dict:
            Either the original ``data`` (if under threshold or disabled)
            or a compact offload descriptor with ``offloaded: True``,
            ``files``, ``schemas``, ``jq_recipes``, ``guidance``, and
            ``summary`` fields plus any inline keys.
        """
        self._last_offload_results = []

        if not self.enabled:
            return data

        size = self.estimate_size(data)
        if size <= self.threshold:
            return data

        if inline_keys is None:
            inline_keys = []
        if session_id is None:
            session_id = "unknown"

        now = datetime.now(timezone.utc)
        ts = now.strftime("%Y%m%dT%H%M%SZ")
        rand = uuid.uuid4().hex[:8]

        try:
            offload_dir = self.output_dir
        except OSError as exc:
            logger.error("LRO output directory error: %s. Returning data inline.", exc)
            return data

        files: dict[str, str] = {}
        schemas: dict[str, dict[str, Any]] = {}
        all_recipes: dict[str, dict[str, str]] = {}
        summary: dict[str, Any] = {}
        offload_results: list[OffloadedResult] = []

        for section in sections:
            items = data.get(section.key)
            if items is None:
                continue

            # Sanitize filename components (SEC-001)
            safe_prefix = _sanitize_filename_part(section.filename_prefix)
            safe_session = _sanitize_filename_part(session_id)
            filename = f"{safe_prefix}-{safe_session}-{ts}-{rand}.jsonl"

            filepath = offload_dir / filename

            # Verify path stays under output_dir (SEC-001)
            resolved_path = filepath.resolve()
            if not str(resolved_path).startswith(str(offload_dir)):
                logger.error(
                    "Path traversal detected: %s resolves outside %s. Skipping section %s.",
                    filepath,
                    offload_dir,
                    section.key,
                )
                continue

            header_type = section.header_type or self._header_type
            lines = self._items_to_lines(items, section)
            header: dict[str, Any] = {
                "type": header_type,
                "content": section.key,
                "session_id": safe_session,
                "count": len(lines),
                "estimated_tokens": size // 4,
                "created_at": now.isoformat(),
            }

            # Merge section-level extra_header (cannot override standard fields)
            standard_keys = set(header.keys())
            if section.extra_header:
                for k, v in section.extra_header.items():
                    if k not in standard_keys:
                        header[k] = v

            # Merge call-level extra_header (cannot override standard fields)
            if extra_header:
                for k, v in extra_header.items():
                    if k not in standard_keys:
                        header[k] = v

            try:
                with open(resolved_path, "w", encoding="utf-8") as f:
                    f.write(json.dumps(header) + "\n")
                    for line in lines:
                        f.write(json.dumps(line, separators=(",", ":")) + "\n")
            except (OSError, TypeError) as exc:
                # LRO-023: on write failure, clean up partial file and fall back
                logger.error(
                    "LRO write failed for section %s: %s. Falling back to inline.",
                    section.key,
                    exc,
                )
                import contextlib

                with contextlib.suppress(OSError):
                    resolved_path.unlink(missing_ok=True)
                return {**data, "lro_warning": f"Offload failed: {exc}"}

            files[section.key] = str(resolved_path)

            # Track offloaded result
            offload_results.append(
                OffloadedResult(
                    path=resolved_path,
                    header=header,
                    ttl_seconds=self._ttl_seconds,
                    created_at=now,
                )
            )

            # Schema
            schemas[section.key] = {
                "description": section.schema_description,
                "line_schema": section.schema,
            }

            # jq recipes — serialize as {name: {description, command}}
            file_placeholder = "{" + section.key + "_file}"
            section_recipes = section.get_jq_recipes(file_placeholder)
            for name, recipe in section_recipes.items():
                all_recipes[name] = {
                    "description": recipe.description,
                    "command": recipe.command,
                }

            # Summary
            summarizer = section.get_summarize()
            section_summary = summarizer(section.key, items)
            summary[section.key] = section_summary

        self._last_offload_results = offload_results

        # Build result
        result: dict[str, Any] = {"offloaded": True}

        # Copy inline keys from original data
        for key in inline_keys:
            if key in data:
                result[key] = data[key]

        result["summary"] = summary
        result["files"] = files
        result["schemas"] = schemas
        result["jq_recipes"] = all_recipes

        # Guidance (LRO-019)
        section_list = ", ".join(files.keys())
        file_list = "\n".join(f"  - {k}: {v}" for k, v in files.items())
        result["guidance"] = (
            f"Results offloaded to JSONL ({len(files)} section(s): {section_list}).\n"
            f"Files:\n{file_list}\n\n"
            "Use the jq_recipes above to extract specific data, or read files directly.\n"
            "Header line (line 1) contains metadata; data objects start at line 2."
        )

        return result

    @staticmethod
    def _items_to_lines(
        items: Any,
        section: OffloadSection,
    ) -> list[dict[str, Any]]:
        """Convert section items to a flat list of JSONL-ready dicts."""
        if isinstance(items, list):
            return items
        if isinstance(items, dict) and section.flatten_dict:
            lines = []
            for key, value in sorted(items.items()):
                if isinstance(value, dict):
                    lines.append({section.item_key_field: key, **value})
                else:
                    lines.append({section.item_key_field: key, "value": value})
            return lines
        if isinstance(items, dict):
            return [items]
        return [{"value": items}]

    def server_instructions(
        self,
        sections: list[OffloadSection],
        *,
        server_name: str = "this server",
        tools: list[str] | None = None,
        extra_guidance: str = "",
    ) -> str:
        """Generate an LRO instruction amendment for the parent MCP server.

        Returns a block of text suitable for appending to the MCP server's
        ``instructions`` field. It dynamically describes the offload behavior,
        JSONL format, schemas, and extraction recipes based on the actual
        configuration of this offloader and the declared sections.

        Parameters
        ----------
        sections:
            The same ``OffloadSection`` list passed to ``offload_if_needed``.
            Used to render per-section schema descriptions, field lists,
            and extraction examples.
        server_name:
            Display name of the MCP server. Used in the preamble.
        tools:
            Extraction tool names to document. Each generates a tool-specific
            guidance block with examples. Supported values:

            - ``"jq"`` — jq recipes with ``tail -n +2 | jq`` patterns
            - ``"grep"`` — grep/ripgrep patterns for quick text search
            - ``"python"`` — Python one-liners using ``json`` stdlib
            - ``"bash"`` — pure bash (``read``/``while`` loops)

            Defaults to ``["jq"]`` if ``None``.
        extra_guidance:
            Additional free-form text appended after the generated sections.
            Use this for server-specific instructions (e.g., "Always filter
            by namespace before reading full records").

        Returns
        -------
        str
            A complete instruction block in Markdown format.

        Example
        -------
        ::

            from fastmcp import FastMCP
            from fastmcp_lro import LROOffloader, OffloadSection

            offloader = LROOffloader(threshold=50000)
            sections = [OffloadSection(key="results", ...)]

            mcp = FastMCP(
                "my-server",
                instructions=(
                    "My server does X.\\n\\n"
                    + offloader.server_instructions(sections, server_name="my-server")
                ),
            )
        """
        if tools is None:
            tools = ["jq"]

        lines: list[str] = []
        lines.append(f"## Large Result Offloading (LRO) — {server_name}")
        lines.append("")
        lines.append(
            f"When tool responses from {server_name} exceed "
            f"{self.threshold:,} characters, the full dataset is written to "
            f"JSONL files and the tool returns a compact descriptor instead."
        )
        lines.append("")
        lines.append("### Detecting an offloaded response")
        lines.append("")
        lines.append(
            "An offloaded response contains `offloaded: true` at the top level. The key fields are:"
        )
        lines.append("")
        lines.append("| Field | Description |")
        lines.append("|-------|-------------|")
        lines.append("| `offloaded` | Always `true` when LRO activated |")
        lines.append("| `summary` | Compact inline metrics per section |")
        lines.append("| `files` | Dict mapping section name → absolute JSONL file path |")
        lines.append("| `schemas` | Dict mapping section name → JSON schema for each data line |")
        lines.append("| `jq_recipes` | Dict mapping recipe name → {description, command} object |")
        lines.append("| `guidance` | Human-readable usage instructions |")
        lines.append("")

        # JSONL format
        lines.append("### JSONL file format")
        lines.append("")
        lines.append(
            "Each offloaded file is line-delimited JSON. **Line 1** is a metadata "
            "header; **lines 2+** are data objects. Always skip the header when "
            "processing data."
        )
        lines.append("")
        header_fields = {
            "type": f'`"{self._header_type}"` — header type marker',
            "content": "section name (matches key in `files`)",
            "session_id": "session identifier",
            "count": "number of data lines following the header",
            "estimated_tokens": "approximate token count (chars / 4)",
            "created_at": "ISO 8601 timestamp",
        }
        lines.append("Header fields:")
        lines.append("")
        for field, desc in header_fields.items():
            lines.append(f"- `{field}`: {desc}")
        lines.append("")

        # Per-section schemas
        if sections:
            lines.append("### Offloadable sections")
            lines.append("")
            for section in sections:
                lines.append(f"#### `{section.key}`")
                lines.append("")
                lines.append(f"_{section.schema_description}_")
                lines.append("")
                if section.schema:
                    lines.append("| Field | Type |")
                    lines.append("|-------|------|")
                    for field_name, field_type in section.schema.items():
                        lines.append(f"| `{field_name}` | {field_type} |")
                    lines.append("")

                # Show this section's recipes
                placeholder = "{" + section.key + "_file}"
                section_recipes = section.get_jq_recipes(placeholder)
                if section_recipes:
                    lines.append(
                        "Extraction recipes (replace placeholder with actual path from `files`):"
                    )
                    lines.append("")
                    for name, recipe in section_recipes.items():
                        lines.append(f"- **{name}**: {recipe.description}")
                        lines.append(f"  `{recipe.command}`")
                    lines.append("")

        # Tool-specific extraction guidance
        lines.append("### Extracting data from offloaded files")
        lines.append("")
        lines.append(
            "When you receive an offloaded response, use the file paths in "
            "`files` and the commands below to extract what you need. "
            "Read the file directly only if you need the complete dataset."
        )
        lines.append("")

        # Build a sample path expression for extraction examples
        sample_key = sections[0].key if sections else "results"
        sample_path = f'{{response["files"]["{sample_key}"]}}'

        for tool in tools:
            tool_block = self._extraction_guidance(tool, sample_path)
            if tool_block:
                lines.append(tool_block)
                lines.append("")

        # Best practices
        lines.append("### Best practices")
        lines.append("")
        lines.append(
            "1. **Check `offloaded` first** — if absent or false, the response "
            "contains inline data and no file extraction is needed."
        )
        lines.append(
            "2. **Use `summary` for quick answers** — counts, distributions, "
            "and key metrics are available without reading files."
        )
        lines.append(
            "3. **Use targeted extraction** — filter or project before reading "
            "entire files. Most tasks need <5% of the offloaded data."
        )
        lines.append(
            "4. **Don't parse the header as data** — always skip line 1 "
            "(`tail -n +2`, `lines[1:]`, etc.)."
        )
        lines.append(
            f"5. **Files expire** — offloaded files have a TTL of "
            f"{self._ttl_seconds:,} seconds ({self._ttl_seconds // 3600}h "
            f"{(self._ttl_seconds % 3600) // 60}m). Extract what you need "
            f"promptly."
        )
        lines.append("")

        if extra_guidance:
            lines.append("### Server-specific guidance")
            lines.append("")
            lines.append(extra_guidance)
            lines.append("")

        return "\n".join(lines)

    @staticmethod
    def _extraction_guidance(
        tool: str,
        sample_path: str,
    ) -> str:
        """Render extraction examples for a specific tool."""
        if tool == "jq":
            return (
                f"#### jq\n\n"
                f"```bash\n"
                f"FILE={sample_path}\n"
                f"# List all records\n"
                f"tail -n +2 \"$FILE\" | jq '.'\n"
                f"# Count records\n"
                f"tail -n +2 \"$FILE\" | jq -s 'length'\n"
                f"# Filter by field value\n"
                f'tail -n +2 "$FILE" | jq \'select(.field == "value")\'\n'
                f"# Project specific fields\n"
                f"tail -n +2 \"$FILE\" | jq '{{id, name}}'\n"
                f"# Aggregate (requires -s to slurp)\n"
                f'tail -n +2 "$FILE" | jq -s \'group_by(.type) | '
                f"map({{type: .[0].type, count: length}})'\n"
                f"```"
            )

        if tool == "grep":
            return (
                f"#### grep / ripgrep\n\n"
                f"```bash\n"
                f"FILE={sample_path}\n"
                f"# Quick text search (skips header)\n"
                f'tail -n +2 "$FILE" | grep \'"field":"value"\'\n'
                f"# Count matching lines\n"
                f'tail -n +2 "$FILE" | grep -c \'"error"\'\n'
                f"# ripgrep with JSON output\n"
                f'rg \'"score":0\' "$FILE" --json\n'
                f"```"
            )

        if tool == "python":
            return (
                "#### Python\n\n"
                "```python\n"
                "import json\n"
                "with open(file_path) as f:\n"
                "    next(f)  # skip header\n"
                "    records = [json.loads(line) for line in f]\n"
                "# Filter\n"
                "matched = [r for r in records if r.get('field') == 'value']\n"
                "# Aggregate\n"
                "total = sum(r.get('score', 0) for r in records)\n"
                "```"
            )

        if tool == "bash":
            return (
                f"#### bash (no jq)\n\n"
                f"```bash\n"
                f"FILE={sample_path}\n"
                f"# Count data lines\n"
                f'tail -n +2 "$FILE" | wc -l\n'
                f"# Read line by line\n"
                f'tail -n +2 "$FILE" | while IFS= read -r line; do\n'
                f'  echo "$line"\n'
                f"done\n"
                f"```"
            )

        logger.warning("Unknown extraction tool %r in server_instructions()", tool)
        return ""

    def cleanup(self, *, max_age_seconds: int | None = None) -> list[Path]:
        """Delete offloaded JSONL files older than TTL.

        Parameters
        ----------
        max_age_seconds:
            Override TTL for this cleanup run. Defaults to ``self._ttl_seconds``.

        Returns
        -------
        list[Path]:
            Paths of deleted files.
        """
        ttl = max_age_seconds if max_age_seconds is not None else self._ttl_seconds
        now = datetime.now(timezone.utc).timestamp()
        deleted: list[Path] = []
        try:
            output_dir = self.output_dir
        except OSError:
            return deleted

        for filepath in output_dir.glob("*.jsonl"):
            try:
                age = now - filepath.stat().st_mtime
                if age > ttl:
                    filepath.unlink()
                    deleted.append(filepath)
                    logger.debug("Cleaned up expired LRO file: %s (age=%.0fs)", filepath, age)
            except OSError as exc:
                logger.warning("Failed to clean up %s: %s", filepath, exc)
        return deleted
