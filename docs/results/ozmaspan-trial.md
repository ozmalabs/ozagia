# OzmaSpan synthetic contention trial

Call `ozagia.native_performance_trial.run(authorized=True)` to opt in. Only the
boolean `True` starts a trial. All other values raise `PermissionError` before
worker creation. The fixture accepts no target, command, workload, or tuning
parameters. It uses private in-memory state and leaves system settings alone.

Each phase reports the median of seven timed command palette lookups for the
fixed prefix `Open`. Before timing a contended lookup, the worker acquires a
private lock. Once the lookup signals its start, the worker holds the lock for
another 3 ms. The middle phase skips those worker jobs. A `finally` block
re-enables them and repeats the measurements even if the middle phase raises.
The executor joins its worker before the call returns or propagates an error.

One local run produced:

| Phase | Median (ns) |
| --- | ---: |
| `before_ns` | 3,074,972 |
| `after_ns` | 1,390 |
| `restored_ns` | 3,071,302 |

`restored` was `True`: the repeat verified lock ownership before each lookup,
and the lock was free after cleanup. Scheduling affects the timings. The
observed difference measures the deliberately introduced wait and cannot
predict an application's speedup.

Run `.venv/bin/python -m pytest -q tests/test_native_performance_trial.py` to
check authorization, real timings, and restoration after an injected failure.
