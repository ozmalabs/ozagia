# Stage 4 live calendar revision through local reevaluation

Date: 2026-12-04. Status: **bounded live-provider-to-local-notification
integration passed; Stage 4 remains open.**

## Run

At 2026-12-04 09:21 UTC, the allowlisted `HTTPSICSCalendarSource` fetched
`https://www.conferences-computer.science/acv/acv.ics` twice: once for the
revision and once for the duplicate poll. Both snapshots were 2,235 bytes with
SHA-256
`c0fb41a4246075ca37d74dc958427539d4bdc9d635851b857b3c12c3f193ebf5`. The
ACV 2026 paper event had UID
`acv-2026-paper@conferences-computer.science`, `SEQUENCE:1`, and
`DTSTART;VALUE=DATE:20260520`.

The earlier same-UID `SEQUENCE:0` event at May 6 was reconstructed from the
publisher's retained `paper_deadline_announced=2026-05-06` field. It was not
an archived ICS response. The publisher's announced/effective date evidence
and this limitation are recorded in the [live sequence revision report](intent_to_outcomes_stage4_live_sequence_revision_2026-12-04.md).

The reconstructed baseline, current HTTPS import, work, and required review
gate were written only to a temporary disposable outcomes journal. The
supervisor imported three current feed events; the target occurrence advanced
to revision 2 with action `rescheduled`. It recorded a `notify` reevaluation
bound to the exact review work, with decision `hold`. A required gate remained
pending. The supervisor sent one advisory to a rootless ntfy 2.38.3 container
bound to `127.0.0.1:33225`, using image
`docker.io/binwiederhier/ntfy@sha256:2b24c0d8d55e22e27b47417041acbd24a3f3e19f15d26085626e1922e5479138`.
The receipt ID was `suJyiQz0sAXF`; the request set `Cache: no`. No subscriber
was configured, so the receipt records local service acceptance, not human
delivery or response.

After reopening the temporary journal, replay preserved the revision-bound
hold, pending gate, local ntfy receipt, and queued work. A second live poll
returned no notification result, made no second ntfy request, and left the
journal at cursor 16 with the same SHA-256:
`9a667d0bb66b39c66bcb03822d43ae77efb2b7c04e82088085082eeba2316e6d`.
There were zero attempts, effects, and decisions. The journal directory and
ntfy container were removed after the run. No primary-journal write or
externally addressed notification occurred.

The deterministic regression
`test_https_revision_reaches_held_deduplicated_local_supervisor` exercises the
HTTPS adapter/supervisor path with a fixed feed response and a loopback ntfy
receipt server. It verifies the revision-2 hold, receipt replay, no-work
invariant, and duplicate-poll behavior. The separate live run above verifies
the current public feed and a real local ntfy service.

## Limits

This run proves a current provider snapshot can drive the existing local
supervisor through revision-bound reevaluation and one loopback notification.
It does not prove that the earlier ICS revision was historically archived,
that an installed service recovers across user-manager or host restart, that a
named human receives or answers, or that real staffing/booking inputs are
fresh and authenticated. Identity and intake controls remain local-operator
configuration. Stage 4 remains open against its full exit criteria.
