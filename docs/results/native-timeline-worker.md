# Selected recording refresh in the native workspace

Open `ozagia-workspace --source calc.py --recording activity.jsonl` with trusted
relative inputs. **Refresh worker timeline** opens the cached timeline with a
**Refreshing** title. **Worker timeline → Watch worker timeline** enables repeated
checks. Both use the same read-only job slot. Only the explicit refresh forces a
read on an unchanged file. Initial selection and **Reload selected files** still
load the entire selection synchronously.

Qt sends a tick every two seconds. A watch tick starts a check; a later tick
collects it. A quick check therefore takes two ticks from start through display,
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
invalidate pending results. A discarded check can advance the loader's file
stamp, so the next check rereads the file. There is no backlog. A blocked read
cannot be interrupted safely and holds the slot until it finishes. Closing the
workspace detaches the job without waiting. No worker callback can publish a page.

## Verification

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q \
  tests/test_native_timeline_worker.py tests/test_native_monitor.py \
  tests/test_native_code*.py tests/test_native_selection.py
```

The tests hold the reader behind an event while exercising repeated ticks,
navigation and close. They also cover revoked access, selection replacement,
revision gaps, recovery, idle handles and the real Qt `wait-refresh` path.
