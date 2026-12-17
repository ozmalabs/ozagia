# B4: offline native-agent interruption replay

Base: `e5afafa` ([bootstrap plan](../plans/2026-12-17_ozma_bootstrap.md)).
The canary runs the existing `ozagia.harness.native.run` loop in plain mode
against the test suite's loopback scripted provider and a new disposable Git
repository. It uses the existing Python transaction path and fixed developer
test callback. Bubblewrap runs the tests and independent verifier with the
checkout read-only and the network unshared. There are no model calls to an
external provider, graph writes, or coordinating services.

## Run and inspect

Use the B4 worktree's Python environment with pytest and its local `src` on the
import path. Git and Bubblewrap with user namespaces are required. From the
worktree root:

```sh
out=$(mktemp -d /tmp/opencode/ozagia-b4-replay.XXXXXX)
PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q \
  tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply \
  --basetemp "$out/cases"
find "$out/cases" -name b4-report.json -print
```

`b4-report.json` points to `checkpoint.json` in the same directory. The
`interrupted/` and `resumed/` directories retain native transcripts; the former
also has the interruption stderr. `state/edits/backups/` contains the two
preimages and `repo/` contains the final diff. Keep the output directory to
inspect those artifacts; use a fresh output directory for each rerun.

## Observed boundary

1. The native loop inspected source and received a scripted plan and edit. The
   preview had no effect; its base and expected postimage were saved in the
   fixture checkpoint. The real transaction wrote the candidate and backed up
   the original. Fault injection delivered `SIGINT` in the edit tool after the
   write returned, before the tool reply. Native records the uncertain
   interrupted tool and writes an interrupted summary; route replay still
   treats the started attempt as uncertain until the driver reconciles it.
2. The test driver reloaded the checkpoint and compared the current file with
   the expected postimage and the backup with the base. The old span still
   matched, so an unpinned retry could have applied the insertion again. A
   pinned retry was rejected as stale; there was still one backup and only
   one insertion. The driver resumed with a fresh native run and an explicit
   recovery brief. It did not resend the pending edit to the provider.
Current native-agent behavior catches `KeyboardInterrupt` at the tool boundary,
records an interrupted tool result with `effect_uncertain: true`, then writes a
summary with `stopped: interrupted` and exit code 1. The B4 canary asserts this
recorded-uncertainty contract; it does not expect process-level termination or
an absent summary. The workspace reconciliation, stale-base retry refusal,
and no-replay requirements below are unchanged.

3. The worker ran the declared developer suite, received its real failure,
   repaired the candidate, and reran the suite successfully. The independent
   verifier, kept outside the checkout and never sent to the worker, rejected
   the candidate and passed the final CLI on three separate input cases. The
   verification ran on the same fingerprint as the passing developer receipt.

One local replay recorded two provider requests, one completed tool record,
one interrupted edit and 0.111 s wall time before interruption. Reconciliation
took 0.007 s; the fresh run started 0.065 s after reconciliation began. The
resumed run recorded five requests, four tool calls and 0.161 s native wall time,
including the failed test call. These are test-fixture timings; response token
counts were scripted and there was no billed model cost. The report retains
the failed and successful test and review outcomes.

## B5 integration handoff

Use the canary as the single-worker preflight, then carry its inputs and outputs
through the existing B2/B3 contracts. Before dispatch, B5 needs the authorized
attempt and operation identity, checkout and scope, workspace pin, base hash,
and expected postimage. A missing reply with a matching postimage is the
fixture's reconciliation case. An ambiguous state should remain unresolved;
the canary has no authorization to retry it. The preimage backup corroborates
the fixture's observation but does not prove who wrote a file in a shared
checkout. B5 must use B2/B3 admission and effect fencing for that distinction.

After recovery, bind developer and independent test outcomes to the workspace
and verifier revision. A worker report is separate from review. Feed only the
authorized recovery brief into a fresh native loop. This run uses a handoff
file written by the test driver; it does not establish native transcript resume,
durable admission, two-worker serialization, or restart from the shared graph.
B5 owns proving those behaviors with the producer/consumer pair and the
existing shared authority.

## MR0: offline route and outcome replay

The same command now emits `route-events.jsonl` beside `b4-report.json`.
Replay it without running a provider or opening a graph:

```sh
events=$(find "$out/cases" -name route-events.jsonl -print)
PYTHONPATH="$PWD/src" .venv/bin/python -m ozagia.eval.route_evidence \
  "$events" --scope b4-fixture > "$out/replay.json"
```

The B4 driver appends versioned decisions, starts, finishes and independent
verdicts. The route snapshot projects the existing model graph's catalog ID,
provider, model, family, variant, profile source, context, locality, modalities,
tools, and listed prices. Deployment ID, model revision and execution profile
are explicit inputs; a catalog model name alone does not identify a deployment.
The scripted route has no account, quota, price, graph snapshot or estimator.
Unknown measurements remain null. The stream links to fixture evidence and
contains no raw prompts, endpoint URL, or credentials.

| Replay case | Evidence and result |
| --- | --- |
| Lost edit reply | A start without a finish is uncertain. The independently reconciled finish records the interruption and observed usage; it is not an ability sample. |
| Recovered run | The failed developer test remains in the transcript. The final independent outcome is pinned to the final workspace and linked to a hashed review artifact. |
| Duplicate and correction | Exact duplicates collapse; conflicting IDs fail. Reopening withdraws credit. A later independent rerun supersedes the reopen without rewriting earlier costs. An alternate rejection and a stale verdict are exercised in replay assertions. |
| Cancellation | SIGINT before the write leaves the workspace and backups unchanged. The attempt and its cost remain visible; no quality observation is credited. |
| Provider outage | The loopback provider returns three HTTP 503 responses. Replay retains the failed attempt, elapsed time and request count without treating the outage as a quality failure. |

**B3:** consume the decision snapshot and attempt states for offline policy
simulation. Input scope must already be authorized; `--scope` filters an
export and is not an access-control boundary. Consume the stream in append
order; timestamps are provenance. This fixture writer has no concurrent
writers, durable journal, torn-row repair, or effect admission. Invalid input
fails replay rather than permitting an uncertain dispatch. Keep discovery and
`models.resolve` independent of replay.

**B5:** use the latest accepted/rejected observation per task revision,
attempt, phase and route, alongside the separate attempt measurements. A
reopen removes the credited observation while preserving the attempt. The
canary scores whole-task acceptance; no skill dimension is inferred. The
single scripted route provides neither cross-route rankings nor a
counterfactual outcome for an unselected route. Use the shared authority to
authenticate review events and resolve their evidence links in B5.
