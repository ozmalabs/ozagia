# Selected recording refresh in the native workspace

Open `ozagia-workspace --source calc.py --recording activity.jsonl` with trusted
relative inputs. **Refresh worker timeline** opens the cached timeline with a
**Refreshing** title. **Worker timeline → Watch worker timeline** enables repeated
checks. Both use the same read-only job slot. Explicit refresh, matching events
and periodic rechecks bypass metadata caching so same-size rewrites with equal
timestamps are read again. Initial selection and **Reload selected files** still
load the entire selection synchronously.

On Linux, the first local workspace watch tick subscribes to the validated
parent directory with inotify and starts a check to cover earlier changes.
Following ticks consume up to 64 KiB of queued notifications without waiting.
Writes, attribute changes, creation, deletion and renames of the selected basename
trigger a check, including atomic replacement. Sibling events are ignored. Events
are hints only: no notification supplies a path or data to the recording loader.
Idle ticks skip the worker. The workspace rebinds and checks every 30 seconds
to catch missed changes and moved ancestors. Watch loss or queue overflow
triggers a check and resubscription on a subsequent tick. If Linux inotify,
`/proc/self/fd` or the selected parent is unavailable, checks fall back to
polling. Standalone callers without a recording path on the worker also poll.

Qt sends a tick every 250 ms with `host_step_v5` (two seconds with v4).
Notifications do not wake Qt directly.
A watch tick starts a due check; a later tick collects it. A quick check
therefore takes two ticks from start through display,
and a pending check leaves the current handles usable. The terminal uses `r` for
each tick. A manual refresh starts immediately and needs one or more ticks to
display the result. Standalone `SelectedCode(factory)` callers allow up to 50 ms
for a manual result for compatibility; the local workspace never waits for it.

The daemon thread receives the recording loader, frozen activity and status.
It reuses the [recording checks](native-code.md#refreshing-a-selected-recording),
including the 10 MiB input limit, path checks, scope and revision continuity.
Only the workspace thread updates pages, after the normal workspace access check
and controller, view generation, refresh mode and working directory checks.
An unchanged watch result leaves handles intact. Refusals preserve cached samples.

Back, assignment inspection, paging, stopping watch and selection replacement
invalidate pending results and release the subscription. The workspace also
closes the descriptor on shutdown. A discarded check can advance the loader's file
stamp, so the next check rereads the file. There is no backlog. A blocked read
cannot be interrupted safely and holds the slot until it finishes. Closing the
workspace detaches the job without waiting. No worker callback can publish a page.

## Verification

`OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python scripts/native_feed_lag.py`
appends 100 synthetic changes to a selected Studio recording at roughly five
per second. It checks the timeline retained every revision. Lag is measured
from the buffered write (before close) to the first workspace tick returning
a page that covers the revision, before final SDK admission and painting.
Under Xvfb the [v4 sample](native-feed-lag.json) had p95 5,882.399 ms, maximum
6,124.550 ms. With a rebuilt [v5 host](native-feed-lag-v5.json), p95 was
718.624 ms, maximum 749.290 ms. These are single traces under uncontrolled
machine load, with small synthetic frames. Direct service latency, CPU overhead
and larger inputs remain unqualified.

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q \
  tests/test_native_timeline_worker.py tests/test_native_monitor.py \
  tests/test_native_code*.py tests/test_native_selection.py
```

The tests hold the reader behind an event while exercising repeated ticks,
navigation and close. They also cover revoked access, selection replacement,
revision gaps, recovery, idle handles, real Linux notifications, atomic rename,
symlink refusal, descriptor cleanup, polling fallback, missed notifications
and the real Qt `wait-refresh` path after an idle subscription.
