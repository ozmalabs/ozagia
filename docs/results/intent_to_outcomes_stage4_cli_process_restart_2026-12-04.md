# Stage 4 CLI process restart and notification deduplication

Date: 2026-12-04. Status: **bounded disposable process-restart check passed;
Stage 4 remains open.**

## Procedure and result

`tests/test_calendar_notify_supervisor.py::test_cli_process_restart_replays_notice_without_duplicate_send`
starts a loopback HTTP receipt stub, creates one intent and queued review item
in a temporary outcomes journal, and runs
`python -m ozagia.outcomes_cli calendar-notify-supervise-local` twice in two
separate child processes. Both invocations use the same local ICS snapshot,
route map, project root and journal. The first sends one advisory and records a
receipt; its process exits. The second process reopens the canonical journal,
reports the notification as already sent, and does not POST again. Replay
contains one sent notification and no attempts, effects or decisions.

Verification:

```text
test_cli_process_restart_replays_notice_without_duplicate_send: 1 passed
Ruff on tests/test_calendar_notify_supervisor.py: passed
git diff --check: passed
```

The test is fully disposable and sends only to its local loopback stub. It
does not contact a calendar provider or real ntfy service, inspect or change
the shared systemd manager, or notify a person.

## Limits

This verifies process replacement and durable receipt replay in a deterministic
CLI integration. It is not evidence of user-manager restart or host reboot
recovery, nor does it prove an operator's actual notification receipt or
response. The existing live ACV-to-loopback-ntfy result remains a separate
provider integration. No staffing inputs were added. Stage 4 remains open.
