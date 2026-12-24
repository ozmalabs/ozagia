# Cycle 18 S: project journal to native Qt

## Follow-up: latest assignment on the first page

The first run below showed a pagination problem. When watching a long timeline,
the Code view now includes a shortcut to the newest assignment above the older
samples. The updated benchmark checks for the expected worker state and journal
sequence among the first twelve presented rows. [All 100 follow-up samples](native-feed-qt-visible.json)
passed, with p95 **721.02 ms** including the write and **612.10 ms** after
write return. The maximum was 770.70 ms including the write. This run used the
same local setup. Timing variation between the runs cannot establish a speedup.

## Initial run

All 100 sequential updates passed. [Raw samples and summaries](native-feed-qt.json)
use milliseconds and nearest-rank percentiles (95th sorted observation for p95).

| Start → Qt render return | p50 | p95 | Maximum |
| --- | ---: | ---: | ---: |
| Before OutcomeStore call | 647.24 | 945.38 | 2401.91 |
| After OutcomeStore call returns | 600.32 | 612.11 | 664.41 |

At the slowest round (r52), the journal call took 1832.98 ms and the remaining
path took 568.93 ms. The run does not isolate why that call took longer.

## Reproduce from the Ozagia checkout

```sh
OZAGIA_NATIVE_DIR=/tmp/opencode/ozagia-v5-cycle14 OZAGIA_NATIVE_TEST=1 \
  xvfb-run -a .venv/bin/python scripts/native_feed_qt_bench.py > /tmp/ozagia-feed-run.json
```

Leave `OZAGIA_NATIVE_TEST_PNG` unset. The Linux run uses a temporary owner,
registered project, linked intent, 50 work items, one worker and a real
`ozagia.native_feed_server` subprocess (100 ms interval, Unix socket). The
workspace watches the Code worker timeline through the v5 Qt host (250 ms
timer). An untimed first render establishes r1 with no assignments. Each work
item then gets a start and a failed finish, one mutation per measured refresh.

The script checks the Qt surface and second frame generation, timeline title
revision, feed acceptance, assignment count for that revision, latest journal
sequence, running/running or terminal/idle states, and absence of the private
marker in the workspace view. The saved run covers r2–r101 and journal
sequences 53–152 in order, with 50 running and 50 idle updates.

## Timing boundaries and limitations

- `monotonic_ns` starts after initial frame resolution, immediately before the
  journal operation. The second timestamp is API return, not the internal
  commit instant. Producer work may overlap the call. Both intervals end when
  `run_native` returns after `wait-refresh` and `render`, including frame
  admission, resolution, Qt layout, a non-null window grab and host teardown.
- Each round re-enters Qt with the same workspace and feed. The write occurs
  before the watch timer starts, so these samples share a timer phase. They
  do not characterize randomly timed arrivals, concurrent writes, sustained
  throughput, coalescing or startup.
- The initial run checked assignment state only in the controller. The
  follow-up also checks the rows submitted for display.
  The grab verifies that Qt rendered a window. There is no pixel comparison,
  compositor presentation timestamp or physical display measurement.
- One local Xvfb run on a small growing project provides no cross-machine
  latency guarantee. No production project or live worker was used.
