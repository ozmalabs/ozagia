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
   write returned, before the tool reply, leaving no edit record or native
   summary for the interrupted attempt.
2. The test driver reloaded the checkpoint and compared the current file with
   the expected postimage and the backup with the base. The old span still
   matched, so an unpinned retry could have applied the insertion again. A
   pinned retry was rejected as stale; there was still one backup and only
   one insertion. The driver resumed with a fresh native run and an explicit
   recovery brief. It did not resend the pending edit to the provider.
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
