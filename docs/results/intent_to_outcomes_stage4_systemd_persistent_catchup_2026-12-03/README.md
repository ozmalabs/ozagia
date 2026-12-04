# Stage 4 persistent timer catch-up integration

Date: 2026-12-03. Status: **bounded supervised catch-up passed; Stage 4 remains open.**

A temporary instance of the checked-in calendar notification service and a
`Persistent=true` timer ran under the actual user systemd manager. The timer
cadence was accelerated to once per minute for this test; the shipped timer is
every five minutes. The service polled a future event from a temporary local
ICS file into one canonical `<project>/.ozagia/outcomes/` journal. It sent no
notice on that first poll. I stopped the timer before the event became due,
left it inactive across two timer boundaries, then re-enabled it. Systemd
immediately ran the missed activation; the service found the now-due event and
sent one notice to an ephemeral rootless ntfy 2.38.3 container bound only to
`127.0.0.1`. The ntfy image is identified by immutable digest in
`run-summary.json`.

The canonical journal was reopened after delivery. It contained one `sent`
notification; the exact gate remained the blocker; there were no decisions,
attempts or effects. Two further service activations reported the sent item as
already handled and did not send again. The journal, ICS fixture, route file,
summary, runtime checks and systemd service log are retained here.

**Important runtime boundary:** the user systemd manager logged that it could
not apply `IPAddressDeny/Allow` because the service is not running as root.
The adapter still accepts only the service's fixed loopback URL, and the
container itself was bound only to loopback, but the unit-level IP filter was
not active in this run. Deployments that need an OS-enforced egress boundary
must use a manager/runtime that supports these directives or another enforced
network boundary.

This is a real user-manager timer catch-up test with temporary runtime unit
enablement. It did not simulate host reboot or user-manager restart, use a
calendar provider, install a persistent production service, or verify delivery
to/response from a named human. Stage 4 remains open against those criteria.
