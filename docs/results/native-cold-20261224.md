# Native workspace startup under Xvfb · 24 December 2026

[Raw samples](native-cold-20261224.json) cover 100 successful launches per case.
All local picker and local board launches finished within the roadmap's 2 s
first useful page target. The demo exceeded it in 12 of 100 launches and missed
the p95 target. Its timing includes fixture creation; this run does not isolate
the cause of the slow launches.

| Case | p95 ms | Max ms | p95 peak RSS (KiB) | Max peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| Registry picker | 227.627 | 587.091 | 116,620 | 116,876 |
| Local board | 252.126 | 313.876 | 117,224 | 117,520 |
| Demo board | 3,916.332 | 14,578.290 | 119,568 | 119,848 |

## Reproduce

An additional [300 launches with temporary files on tmpfs](native-cold-tmpfs.json)
used a separate v5 host build from the same SDK and `TMPDIR=/dev/shm` on the
same machine. Registry, local board and demo board p95 were 189.906, 200.151
and 242.623 ms respectively. No launch in that batch exceeded 2 s. Other load
and caches were uncontrolled, so these results do not isolate a storage effect
or supersede the initial misses. Use tmpfs only for disposable test data.

Use a Linux checkout with Ozagia installed editable in `.venv`, Xvfb, xauth,
and the native host built with `bash scripts/native_host_build.sh /path/to/ozma-sdk-coherence`.
Leave `OZAGIA_STATE_DIR`, `OZAGIA_ROOT` and `OZAGIA_CONFIG` unset.

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q tests/test_native_cold.py
xvfb-run -a -s '-screen 0 1280x1024x24' .venv/bin/python scripts/native_cold.py --repeats 100 > cold.json
```

Reference machine: AMD Ryzen 9 5900X (24 logical CPUs), Linux 6.8.0-151-generic
x86_64, Python 3.14.8, Qt 5.15.13 (xcb), Xvfb 21.1.12. Shared development
checkout based on `e8576b791079cdb6ee3396a39d58838c14a15035`; concurrent work
included edits to the workspace CLI for a separate Ollama option. No CPU pinning
or load isolation. The native host used SDK `00f7f426a5f4f604c73494000abb641896a26715`.

## Measurement boundary

Each round launches three Python processes in order, on one running Xvfb display:

1. `--root .` opens the actual registry picker for one temporary registration.
2. `--root . --project atlas --section projects` opens its one-task journal-backed board.
3. `--demo --section projects` builds the disposable two-task demo inside each child.

Only the first two cases share disk fixtures, seeded before timing through the
registry and outcomes APIs. No personal registry is needed. Each child uses the
workspace CLI parser and replaces the call to `run_native` with a wrapper that
supplies the single Qt test action `render`. It checks the expected page content,
Qt surface, first generation and focus. A failure aborts the batch; no retries or
outlier removal. Raw samples contain durations and RSS only.

Elapsed time uses the Linux system-wide `perf_counter_ns` clock from immediately
before `subprocess.run` to the child's return from `run_native`. It includes
process creation, imports, CLI parsing, data access, SDK admission, Qt window
activation, layout, a non-null widget grab and host teardown. It excludes child
exit, demo cleanup and output collection. This is a proxy for first visible
render; Xvfb cannot establish physical display latency or time to first input.
No screenshots are written. Python and Qt start fresh, while OS page, font and
bytecode caches may be warm. Peak RSS is Linux `RUSAGE_SELF.ru_maxrss` through
that boundary, in KiB, excluding Xvfb and separate resolver processes. Percentiles
use nearest rank independently per metric. These small fixtures cannot establish
large-project performance, sustained feed lag or a general release threshold.
