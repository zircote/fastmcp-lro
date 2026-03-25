---
title: "Why Large Result Offloading?"
diataxis_type: explanation
---

# Why Large Result Offloading?

Large Result Offloading exists because of a structural mismatch between how tools produce data and how language models consume it. This document explains the problem, the failure modes that motivate LRO, and the empirical evidence behind its design.

## The context window problem

Context windows are finite and expensive. Every token consumed by tool output is a token unavailable for reasoning, planning, and response generation. A single `recall_memories` call returning 200 records at full detail can produce 40,000+ tokens, consuming half or more of a typical context window for raw data that the model will ultimately filter to a small subset.

The cost is paid twice: once in money (token pricing scales linearly with context size) and once in capability. Transformer-based models exhibit diminished attention fidelity over long sequences. Information buried in large contexts receives less attention, and the model cannot detect what it missed. Injecting O(n) result tokens when the model consumes O(k), where k is much less than n, wastes expenditure proportional to (n-k)/n while simultaneously degrading the model's ability to reason about the data it does need.

## The pagination failure mode

The intuitive solution is pagination: return results in pages, let the agent iterate. This fails catastrophically.

The LRO paper's empirical evaluation (126 runs, two models, three corpus scales) reveals that inline delivery achieves **0--7% accuracy** on aggregation tasks that require counting or accumulating state across paginated responses. The failure is not a soft degradation; it is near-total collapse.

The most striking result is what happens when you give the agent better tools. A CodeAct-style baseline providing a **persistent Python execution environment** alongside paginated data achieves **0% accuracy** across all six scale-model combinations. The agent can write `results.extend(page_data)` and accumulate programmatically, yet it still loses state coherence across paginated tool responses. This confirms that the failure is architectural, not capability-based or tooling-limited. The context window cannot serve as a reliable accumulator regardless of what computational tools are available.

Each paginated response competes with prior responses for attention. The model cannot reliably maintain running state across sequential tool invocations. This is not a limitation that better prompting or smarter pagination can fix.

## The demand-driven alternative

LRO addresses these failure modes through a simple structural change: materialize the complete result set to a file, return a compact descriptor, and let the agent extract what it needs via shell tools.

The key architectural difference is collapsing the multi-turn pagination sequence into a single materialized artifact. Instead of "page through results and track state," the agent receives a file path and runs a single `grep -c` or `jq` command against the complete dataset. The state-tracking burden is eliminated entirely.

This reframes the problem from "how do we fit more into context" to "how do we design the information contract between tools and agents so that context consumption is demand-driven rather than supply-driven." Result content binds to model context only when the model requests specific subsets.

## What the numbers say

The paper's evaluation spans 126 runs across two models (Claude Haiku 4.5, GPT-5-mini), three corpus scales (50, 200, 500 records), two task types, and 21 experimental conditions. The key findings:

**Task enablement is the primary value.** LRO achieves **73--100% accuracy** on whole-corpus ID lookup operations where inline delivery collapses to 0--7%. This is not a marginal improvement; it is the difference between a task being possible and being impossible.

**Token savings are significant but secondary.** At scale (n >= 200), LRO produces **40--62% token savings** compared to inline delivery. At small corpus sizes (n=50), there is slight overhead for some models (1.28x for Haiku) because the fixed cost of file setup exceeds the savings from not paginating a small dataset. The default threshold avoids this small-n regime.

**Agents read almost nothing.** LRO agents access **0--2% of offloaded records**. The dominant pattern is a single targeted `grep` or `jq` command, not iterative exploration. The access ratio is well below the theoretical breakeven point.

## The descriptor paradox

The most counterintuitive finding from the paper's descriptor ablation study: a **bare file pointer** (file path only, no schema, no recipes, no guidance) achieves **95.6% mean accuracy**, outperforming the **full descriptor** at **84.4%**.

This inversion holds across both simple ID lookup tasks and complex multi-field filter tasks. The explanation is behavioral. Under natural prompting, agents proceed directly to `bash` + `jq` or `grep` regardless of descriptor richness. Rich descriptors may induce agents to spend turns analyzing metadata before executing the straightforward command that solves the task. Current models have internalized sufficient knowledge of common data formats to navigate structured files without external schema.

The implication for the library: `file_path` is the functionally critical field. The `schemas`, `jq_recipes`, and `guidance` fields are forward-compatible scaffolding. They are included because weaker models show measurable benefit (+13--20 percentage points in goal achievement when recipes are provided) and because future models may consume structured tool metadata more effectively. But the core mechanism, putting data in a file and telling the agent where it is, is what makes LRO work.

## When LRO helps and when it does not

**LRO helps when:**

- Tool results are large relative to the context window (above the threshold, default 50,000 characters in fastmcp-lro)
- The agent has shell or file-reading tools available
- The task requires navigating, filtering, or aggregating across the full result set
- The agent will consume only a small fraction of the returned data

**LRO does not help when:**

- Results are small enough to fit comfortably inline (below the threshold)
- The client is shell-less (web chat interfaces, mobile apps) and lacks file-reading tools. The summary metadata in the descriptor remains partially useful, but the agent cannot execute extraction commands.
- The agent genuinely needs to consume the entire result set (the access ratio k/n approaches 1.0, which eliminates the savings)
- The corpus is very small (n < ~50 records), where fixed overhead exceeds the savings

The threshold mechanism handles most of these cases automatically: small results pass through inline with zero overhead, and LRO activates only when the result set is large enough to justify materialization.

## Further reading

- [Architecture: From LRO Spec to fastmcp-lro](./architecture.md) for how the spec maps to the library
- [Security Model](./security-model.md) for threat model and mitigations
- [Choosing an Interface](./decorator-vs-explicit-vs-context.md) for which API surface to use
