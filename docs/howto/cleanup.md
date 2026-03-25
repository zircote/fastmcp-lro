---
diataxis_type: how-to
title: How to Clean Up Expired Offload Files
---

# How to Clean Up Expired Offload Files

This guide shows you how to remove expired JSONL files produced by
fastmcp-lro, using the built-in `cleanup()` method.

## Prerequisites

- `fastmcp-lro` installed
- An `LROOffloader` instance that has written offload files

## Understand the cleanup mechanism

Every offloaded JSONL file has a creation time recorded by the filesystem.
The `cleanup()` method scans the offloader's `output_dir` for `*.jsonl` files
and deletes any whose age (based on `mtime`) exceeds the TTL.

By default, the TTL is 3600 seconds (1 hour), set via the `ttl_seconds`
constructor parameter.

## Run a basic cleanup

```python
from fastmcp_lro import LROOffloader

offloader = LROOffloader(
    output_dir="/tmp/my-lro-files",
    ttl_seconds=3600,  # 1 hour (default)
)

deleted = offloader.cleanup()
print(f"Deleted {len(deleted)} expired files:")
for path in deleted:
    print(f"  {path}")
```

`cleanup()` returns a `list[Path]` of the files it deleted. If no files
are expired, it returns an empty list. If the output directory does not exist
or cannot be accessed, it returns an empty list without raising.

## Override the TTL for a single cleanup run

Use the `max_age_seconds` parameter to override the configured `ttl_seconds`
for one invocation. This is useful for aggressive cleanups or retention
windows.

```python
# Delete files older than 5 minutes, regardless of the configured TTL.
deleted = offloader.cleanup(max_age_seconds=300)

# Delete ALL offloaded files (max_age_seconds=0 means everything is expired).
deleted = offloader.cleanup(max_age_seconds=0)
```

## Schedule cleanup with cron

Add a cleanup script that runs on a schedule. Create a file like
`scripts/lro_cleanup.py`:

```python
#!/usr/bin/env python3
"""Delete expired LRO offload files."""

from fastmcp_lro import LROOffloader

offloader = LROOffloader(
    output_dir="/var/lib/my-mcp-server/lro",
    ttl_seconds=7200,  # 2 hours
)

deleted = offloader.cleanup()
if deleted:
    print(f"Cleaned up {len(deleted)} expired LRO files.")
```

Then add a crontab entry:

```
# Run LRO cleanup every 30 minutes
*/30 * * * * /usr/bin/python3 /opt/my-server/scripts/lro_cleanup.py
```

## Schedule cleanup as a background task

If your MCP server runs as a long-lived process, schedule cleanup
in a background asyncio task:

```python
import asyncio
from fastmcp_lro import LROOffloader

offloader = LROOffloader(ttl_seconds=3600)


async def periodic_cleanup(interval_seconds: int = 600) -> None:
    """Run cleanup every `interval_seconds`."""
    while True:
        await asyncio.sleep(interval_seconds)
        deleted = offloader.cleanup()
        if deleted:
            print(f"Cleaned up {len(deleted)} expired LRO files.")


async def main() -> None:
    # Start cleanup loop alongside your server
    cleanup_task = asyncio.create_task(periodic_cleanup(interval_seconds=600))
    try:
        # ... run your MCP server here ...
        await asyncio.Event().wait()
    finally:
        cleanup_task.cancel()
```

## Integrate cleanup with FastMCP lifespan

FastMCP supports a lifespan context manager. Use it to run cleanup on
server startup and schedule periodic cleanup during the server's lifetime:

```python
import asyncio
from contextlib import asynccontextmanager
from fastmcp import FastMCP
from fastmcp_lro import LROOffloader

offloader = LROOffloader(
    output_dir="/tmp/my-server-lro",
    ttl_seconds=3600,
)


@asynccontextmanager
async def lifespan(app):
    # Cleanup stale files from previous runs on startup
    deleted = offloader.cleanup()
    if deleted:
        print(f"Startup cleanup: removed {len(deleted)} stale files.")

    # Schedule periodic cleanup
    async def cleanup_loop():
        while True:
            await asyncio.sleep(900)  # every 15 minutes
            offloader.cleanup()

    task = asyncio.create_task(cleanup_loop())
    try:
        yield {}
    finally:
        task.cancel()


mcp = FastMCP("my-server", lifespan=lifespan)
```

## Verify cleanup behavior

You can inspect what cleanup would delete without actually deleting by
checking file ages yourself:

```python
from datetime import datetime, timezone
from pathlib import Path

output_dir = offloader.output_dir
now = datetime.now(timezone.utc).timestamp()

for filepath in output_dir.glob("*.jsonl"):
    age = now - filepath.stat().st_mtime
    status = "EXPIRED" if age > offloader._ttl_seconds else "active"
    print(f"  {filepath.name}: age={age:.0f}s  [{status}]")
```

## See also

- [How to Configure fastmcp-lro](configuration.md) -- setting `ttl_seconds` and `output_dir`
- [How to Handle LRO Errors Gracefully](error-handling.md) -- what happens when disk is full
