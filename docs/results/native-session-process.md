# Native Sessions: worker process death and checkpoint recovery

To use a child process in the UI, run `ozagia-workspace --demo --process-worker --section sessions`.
Start **Total ledger**, confirm and choose **Allow once and checkpoint**. Select
**Restart sandbox worker** and confirm. After replacement, choose **Restore
checkpoint and continue**, confirm and grant fresh read consent. The worker
resumes from 100 and reaches 155. The default demo still runs in process.

`ozagia.native_session_process.process_controller(stack)` runs the native
Sessions controller and bridge in the parent. A spawned Python child owns
the Unix socket, fixture service, consent decision and deterministic runner.
The parent owns a fresh temporary directory for the lifetime of the exit
stack. Only the first child seeds it. The normal UI keeps its existing
in-process fixture.

The controller uses the existing socket protocol for service requests.
A private pipe carries the fixture-only controls, consent snapshots and
per-process observations. `reopen(restart=True)` kills and joins the worker,
removes the stale socket, and starts another interpreter in the same sandbox.
The replacement signals readiness after checking the saved records for
migration. Closing the stack reaps the last child and removes the directory.

## Evidence

The process tests drive Start, review, checkpoint, restore and permission
rows through the parent controller. They check the child's SIGKILL exit
status and replacement PID. Both grammar and ledger run with untouched v2
records and with v1 records reconstructed while the first worker is dead.
The latter exercise the replacement's v1 → v2 migration. No historical
binary is required.

* Before death, the ledger processes entries `[0, 3)` from zero, saving 100.
  After confirmation the new turn waits for permission. The original turn's
  permission cannot authorize it. Fresh approval reads the bounded input
  again, validates identity and digest, then processes `[3, 6)` from 100
  to reach 155. Grammar checks the equivalent character ranges.
* Repeating approval and replaying both turn IDs after another restart
  produces no extra work or turns. Denial produces no read. Death while
  awaiting fresh consent leaves the checkpoint consumed and no result.
* Changing the file before migration leaves the old record untouched and
  hides restore. A same-length change after confirmation fails on the
  authorized read before any suffix processing.

The observations cover reads and calls to the counting or summing function.
They are held in each worker's memory and inspected before killing it.
This tests recovery at saved boundaries; it makes no exactly-once guarantee
for a crash during a write or an external side effect. The harness uses only
disposable fixture data, with no model, live agent or production workspace.

## Checks

```sh
.venv/bin/python -m pytest -q -rs tests/test_native_checkpoint_workflows.py tests/test_native_session*.py tests/test_native_journeys.py
.venv/bin/ruff check src/ozagia/native_sessions_fixture.py src/ozagia/native_session_process.py tests/test_native_session_process.py
```

85 passed, including eight process cases. Two SDK/Qt display journeys were
skipped. Ruff passed.
