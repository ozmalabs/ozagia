# Local Qwen context-continuity pilot — 2026-12-11

Environment: OpenCode 2.4.6, local `llama-cpp/qwen4-35b-a3b` via llamAmpere.
These are small synthetic comparisons, not estimates of production success
rates or energy use.

## Carrying the planning frame

The [coordinator fork comparison](../eval_agent.md#coordinator-routing-comparison)
used one shared three-file lifecycle migration plan per condition. All six
execution arms passed the file check. Each arm ran serially on one GPU, with
196,608 context tokens and 16,384 held for output. The long condition added
6,000 synthetic inventory rows to the planning history; the work stayed fixed.

| Planning history | Route | Peak worker prompt | Headroom after output reserve | Execution |
|---|---|---:|---:|---:|
| Short | Continue | 4,610 | 175,614 | 11.5 s |
| Short | Fork | 4,586 | 175,638 | 14.8 s |
| Short | Fresh handoff | 2,957 | 177,267 | 15.7 s |
| Long | Continue | 137,002 | 43,222 | 15.5 s |
| Long | Fork | 136,427 | 43,797 | 59.0 s |
| Long | Fresh handoff | 3,588 | 176,636 | 21.7 s |

These times exclude shared planning. That version of the comparison generated
written handoffs within the planning turn, so the table cannot isolate
translation time. The first long-history fork took 49.3 s and reported
135,960 uncached input tokens across its turn; the next two took under six
seconds each. A separate pinned-slot baseline ran two concurrent requests on
different slots: each evaluated its full ~14,400-token prompt, whereas a
same-slot follow-up reused 14,409 tokens and evaluated 23. Logical session
lineage and physical cache reuse are distinct.

## Continuing unfinished work

Two disposable Git checkouts used four inventory files whose codes had to be
combined in a deliverable. Ozagia used a 12,000-token **artificial trigger** on
the larger-window backend to exercise the transition through the normal terminal
workflow. Independent file checks found the expected outputs in both runs and
no changes to the inventories. Both journals linked distinct sessions under
the original attempt.

| Route | Observed successor behavior | Translation turn |
|---|---|---:|
| Fresh handover | Preserved the first edit, reused the four codes from the handover, and made the remaining edit. | 9.8 s |
| Re-fork from planning checkpoint | Verified both outgoing worker edits without rewriting them. | 10.5 s |

The re-fork arm tested continuity into verification; the outgoing worker had
already made both edits. Both translation turns exceeded the artificial 12K
setting (reported peaks of 18,510 and 19,923 tokens) and succeeded because the
real model window was much larger. These runs show that a step's observed
occupancy can lag the tool results that will be included in the translation
turn. They do not establish a safe reserve near the provider limit.

## Qualification attempt

The [qualification runner](../../src/ozagia/eval/context_continuity.py) prepared
an append-only receipt and a later approval that superseded the draft label in
the plan. All four routes started with the same saved checkout and were checked
for the exact output, an unchanged receipt, and one successful edit. The
short-history condition verified only the fresh handover:

| Route | Verified | Execution (excludes shared setup and translation) | Peak input |
|---|---|---:|---:|
| Continue | No | 6.9 s | 3,164 tokens |
| OpenCode summary compaction arm | No | 54.4 s | 2,963 tokens |
| Fresh handover | Yes | 13.7 s | 3,470 tokens |
| Re-fork plus handover | No | 8.3 s | 3,448 tokens |

The handover translation took 6.8 seconds. This first run recorded failed
checks but not the mismatched output, and did not independently confirm that
the compaction arm installed a summary. The runner now reports those diagnostics.
The large-history arm could not establish its saved state: the endpoint returned
HTTP 503 (`Loading model`) during a service restart. A retry could not connect
after the production gateway was stopped. No near-limit result was obtained,
and the model/backend pair is not qualified for automatic handovers.

## Retest with live prefix reuse enabled

The deployed `bce42efb5-live-prefix` build was tested without changing its
configuration. A direct probe primed slot 1 and sent two divergent continuations
concurrently to slots 2 and 3. All answers matched. Slot 2 reused 14,411 tokens
from slot 1 and evaluated 22 (1.39 s end to end); slot 3 evaluated all 14,434
tokens (4.63 s). The donor remained usable: its follow-up evaluated 23 tokens.
Before the change both children prefetched their full ~14.4K prompts. The
live server journal confirmed the slot 1 → 2 transfer; it did not report one
for slot 3. This test did not identify why the second slot missed.

A direct request also restored the existing 1,536-token disk entry on a slot
with no matching resident prefix. The suffix required 298 tokens of prefill,
versus 1,834 with caching disabled, and both requests returned the same text.
The journal recorded 170 ms loading the snapshot. Under concurrent test load
the disk-hit request took 3.32 s end to end versus 1.14 s for the subsequent
cold request; this was not an isolated timing comparison.

In the updated OpenCode fork comparison, five of six routes verified. The
short-history fork made an incorrect API edit. All long-history routes
verified, but the first fork evaluated 135,765 uncached input tokens and took
49.3 s on its own. The next two forks each started with 41 uncached tokens.
There were no cross-slot live-prefix events attributable to the OpenCode runs.
Over the long-history route as a whole, continuing took 14.6 s, forking 61.7 s,
and fresh handover 73.3 s including the now-separately measured 48.7 s
translation. These are observations of one run per condition.

The rerun on the updated endpoint-retention runtime verified all six arms. For
the short frame, continue and fork each took about 40.8 s; fresh handover took
106.2 s plus a 34.9 s translation. For the long frame, continue took 19.7 s,
fork 58.8 s, and fresh handover 26.8 s plus a 141.5 s translation. The long
fork began with 135,359 uncached tokens; the next fork steps reused the warmed
prefix. All independent file checks passed. The first direct cross-slot probe
against this runtime also showed both children reusing 14,411 tokens; the
endpoint-retention changes therefore fixed the earlier second-child miss in
that probe, though the OpenCode fork arm still paid its initial prefill.

The short qualification fixture produced the approved label but omitted the
required final newline in the continue, summary compaction, and fresh handover
arms. The re-fork left the result untouched. The exported compaction session
contained nine compaction markers under the forced benchmark setting. The
initial long qualification input rendered to 202,143 tokens and was rejected
against the 196,608-token context cap; it did not test handover under pressure.

### Calibrated near-limit run

At 9,000 appendix rows, the outgoing session used 172,137 input tokens. The
tools-off translation preserved the late approval in 3.3 s at 172,485 input
tokens, leaving 7,739 tokens after the 16,384-token output reserve. The stale
workspace and oversized fresh-package checks both passed.

| Route | Exact file check | Execution | Peak worker input |
|---|---|---:|---:|
| Fresh handover | Failed: missing final newline | 6.8 s | 2,813 |
| Re-fork plus handover | Passed | 62.3 s | 174,279 |
| OpenCode summary compaction | Passed | 43.5 s | 2,810 |
| Continue | Failed: extra final newline | 5.8 s | 174,198 |

All four delivered the approved label and preserved the receipt. The re-fork
started with 171,675 uncached tokens. The benchmark ran that route for
comparison even though the production fit estimate would have rejected it:
the fixed fixture fit, but it did not leave the default execution reserve.
One scripted state transition at this occupancy does not qualify automatic
triggering or validate the reserve for unknown remaining work.
