# Local inference mesh pilot — 22 December 2026

The split runner executed two dependent assignments from clean `f51a193f`
checkouts: a read-only managed registry summary and a unified status section.
Only the isolated journal was updated. A local Glimmer offer used explicit
zero marginal token rates, one slot, an operator-provided 80 tokens/s and
1 s first-token estimate. The pilot supplied a single-model catalog and
task-specific code/tools requirements. Work IDs came from the ready queue.
The verifier was a separate process in a read-only network-isolated sandbox.

| Run under `.worker-recovery/qwen-build/opencode/` | Result |
| --- | --- |
| `live-batch-00ftrwwi` | Blocked at attempt limit after three XML reads were emitted together. Offline replay recovered all three after the parser change. |
| `live-batch-lijfjnyl` | Passed the initial verifier; inspection found raw exception text. |
| `live-batch-6l5b35k_` | Passed redaction checks; inspection found a changed public signature. |
| `live-batch-ehb9kir9` | Passed signature checks; 122/126 prior tests passed. Null formatting and line format differed; two tests expected raw exception text. |
| `live-batch-qgfai9nb` | Final verifier checked signature, strict flags, partial and missing data, old and null reports, formatting, redaction, schema and lint. The initial status edit failed. The automatic retry passed and a new process reproduced the milestone and incident state. |

The final run consumed 40,648 reported input tokens, 4,931 output tokens
and 79.387 s summed worker time across all attempts (8.428 s low, 37.524 s
low, 33.435 s medium). The original independent suite passed 124/126. The
two earlier unavailable-state tests required raw exception strings. Changing
those expectations in the acceptance copy to require a fixed generic message
and forbid the raw string gave 126/126. No worker candidate was integrated.

The `comparison.json` replay uses the three observed token pairs as demand
and independent snapshots. All policies picked the only live offer. Adding
a **synthetic** higher-fit 150 tokens/s offer at $1/$2 per million input/output
tokens made highest-fit and fastest choose it three times ($0.050510 and
33.474 s estimated total); cheapest and default weighted stayed local
($0 marginal and 64.638 s estimated). This does not measure which model
would have solved the task. The local estimate understated actual worker time
by 14.749 s. Tool loops include multiple generations and tool overhead.
No learned graph was promoted. The workload and instructions changed between
runs, so these are diagnostic trials, not a controlled performance comparison.

### Replay of recorded forecasts

The original decisions in `live-batch-qgfai9nb` each estimated 101,000 ms
from the 8,000-token output limit, 80 tokens/s and 1,000 ms first-token prior.
The three forecasts totalled 303,000 ms against 79,387 ms of worker time.
The 64,638 ms figure above instead uses observed output tokens after execution.
The two module builds had a mean signed error of −78,024 ms; the one corrective
turn had an error of −67,565 ms. Neither group reached ten observations.

Pairing work IDs from `live-batch-ehb9kir9` and `live-batch-qgfai9nb` as a
diagnostic produced two ties under their respective verifiers. The latter
batch used 22,584 more input tokens, 2,755 more output tokens and 48,563 ms
more worker time including its retry. Different verifier requirements and
instructions preclude an inference about policy quality. No policy was promoted.
