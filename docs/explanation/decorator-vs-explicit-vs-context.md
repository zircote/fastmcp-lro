---
title: "Choosing an Interface: Decorator, Explicit, or Context Manager"
diataxis_type: explanation
---

# Choosing an Interface: Decorator, Explicit, or Context Manager

fastmcp-lro provides three interfaces to the same underlying offload engine (`LROOffloader.offload_if_needed`). Each suits a different usage pattern. This document explains the trade-offs so you can pick the right one for your situation.

## The decorator: `@lro_offload`

The decorator wraps an MCP tool function so that its return value is automatically evaluated against the threshold and offloaded if needed. It handles both async and sync functions via `functools.wraps`, preserving the original function's name, docstring, and signature.

```python
@lro_offload(
    sections=[OffloadSection(key="results", ...)],
    inline_keys=["query", "total_count"],
    session_id_key="request_id",
)
async def search_tool(query: str) -> dict:
    return {"query": query, "total_count": 500, "results": [...]}
```

**Why it exists.** Most FastMCP tools follow the same pattern: execute logic, return a dict, and the dict might be large. The decorator captures this pattern with zero boilerplate. You declare the sections and inline keys once at decoration time, and every invocation of the function goes through LRO evaluation automatically.

**The trade-off is rigidity.** Configuration is fixed when the decorator is applied. The threshold, sections, inline keys, and output directory cannot change per invocation. If your tool sometimes returns data that should be offloaded differently depending on the request (different sections for different query types, a dynamic threshold based on client capabilities), the decorator cannot express that.

The decorator also cannot inspect the data before deciding to offload. It unconditionally calls `offload_if_needed` on whatever dict the function returns. If your tool sometimes returns data that should never be offloaded regardless of size (error responses, metadata-only responses), the decorator will still evaluate it against the threshold. In practice this is harmless since small responses fall below the threshold and pass through unchanged, but it means the decorator does not support "never offload this particular response" logic.

**When to use it.** The decorator is the right choice for the majority of FastMCP tools, roughly 90% of cases. If your tool returns a dict, has a predictable structure, and the offload configuration does not need to vary per call, use the decorator.

## The explicit call: `LROOffloader.offload_if_needed()`

The explicit interface gives you an `LROOffloader` instance that you call directly with data, sections, and options.

```python
offloader = LROOffloader(threshold=50_000)

async def search_tool(query: str) -> dict:
    data = {"query": query, "results": [...]}

    if should_offload(data):
        return offloader.offload_if_needed(
            data,
            sections=choose_sections(data),
            inline_keys=["query"],
            session_id=extract_session_id(data),
        )
    return data
```

**Why it exists.** Some tools need to make decisions before offloading. You might want to inspect the data to choose which sections to declare, select different schemas based on the response shape, skip offloading entirely for certain response types, or compute the session ID from fields that are not in the response dict.

The explicit interface makes all of these possible because the caller controls the entire flow. The offloader is just a method you call when you want, with whatever arguments make sense at that point.

**The trade-off is verbosity.** You construct the offloader, manage its lifecycle, pass all arguments explicitly, and handle the return value yourself. For a simple tool that always offloads the same way, this is unnecessary ceremony compared to the decorator.

**When to use it.** The explicit interface is the right choice when you need conditional or dynamic offload logic: when the sections, threshold, or decision to offload at all depends on the data or the request context. It is also useful when you want to share a single `LROOffloader` instance across multiple tools (for consistent configuration and a shared output directory).

## The context manager: `LROContext`

The context manager wraps a block of code and offloads data when the block exits successfully.

```python
async def multi_step_tool(query: str) -> dict:
    async with LROContext(sections=[...], inline_keys=["query"]) as ctx:
        partial = await step_one(query)
        full = await step_two(partial)
        ctx.set_data({"query": query, "results": full})
    return ctx.result
```

**Why it exists.** Some tools build their response across multiple steps. The data is not available as a single dict at the start; it is assembled incrementally. The context manager provides a natural boundary: set the data when it is ready, and the offload evaluation happens on context exit.

`LROContext` supports both sync (`with`) and async (`async with`) usage. If an exception occurs inside the block, the context manager skips offloading and lets the exception propagate. This means you do not need to worry about partial data being offloaded if an intermediate step fails.

**The trade-off is ceremony.** The context manager requires creating the context, entering it, calling `set_data()`, and reading `ctx.result` after exit. For a tool that already has its data ready as a single dict, this adds steps that the decorator or explicit call handle more directly.

The context manager also requires that `set_data()` be called before the block exits. If you forget, it raises a `RuntimeError`. The decorator and explicit call do not have this footgun because the data is passed directly.

**When to use it.** The context manager is the right choice when the response data is built across multiple steps and you want the offload decision to happen after all steps complete. It is also useful when you want to tie the offload lifecycle to a specific scope (e.g., offload only if the entire processing pipeline succeeds).

## Decision summary

| Criterion | Decorator | Explicit | Context Manager |
|-----------|-----------|----------|-----------------|
| Boilerplate | Minimal | Moderate | Moderate |
| Config flexibility | Fixed at decoration time | Full per-call control | Fixed at construction |
| Data inspection before offload | No | Yes | No (data set after steps) |
| Multi-step data assembly | No | Possible but manual | Natural fit |
| Async and sync support | Both (auto-detected) | Sync only (`offload_if_needed` is sync) | Both |
| Shared offloader instance | No (creates its own) | Yes | No (creates its own) |
| Error handling | Transparent (wraps function) | Caller's responsibility | Skips offload on exception |

For most FastMCP tools, start with the decorator. Move to the explicit interface when you need per-call flexibility. Use the context manager when your data assembly spans multiple steps.

## Further reading

- [Architecture: From LRO Spec to fastmcp-lro](./architecture.md) for how these interfaces map to the underlying offload engine
- [Why Large Result Offloading?](./why-lro.md) for the motivation behind offloading
- [Security Model](./security-model.md) for how filename sanitization and path checks apply regardless of which interface you use
