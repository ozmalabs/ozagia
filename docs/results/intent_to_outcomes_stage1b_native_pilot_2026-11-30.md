# Intent-to-outcomes Stage 1B native pilot evidence

Pilot evidence captured 2026-11-30; audit addendum 2026-12-01. Status:
**local effect and recovery slice demonstrated; provisional Stage 1B exit passed
for implementation progression; empirical characterization remains open**.

## Change under test

Added `ozagia outcomes effect-local` in `src/ozagia/outcomes_cli.py`. It
applies one explicit workspace-relative edit through `EffectAdapter` and
`ozagia.edit.txn`, bound to a running attempt, current intent revision, base
SHA-256 and local grant epoch. It does not require the optional host capability
or a Dev Manager service. The existing `effect` command retains its host
capability semantics.

Focused checks:

```text
PYTHONPATH=src python3 -m pytest \
  tests/test_outcomes_cli_validation.py::test_cli_applies_local_effect_without_host_capability \
  tests/test_outcomes_host_client.py::test_outcomes_cli_help_distinguishes_views_from_host_effect \
  tests/test_outcomes.py::test_run_local_effect_once_applies_one_file_and_records_effect \
  tests/test_outcomes_effects.py -q --tb=short
15 passed in 1.10s
```

The broader outcomes regression command then passed:

```text
PYTHONPATH=src python3 -m pytest \
  tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_e2e.py \
  tests/test_outcomes_effects.py -q --tb=short
27 passed in 2.97s
.venv/bin/ruff check src/ozagia/outcomes_cli.py src/ozagia/cli.py \
  tests/test_outcomes_cli_validation.py
All checks passed!
```

The CLI refusal tests also cover a stale target base (no overwrite; an
`intended` then `failed` receipt) and a revoked local grant (no write and no
effect receipt).

An offline OpenCode harness fixture also passes: a deterministic stub receives
the prompt through `ozagia agent` and executes the explicitly scripted
`effect-local` operation inside the harness workdir. This proves the launch
environment can carry the native operation without a Dev Manager service. The
stub does not interpret the prompt or invoke a model, so it is not evidence of
a real conversational run.

Combined verification:

```text
PYTHONPATH=src python3 -m pytest \
  tests/test_harness_opencode.py \
  tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_e2e.py \
  tests/test_outcomes_effects.py \
  tests/test_outcomes_reachability.py -q --tb=short
121 passed in 34.55s
.venv/bin/ruff check src/ozagia/outcomes_cli.py src/ozagia/cli.py \
  src/ozagia/core/outcomes/reachability.py \
  tests/test_outcomes_cli_validation.py tests/test_harness_opencode.py \
  tests/test_outcomes_reachability.py
All checks passed!
```

## Disposable checkout run

- Checkout: `/tmp/ozagia-stage1b-pilot-v2-20261130`
- Checkout `HEAD`: `09c41f4bd0cfec9cfa29bda8a112baa8be5e4a22`
- Intent: `stage1b-native-cli-replacement-v2-20261130`
- Attempt: `attempt-433145976a47a8f3`
- Target: `src/ozagia/outcomes_cli.py`
- Effect key: `stage1b-native-cli-edit-v2-20261130`
- Base SHA-256: `4a3ebdf4f6a478a9faa5b321b65a74560103543c78297618364cf0e88f0b1193`
- Applied SHA-256: `e0aa48684c34ac7af1d17240e84a4931ba3d982500492c590a83d33317d00a68`
- Effect receipt: `or-00000005-a53e21e28e81`
- Validation evidence: `or-00000006-31bf21af5249`
- Validation checks: `git_diff_check=passed`, `python_ast_parse=passed`; freshness
  was `current`.
- Replay from a later CLI process returned `duplicate=true`; the edit was not
  applied a second time.
- A required `stage1b-operator-review` gate was recorded as pending. The CLI
  list reports `waiting_decision` and that gate as the blocker, matching the
  journal state. The disposable clone and its `.ozagia` journal retain the
  exact diff, receipt, validation evidence and backup.

This is a manual native effect run with a deterministic exact-text proposal,
not a model call or proof of the conversational harness path. No live model,
external service or Dev Manager app was called. At the time of the initial
pilot run, no operator decision had been recorded. The later human approval
and finalization are recorded below.

## Stage 1B work still required

The run proves a bounded local edit, validation, process restart/reopen and
safe replay. It does not yet prove the full Stage 1B exit:

- The 2026-12-02 HyperQwen run below demonstrates a conversational path through
  the supported graph-mode harness. It is a synthetic isolated coding task,
  not the Ozagia-managed change-and-review pilot: no outcomes intent, gate,
  decision or canonical journal receipt was created for the task.
- Attention, interruptions, elapsed time, and idle/peak process memory have
  not been measured against a usable baseline. Local measurement primitives
  now exist. A deterministic stub-only harness resource sample is recorded
  below, but no operator/native-model pilot values have been recorded.
- A 2026-12-01 measurement audit found no further valid attention evidence
  that can be collected without a human operating the workflow. Operator
  events cannot be inferred from elapsed wall time or synthetic records. The
  existing stub process samples are not a comparable integrated workflow
  memory baseline; Stage 0 has no such baseline, and the historical process
  topologies are not comparable.
- One pre-registered local HyperQwen paired-frame smoke and a single
  A-style held-out run were completed on 2026-12-02. The small synthetic
  comparison and its limits are recorded in the [frame-smoke report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md).
  It is not an Ozagia-managed outcome or an adequate Stage 3 empirical exit;
  replicated tasks, an independent held-out set, and the first three real
  outcomes remain open.

### Local HyperQwen native-harness smoke (2026-12-02)

The supported graph-mode harness was exercised against the existing local
HyperQwen service documented in `/home/matt/code/setup/services/hyperqwen/README.md`:
the authenticated OpenAI-compatible endpoint at `127.0.0.1:18020/v1`, model
`qwen3.8-27b` (Swift 1.5 Qwen3.8-27B). The API key was read directly from its
mode-600 local key file and was not included in logs or artifacts.

In an isolated disposable project, the model inspected a broken `add()`
function, proposed an edit, ran the project's two unit tests successfully,
and returned a final report. The run took 6.536 seconds: five model turns,
six tool calls (one glob, three reads, one edit and one shell command), five
graph-intent handled calls, zero fallbacks, and 8,287 input / 636 output
tokens. The tests were rerun successfully after the harness completed. No
target repository files were touched.

Sanitized artifacts are under `/tmp/ozagia-hyperqwen-graph-smoke.C7FAeM/`.
The `summary.json` SHA-256 is
`b98beb802f2b0737b339b9584f4397902075b48e28d6500b1ef45aae2804d4fb`; the
`transcript.jsonl` SHA-256 is
`e1a1ebb3e925d8eee7264174d1a549f82fc2a94167063a41b4143a5e0df04c15`.

This corrects the earlier mistaken identification of a separate Ollama model:
the test used the local HyperQwen 3.8 27B service. It demonstrates that the
native harness can complete a small synthetic coding task with this local
model. It does not exercise Ozagia's outcomes journal, review gate, or
operator decision for that task; it is not one of the first three real
Ozagia outcomes or a memory/attention baseline. It is separate from the
paired-frame pilot below and does not itself show a frame effect.

### Pre-registered local HyperQwen paired-frame smoke (2026-12-02)

The local native eval driver completed an interleaved three-run-per-frame
comparison using fresh worktrees from one pinned commit. Frame A included
legacy-caller evidence that an explicit `timeout=0` means no timeout; Frame B
omitted only that evidence. The prediction and test digests were recorded
before dispatch. All six visible checks passed, but the hidden zero-value
criterion passed **3/3 in A and 0/3 in B**. A single pre-registered A-style
retry-default transfer check passed both visible and hidden zero tests. No
rescue prompts were used. Full details, trial times, registrations and hashes
are in the [paired-frame smoke report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md).

This is the first model-backed paired-frame pilot in this evidence set. It
provides a useful local signal that the missing caller context changed
handling of this edge case and that visible tests alone did not expose the
difference. It does not establish causality or stable behavior: there is one
synthetic task, three trials per frame, the endpoint sampling default is
unknown, and the held-out task shares the same falsy-value pattern. It created
no outcomes-journal intent, gate, operator decision or effect receipt, so it
does not close the first-three-real-outcomes characterization or the Stage 3
expertise experiment. The local run was explicitly authorized by the user and
used `--live` with `OZAGIA_EVAL_LIVE=1` against HyperQwen only.

The same disposable checkout also exercised the local CLI refusal paths:

| Case | Result | Target protection |
| --- | --- | --- |
| Changed base | exit 2, `outcomes.stale`; journal recorded `intended` then `failed` | The external `value = 9` content remained untouched. |
| Revoked grant | exit 2, `outcomes.effect_revoked`; no effect receipt | The target remained at `value = 1`. |
| Revised intent after attempt start | exit 2, `outcomes.stale`; no effect receipt | The target remained at `value = 1`. |

These are additional isolated checkout runs in the same clone, under separate
intent IDs. The positive applied/replay intent was subsequently approved and
finalized as described below.

## Uncertain-effect reconciliation run

A separate temporary workspace exercised the ambiguous-write recovery path.
The injected writer completed the atomic replace and then raised an error, so
the journal retained `intended` → `uncertain`. After reopening the journal, a
separate `python -m ozagia.outcomes_cli reconcile` process supplied the current
target SHA-256 and explicitly selected `applied`. The CLI verified the digest,
appended the resolution without rewriting the target, and a repeated command
returned a duplicate receipt.

- Intent: `stage1b-uncertain-reconcile-v1`
- Revision: `cf7f6ec95a0da2f3fb0785720eefd3d687c12b6176ab2e49cff2e66760008a7f`
- Attempt: `attempt-cbd7d9a0f2050192`
- Effect key: `stage1b-uncertain-effect-v1`
- Base SHA-256: `585c93666fcb046b7b264d3fa73202aa2a38254ae82a4b3ba19e873c2d5a9886`
- Observed new SHA-256: `69ef4f409b530264b0da21ad4054978ada08895c93631a0da1957e2a10b592b5`
- Reconciliation receipt: `or-00000006-5a660c20fea4`
- Final history: `intended`, `uncertain`, `reconciled`
- Replay: `duplicate=true`; target bytes stayed unchanged during reconciliation.

This closes the isolated uncertain-effect reconciliation and restart/replay
exercise. It is separate from the reviewed positive outcome and does not
change the live-model or remaining Stage 1B exit gaps.

The historical comparison's Dev Manager source-pin discrepancy is separate
and limits quantitative comparison only. Dev Manager is not a Stage 1B
runtime or delivery dependency.

## Measurement limits and next protocol

The OpenCode harness and evaluation timing parser can report machine-run
duration, tool spans and token counts. They do not measure operator attention,
review time or context-regain effort. Current peak-RSS metrics cover the
evaluator process rather than the full harness/daemon/OpenCode process tree.
The CLI now offers `ozagia agent --sample-process-tree`, which captures the
CLI process tree from immediately before harness setup through cleanup and
writes the retained log artifact `process_tree.json`. It records an initial
pre-run sample and one-second samples, capped at 3,600. Use separate runs for
repeated idle-to-cleanup measurements and report median/range before claiming
a memory comparison; the current samples are not those runs. Do not combine
the option with `--clean-logs`. Run start/end, human decisions, interruptions,
rescue steering and context-resume time still need a separate operator event
log.

### Deterministic offline harness sampler check

Three isolated disposable Git fixtures ran `ozagia.harness.opencode.run_agent`
with the scripted OpenCode stub. The stub was deliberately held and the harness
timed out at 0.6 seconds; no model or external service was used. The sampler
root was the Ozagia harness worker, with ten samples 0.12 seconds apart. This
checks process-tree observation and gives a stub-only resource envelope; it is
not a completed workflow, production-model measurement, idle-to-cleanup run or
comparison with Dev Manager.

Environment: checkout `HEAD` `09c41f4bd0cfec9cfa29bda8a112baa8be5e4a22`,
Python 3.14.8, Linux 6.8.0-147-generic x86_64. Peak process count was 3 and
peak threads were 6 in all three runs.

| Metric | Run 1 | Run 2 | Run 3 | Median | Range |
| --- | ---: | ---: | ---: | ---: | ---: |
| Peak RSS (bytes) | 70,725,632 | 70,746,112 | 70,725,632 | 70,725,632 | 70,725,632–70,746,112 |
| Peak PSS (bytes) | 46,480,384 | 46,496,768 | 46,499,840 | 46,496,768 | 46,480,384–46,499,840 |

Three or four trailing samples per run had RSS/PSS unavailable after child
processes exited. The observed cgroup peak was 45,405,188,096 bytes and is
excluded because it reflects the shared enclosing cgroup, not this workload's
attributable memory. Human attention, interruptions, context recovery and
idle-to-cleanup process memory remain unmeasured.

`src/ozagia/core/outcomes/measurements.py` now provides bounded, typed
operator-measurement events for run starts/finishes, decision requests and
records, interruptions, resumes and rescue steering. It appends only through
`OutcomeStore.append_event`, pins each event to the current intent revision,
uses stable idempotency keys, and derives summaries from the same journal.
`src/ozagia/eval/process_tree.py` adds bounded Linux `/proc` sampling for a
process tree's RSS, PSS, thread count and available cgroup memory peak. Neither
primitive is retroactive evidence: the operator still needs to record a real
pilot, and repeated idle-to-cleanup samples are required for a memory
comparison.

Existing eval arms compare retrieval configurations, not the plan's controlled
initial-frame/scaffold hypothesis. Pin input/frame/scaffold digests and the
prediction before a run; hold tools and verification constant across matched
cases and retain one held-out change. Fresh model runs remain approval-gated.

## Review-deadline projection fixture

`src/ozagia/core/outcomes/reachability.py` adds a bounded hypothetical
projection with a fixed action menu. It distinguishes renewed verification,
reviewer availability, timely reviewed delivery, missed deadlines, inadmissible
review bypass and `unknown` when the projection is truncated or reviewer
availability is unknown. Its output explicitly carries no execution state or
evidence references.

Focused verification: `PYTHONPATH=src python3 -m pytest
tests/test_outcomes_reachability.py -q --tb=short` reported **19 passed**;
Ruff passed for the module and its test. This remains fixture logic: its
two deadline classifications are compared with disposable journal histories
and linked validation evidence. It is not yet a projection over live journal
rules or a realised operator pilot outcome.

## Updated focused verification

```text
.venv/bin/python -m pytest \
  tests/test_harness_opencode.py tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_e2e.py tests/test_outcomes_effects.py \
  tests/test_outcomes_reachability.py tests/test_outcome_measurements.py \
  tests/test_process_tree.py -q --tb=short
133 passed in 33.58s
.venv/bin/ruff check src/ozagia/outcomes_cli.py \
  src/ozagia/core/outcomes/reachability.py \
  src/ozagia/core/outcomes/measurements.py src/ozagia/eval/process_tree.py \
  tests/test_harness_opencode.py tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_reachability.py tests/test_outcome_measurements.py \
  tests/test_process_tree.py
All checks passed!
git diff --check
passed
```

```text
.venv/bin/python -m pytest -q
7,595 passed, 30 skipped, 8 warnings in 755.61s (2026-12-01)
```

The eight Python 3.14 warnings are `multiprocessing` fork deprecations from
concurrent-process tests. `overview --check` reports that the regenerated
`REPO_SHAPE.md` stable shape matches; only local snapshot/HEAD/render metadata
differ (`environment_diff`).

Repository-wide `.venv/bin/ruff check src tests` still reports four existing
unused-import/unused-local findings in unrelated Dev Manager integration tests;
Ruff passes for the changed implementation and test files listed above.

## Optional host-signature dependency

Ed25519 imports now occur only when verifying a signed host binding. Local
outcomes imports, journal work and CLI operations work without `cryptography`;
host-bound verification rejects the operation with an explicit install hint if
the package is missing. The `outcomes-host` optional extra declares the
dependency, and `dev` includes that extra for signature tests.

Verification after this change:

```text
.venv/bin/python -m pytest \
  tests/test_outcomes.py tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_e2e.py tests/test_outcomes_effects.py \
  tests/test_outcomes_host_client.py tests/test_outcomes_dev_manager_contract.py \
  tests/test_outcomes_dev_manager_evidence_http.py \
  tests/test_outcomes_dev_manager_evidence_import.py \
  tests/test_outcomes_validation_argv.py tests/test_outcomes_view.py \
  tests/test_outcome_measurements.py tests/test_outcomes_reachability.py \
  tests/test_dev_manager_host_effect_integration.py -q --tb=short
255 passed, 2 skipped in 18.31s
```

The suite includes subprocess smoke coverage with cryptography imports blocked:
local journal/CLI operations still work, while signed host-pin verification
fails closed with the optional-extra guidance.

## Explicit reconciliation CLI verification

Added `ozagia outcomes reconcile` as the operator-facing path for an uncertain
local effect. The `applied` resolution requires an explicit SHA-256, and the
adapter verifies that the current target matches it before recording. The CLI
never calls the edit transaction during reconciliation; an idempotency retry
returns the same journal receipt. A test covers missing/stale digest refusal,
restart before the CLI invocation, unchanged target bytes and duplicate replay.
The disposable run above records the resulting journal IDs and hashes.

Combined outcomes/harness verification after this addition:

```text
.venv/bin/python -m pytest \
  tests/test_outcomes.py tests/test_outcomes_cli_validation.py \
  tests/test_outcomes_e2e.py tests/test_outcomes_effects.py \
  tests/test_outcomes_host_client.py tests/test_outcomes_dev_manager_contract.py \
  tests/test_outcomes_dev_manager_evidence_http.py \
  tests/test_outcomes_dev_manager_evidence_import.py \
  tests/test_outcomes_validation_argv.py tests/test_outcomes_view.py \
  tests/test_outcome_measurements.py tests/test_outcomes_reachability.py \
  tests/test_dev_manager_host_effect_integration.py \
  tests/test_harness_opencode.py tests/test_process_tree.py -q --tb=short
339 passed, 2 skipped in 51.41s
```

## Advisory suggestion and accepted review gate fixture

A deterministic journal fixture now records the current commitment and an
advisory suggestion to seek another review. The suggestion itself creates no
gate, so the committed work dispatches and the scoped view has no pending
decision. A separate acceptance event installs a required gate; the view then
shows that gate as the blocker and finalization is refused until approval.

The fixture pins the expected action menu and delivery forecast before review.
It records the review request and a two-tick decision duration through the
journal-backed measurement API, approves the exact gate, and finalizes the
validated outcome at the forecast delivery tick. The projection includes an
inadmissible review-bypass option. This covers deterministic state and evidence
flow; it is not a graphical Home UI or a live operator/model run.

## Changed-base verification-frame fixture

A second deterministic fixture records a current-validation frame and the same
target after a concurrent base change. The first validation then reports
`freshness=stale`; the journal pins both frame records to the same intent
revision and links the stale and renewed evidence. With review/delivery effort
held fixed, the stale frame projects two additional ticks for renewed
verification. The fixture then applies the intended edit against the changed
base, records fresh passing validation, installs and approves a required review
gate, and finalizes at the updated projected deadline. The fixed action menu
continues to classify review bypass as inadmissible.

This validates stale-evidence renewal and the forecast path through an actual
fixture outcome. It is separate from the model-backed paired-frame smoke
recorded above and does not add to that experiment's sample.

## CLI view and canonical journal reconciliation

Reopened the disposable pilot journal and independently projected the scoped
intent through the outcomes view. The view and journal agree on
`waiting_decision`, the pending `stage1b-operator-review` gate
(`or-00000007-8461e18dcf78`), and the validation evidence reference
(`or-00000006-31bf21af5249`). The journal retains the `intended` and `applied`
effect events, with no decision recorded. The view's next operation is
`decision.record`; `intent.satisfy` is unavailable while the required review is
pending. This direct comparison passed against the existing checkout at
`/tmp/ozagia-stage1b-pilot-v2-20261130`, without mutating its journal or target.

This closes the pilot's CLI-view-to-journal consistency check for status,
blocker, evidence and gated operation availability at the pending-gate state.
The later decision and outcome finalization are recorded below.

## Successful offline harness idle-to-cleanup sample

Three fresh disposable Git fixtures completed the supported OpenCode harness
with the deterministic stub and no model or external service. A local Python
driver sampled its own descendant process tree every 0.2 seconds across an
idle interval, the harness run and post-run cleanup. Each run retained four
idle samples, two active samples and five cleanup samples (11 total); all
harness runs exited successfully. The sample includes the Python driver and
its harness descendants, so the idle level includes measurement/import
overhead. It is a stub-only local envelope, not the production model footprint,
an operator-attention measure or a comparison with the historical baseline.
Stage 0 explicitly records that no integrated workflow memory baseline was
measured; its ambient Dev Manager service, Ozagia daemon and separate OpenCode
processes are different topologies and cannot be summed or treated as the
comparison arm.

| Metric | Run 1 | Run 2 | Run 3 | Median | Range |
| --- | ---: | ---: | ---: | ---: | ---: |
| Idle RSS median (bytes) | 38,307,840 | 39,018,496 | 39,030,784 | 39,018,496 | 38,307,840–39,030,784 |
| Active peak RSS (bytes) | 64,995,328 | 65,572,864 | 66,007,040 | 65,572,864 | 64,995,328–66,007,040 |
| Active peak PSS (bytes) | 44,638,208 | 45,004,800 | 45,498,368 | 45,004,800 | 44,638,208–45,498,368 |
| Active peak process count | 2 | 2 | 2 | 2 | 2–2 |
| Active peak threads | 6 | 6 | 6 | 6 | 6–6 |

Post-run cleanup RSS peaks were 39,018,496, 39,030,784 and 39,030,784 bytes.
Together with the earlier timed-out stub sample, this verifies the sampler
across both a completed deterministic harness run and a bounded timeout. It
does not close the requirement to compare idle/peak memory for a real operator
pilot against a usable baseline.

## Operator approval and pilot outcome finalization

On 2026-11-30, the operator approved the exact isolated pilot diff in response
to the review request. The decision was appended to the same outcomes journal
against the current revision, gate, exact action digest, target, expected base
and validation evidence:

- Gate: `stage1b-operator-review`, record
  `or-00000007-8461e18dcf78`.
- Approved decision: `or-00000023-18a1e2530218`.
- Validation evidence: `or-00000006-31bf21af5249`, current for the approved
  artifact digest `e0aa48684c34ac7af1d17240e84a4931ba3d982500492c590a83d33317d00a68`.
- Attempt finish: `or-00000022-642e829261b3`, outcome `succeeded`.
- Final outcome: `or-00000024-63bf6f6109f2`, status `satisfied`, bound to the
  approved decision and evidence.

Reopening the journal after these writes shows intent and view state both
`satisfied`, the approved gate, the linked current evidence, and no blocker.
The bounded measurement log records one `decision_requested` and one
`decision_recorded` event. Active review duration remains unknown; elapsed
waiting time is not treated as attention time. This completes human review and
finalization for this isolated local outcome only.

Empirical characterization remains open. The supported conversational
harness has been exercised with both a deterministic stub and the local
HyperQwen model on synthetic tasks; the separate paired-frame pilot is
reported above. Operator attention/interruption and context-regain comparisons
remain unmeasured, no comparable integrated workflow memory baseline exists,
and the pilot is too small to establish a stable frame effect. Future live
model runs remain approval-gated. These are open characterization items, not
evidence of measured productivity gains.

## Provisional progression decision — 2026-12-01

Following the operator's direction to establish a usable starting point from
available evidence and revise it through use, Stage 1B passes provisionally
for local/offline implementation progression. The verified local outcome,
review decision, effect recovery/refusal cases, view/journal reconciliation,
offline harness wiring and test evidence are sufficient to begin Stage 2
implementation. This is not a completed empirical productivity evaluation.

The [provisional starting baseline](intent_to_outcomes_starting_baseline_2026-12-01.md)
separates measured facts from estimates and unknowns. In particular, the
historical 77.68-second task-creation-to-branch and 88.23-second
task-creation-to-draft-PR values are timing spans, not operator attention
measurements; the recorded four attention points cannot be attributed wholly
to the operator. Prior developer studies motivate resumability measures but
do not supply Ozagia-specific targets. The first three real Ozagia outcomes
form a calibration checkpoint; they are not a powered experiment.

Live model/external operations retain their opt-in and approval gates. The
operator can revise the baseline after use without a migration that replaces
the outcomes journal or creates another canonical workflow writer.
