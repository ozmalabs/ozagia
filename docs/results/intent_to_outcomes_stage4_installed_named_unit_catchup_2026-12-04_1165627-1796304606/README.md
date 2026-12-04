# Stage 4 installed named-unit timer catch-up

Date: 2026-12-04. Status: **bounded local systemd user-unit catch-up passed;
Stage 4 remains open.**

I staged a uniquely named service and `Persistent=true` timer under the actual
user systemd manager. The manager reported `degraded`; no manager restart or
re-exec was performed. The service had `PrivateNetwork=yes` and ran only the
local calendar import command with `inspect` policy. It read one synthetic
ICS event into a disposable canonical journal. There were no notification
routes, and the service had no network access.

The first scheduled activation succeeded and wrote one calendar import and
one occurrence. I stopped the timer across its next five-second calendar
boundary, then started the same named timer. Systemd ran a second service
invocation immediately on reactivation. The second import reported
`duplicate=true`; the canonical journal remained four records with the same
SHA-256 before and after downtime. Both service results were successful.
The evidence includes the retained journal, ICS snapshot, systemd log,
runtime timestamps and summary.

Cleanup disabled and stopped only these exact temporary units, removed their
unit files, reloaded the user manager, reset their failed-state entries, and
removed the temporary project and live journal. The retained journal is a
copy of the disposable canonical journal. No existing desktop/audio unit was
changed.

This verifies installed named user-unit timer catch-up and idempotent local
re-import after timer downtime. It does not simulate a user-manager or host
restart, use a live provider, deliver a notification, establish a named
human's receipt/response, or provide a sourced staffing estimate. Stage 4
remains open.
