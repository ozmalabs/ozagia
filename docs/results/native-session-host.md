# Native Sessions: replacing the application after a checkpoint

`tests/test_native_session_host.py` extends the [worker replacement rehearsal](native-session-process.md)
to cover loss of the Python application that owns the controller and bridge.
Pytest owns a temporary directory outside both application lifetimes. The first
application starts the usual spawned fixture worker, checkpoints **Total ledger**,
flushes its observations to stdout and sends itself SIGKILL with the worker
still running. The worker exits on control-pipe EOF. The test checks the host's
signal status before launching another interpreter.

The replacement receives only the directory and test scenario. It removes the
stale socket, starts the existing worker in replacement mode without seeding,
builds a new bridge and controller, and finds the interrupted session in the
inbox. The test compares both host and worker PIDs across launches.

* The first worker processed entries `[0, 3)` and saved 100. After restore
  review and confirmation, replaying the old Allow row and submitting the
  old turn directly to the consent service produced no runner reads or work.
  Approval for the new turn caused one read and one advance over `[3, 6)`
  from 100 to 155. The saved result names the original turn, with two turns
  recorded and no remaining checkpoint.
* Replacing the ledger contents between launches hid Restore. Replaying the
  old Restore row yielded no pending permission or runner events. The changed
  input and original record survived unchanged.

This covers a completed checkpoint in a disposable Unix fixture. The test
supervisor removes the directory after replacement. It does not change the
demo's directory lifetime or establish recovery during writes, machine
failure or external effects. No live agent, model or project is involved.

## Checks

```sh
.venv/bin/python -m pytest -q tests/test_native_session_host.py tests/test_native_session_process.py tests/test_native_session_checkpoint.py
.venv/bin/ruff check tests/test_native_session_host.py
```

22 tests passed, including both application replacement cases. Ruff passed.
