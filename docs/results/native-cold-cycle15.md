# Cycle 15 · Demo project board startup on default temporary storage

Each batch ran 100 fresh demo processes under Xvfb on the same shared Linux
x86_64 machine, using Python 3.14.8, Qt/xcb, SDK
`00f7f426a5f4f604c73494000abb641896a26715` and default `/tmp` (ext4).
The checkout started at `fd33804f4f0139cac7dbbeb60a53b9b75e818450`.

| Batch | Median ms | p95 ms | Max ms | Over 2 s | p95 peak RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Before](native-cold-cycle15-before.json) | 375.357 | 1,431.537 | 2,093.506 | 1 | 119,868 |
| [After](native-cold-cycle15-after.json) | 359.853 | 457.910 | 1,113.001 | 0 | 121,604 |

The revised batch met the 2 s p95 target. Median time declined by 15.5 ms;
p95 peak RSS rose by 1,736 KiB. These sequential batches had uncontrolled
load, warm OS caches and concurrent checkout edits including host and navigation
work. The [earlier three-case run](native-cold-20261224.md) saw 3,916.332 ms
demo p95 and 12 misses, already much slower than this baseline. The size of
the tail improvement cannot be attributed solely to the change.

## Diagnosis and change

One pre-change `cProfile` run of `demo_controller(stack).view()` took 350 ms,
including 92 ms in 17 Python fsync calls, 88 ms in SQLite transaction exits
and 84 ms in SQLite closes. Each of eight durable journal writes also projects
to OzmaDelta. Reopening SQLite for schema and projection repeatedly leaves
zero connections, triggering WAL checkpoint and removal during setup.

After the first intent creates the private ledger, the demo now keeps an idle
connection open through the remaining seven writes. A completed schema read
attaches to the WAL without holding a read transaction. The connection closes
on success or exception, before the board is returned. Missing or unavailable
projections leave normal owner handling in place. No SQLite sync settings,
owner commits, approval steps, storage location or environment variables change.
Each board still owns a fresh temporary registry and journal.

Separate single-run `strace` counts for fixture creation, view and cleanup
fell from **66 to 49 fsync calls** including SQLite internals. No fdatasync
calls appeared. Reproduce on each version from the repository root:

```sh
strace -c -e fsync,fdatasync .venv/bin/python -c 'import contextlib; from ozagia.native_projects import demo_controller; s=contextlib.ExitStack(); demo_controller(s).view(); s.close()'
```

## Qt measurement and checks

Use the [existing host prerequisites and timing boundary](native-cold-20261224.md#measurement-boundary).
Leave temporary storage and Ozagia overrides unset. Timing starts before child
launch and ends on return from the first active Qt render, including demo seed
and host teardown, excluding fixture cleanup. Each child checks generation,
focus, surface and board content. No retries or samples removed. Percentiles
use nearest rank; median averages the middle pair. Xvfb does not measure
physical display latency. The baseline restricted the original case mapping
to demo only, retaining one unused parent fixture outside timing; `--case`
now skips that fixture. Commands in batch order:

```sh
xvfb-run -a .venv/bin/python -c 'from scripts import native_cold as c; c.CASES={"demo_board":c.CASES["demo_board"]}; import json; print(json.dumps(c.measure(100),indent=2))'
xvfb-run -a .venv/bin/python scripts/native_cold.py --case demo_board --repeats 100
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q tests/test_native_cold.py tests/test_native_projects*.py tests/test_intent_work_owner.py tests/test_project_delta.py tests/test_project_registry.py tests/test_native_workspace.py
```

The targeted suite passed 139 tests, including owner restart, approval, ledger
replay, demo isolation and Qt checks. One opt-in live Pyright test was skipped.
Ruff passed on the four changed Python files. Both JSON summaries were checked
against all 100 raw samples per batch.
