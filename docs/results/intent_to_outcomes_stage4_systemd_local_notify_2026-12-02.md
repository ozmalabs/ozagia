# Stage 4 transient systemd and local notification integration

Date: 2026-12-02. Status: **bounded local integration passed; Stage 4 remains
open.**

## Run

A rootless Podman `ntfy` 2.38.3 container listened only on an ephemeral
`127.0.0.1` port, with no mounted volume. A transient `systemd --user`
oneshot ran the Ozagia workflow driver and exited successfully in 135 ms. It
created an isolated project with one canonical `<project>/.ozagia/outcomes/`
journal, imported one due occurrence from a temporary local ICS file under the
`notify` policy, and recorded a required gate bound to the review action. The
occurrence was held for review; the dispatcher sent an advisory to a randomized
local ntfy topic and journaled the server receipt.

The driver reopened the same journal and verified: the notification projected
as `sent`; the journaled message ID matched the ntfy receipt; the required gate
was still pending; no decision, attempt, or effect existed; and the
return-to-work summary still exposed the approval request. The reopened
journal held nine records. The run used no remote calendar, hosted messaging,
model, or separate workflow store. Its temporary event, project, and journal
were isolated under `/tmp`.

## Limits

This is one bounded integration run, not a persistent service installation,
live calendar-provider recovery, automatic notification scheduler, duplicate
delivery reconciliation, or verified human decision. The gate was intentionally
left pending; no work was authorized or started. It improves the local
service/notification evidence but does not satisfy the Stage 4 exit.

## CLI dispatch extension (2026-12-02)

The one-shot local adapter is now exposed as
`ozagia outcomes calendar-notify-local`. It requires a current due occurrence
with policy `notify` and a recorded hold, accepts only an explicit loopback
ntfy origin, and reads its UTF-8 body from a 4 KiB-bounded file. The durable
notification intent is written before sending; uncertain outcomes cannot be
retried. A new CLI regression verifies one send, receipt replay after store
reopen, retry refusal and non-loopback refusal before append (**6 tests pass**
in the focused CLI/dispatch module).

The command was also run against rootless ntfy 2.38.3 bound to a random host
port on `127.0.0.1`, with an isolated temporary project journal. Its returned
message ID `cySxM6Nmt2QU` matched the replayed journal result; the reopened
journal cursor was 7. After reopen, the required gate remained pending and
there were no decisions, attempts or effects; the return-to-work projection
still showed one approval request. The ephemeral container, image and project
were removed. This proves the new CLI route end to end for local advisory
delivery only; it does not establish persistent service restart,
calendar-provider recovery or a named human decision.

## Checked-in unit integration (2026-12-02)

The service unit now accepts a configurable ntfy port while fixing the host to
loopback and keeping systemd's address filter loopback-only. The focused unit
test stages the service and timer and their enable symlink under a temporary
user-config root, runs `systemd-analyze verify`, then executes the exact service
command against a temporary ICS snapshot and ephemeral loopback HTTP receipt
service. It reopens the canonical journal and verifies the send receipt, queued
work, and absence of attempts/effects. The notification supervisor and unit
group passes **10 tests**.

This test does not install a unit into the host user manager or prove timer
catch-up after an actual reboot/downtime. No calendar provider or external
messaging service is used; the Stage 4 named-human route remains unverified.
