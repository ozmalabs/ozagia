# Context continuity across worker sessions

Ozagia should sustain a work package across finite context windows. The work DAG
specifies ordering. The expected context DAG specifies the decisions, evidence,
and checkpoints a package needs. An edge can be delivered by inheriting a
checkpoint or by a handover that carries the required context into a fresh
session. Record what was required separately from what was delivered.

## Defaults

| Situation | Default |
|---|---|
| Starting a package | Load the assignment, applicable constraints, and completion criteria. Keep references to source, decisions, previous attempts, and verification evidence for targeted retrieval. Recover authoritative facts from those sources rather than from a transcript summary. |
| Next step fits and needs the worker's current understanding | Continue in the current session. Prefer bounded reads and references over adding duplicate tool output; where the backend supports it, remove re-fetchable output before translating progress. |
| Independent package needs the planner's frame | Fork from the stable planning checkpoint if it is available, permitted, and fits with discovery and verification. Budget cold prefill unless there is evidence of reuse on the actual backend. Cached input still occupies the window. |
| Worker will run out of context before verification | At a completed step, hand over the unfinished work. Re-fork the original checkpoint plus progress if it still fits and the plan is current. Otherwise start fresh with the handover and selected planning evidence. Explicitly mark discoveries that supersede inherited decisions. |
| The package does not fit in a fresh session | Split it at a boundary with an independent completion check. If a required input cannot be delivered, pause rather than asking a successor to invent it. |
| Handover fails or the work state changed | Retain the outgoing session and partial work. Reconcile the workspace, required decisions, and permissions before restarting. Never infer completion from a worker report. |

A progress handover includes the remaining assignment, the pinned workspace,
changed artifacts, material decisions and discoveries, failed approaches worth
avoiding, verification evidence or pending checks, and the next unfinished
step. The outgoing session is provenance and a retrieval source. Keep the same
admitted scope and charge translation against the existing allowance.

**Initial numeric policy.** The terminal implementation is opt-in with
`OZAGIA_WORKER_CONTEXT_LIMIT` (minimum 8192 tokens). It reserves the larger of
2048 tokens or 20% of configured usable context and reacts at a completed tool
step. It allows up to two handovers in one attempt, subject to the remaining
step budget. These are provisional engineering defaults, not a measured safe
boundary. Use the selected model's effective limit, after accounting for its
output allocation. Once trustworthy limits can be resolved per model, support
automatic enablement for qualified backend/model pairs; don't guess the limit
or treat missing usage as zero. The first fit question is whether the inherited
frame **plus** discovery, edits, and verification will fit, not whether the
successor's first prompt will fit.

## Minimum evidence

| Source | Established observation | What it supports in Ozagia |
|---|---|---|
| [Anthropic: Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | Fresh sessions recovered state from structured progress and Git history, then tackled one feature at a time. | Persist work state and give the successor a bounded, independently checkable package. |
| [Anthropic: Harness design for long-running applications](https://www.anthropic.com/research/harness-design-long-running-apps) | Structured resets helped Sonnet 4.5 in the reported harness; with Opus 4.5 the authors used continuous execution with SDK compaction instead. | Offer continuation and handover; don't require a reset on every task or extrapolate a model-specific threshold. |
| [Anthropic: Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents), [Letta: Context Repositories](https://letta.com/blog/context-repositories), [Recursive Language Models](https://arxiv.org/abs/2512.24601) | These systems keep some state outside the prompt and selectively reload, query, or discard material. Their implementations and evaluations differ. | Use versioned or pinned evidence and selective retrieval. Treat retrieved context as finite when loaded. |
| [OpenAI: Unrolling the Codex agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/) | Codex can use provider-native compaction that returns an opaque continuation item. | Support native compaction as a comparison and backend-specific option. Keep an inspectable, portable recovery path. |
| [Ozagia local Qwen pilot](../results/context_continuity_qwen4_2026-12-11.md) | Same-task comparisons verified with short and long history, and live runs exercised both successor types on disposable checkouts. | Context occupancy, translation, and prefill should be recorded separately. The pilot supports feasibility, not general thresholds. |

Imported evidence justifies a mechanism or comparison arm. It does not qualify
a model/backend for unattended handover or supply numbers for its context limit,
reserve, or cache hit rate.

## Qualify the defaults

Every qualification must include a matched route that omits or replaces the
intervention. Record direct observations separately from claims about what the
intervention prevented or saved. A fork's cache hit proves reused input tokens;
only the paired route can support a claim about time saved. A reviewer finding
proves detection; only the no-review arm can show whether it prevented a failed
independent check. Apply this test to Ozagia's own planning and handovers.

Before enabling automatic handovers for a backend/model pair, start from the
same saved state and compare normal continuation with native compaction, fresh
handover, and re-fork plus progress. Exercise both a concise and a large
planning frame, including a real near-limit case. At least one fixture must
discover a consequential invariant after the original checkpoint, and the
independent check must fail if that invariant is lost or completed edits are
repeated. Include a stale workspace case and a case where the new package
cannot fit. Record the model/version, effective limits, workspace and fixture
revision, initial and peak occupancy, translation and prefill, cache state,
repeated discovery, rework, and verified completion. A successful artificial
trigger is not evidence that the default reserve works near the backend limit.

**Qualification status:** a calibrated near-limit Qwen run completed with the
late approval intact across all four routes, but only two passed the exact
file check. Earlier short-history runs also had failures. See the
[recorded result](../results/context_continuity_qwen4_2026-12-11.md#calibrated-near-limit-run).
Automatic enablement remains unqualified.

## Route by required context and measured headroom

In the [continuity pilot](../results/context_continuity_qwen4_2026-12-11.md), the
long-history fork used 136,427 peak prompt tokens and the fresh handoff used
3,588. Both passed the file check. Treat this as a reason to compare routes on
unfinished work. Include the cost of producing and checking a handoff.

Build a replay with a superseded decision, an uncommitted edit and one missing
receipt. Reject a transfer that loses required evidence or inherits expired
authority. Compare continuation, fork and fresh handoff at equal task and output
budgets. Measure uncached input, peak occupancy, handoff latency, re-reads,
correction and verified completion separately. Keep the original session until the
successor acknowledges its inputs.
