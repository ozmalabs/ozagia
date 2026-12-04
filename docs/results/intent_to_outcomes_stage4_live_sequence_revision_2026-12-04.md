# Stage 4 live calendar sequence revision

Date: 2026-12-04. Status: **one real same-UID higher-sequence revision was
fetched and imported; scheduled-work reevaluation, notification, service
recovery, and human response remain unverified.**

## Source evidence

The public [ACV 2026 edition page](https://www.conferences-computer.science/acv/2026/)
records the paper deadline as May 20, with May 6 crossed out and a 14-day
extension. It reproduces the call for presentations both before and after the
extension. The source's [open-data endpoint](https://www.conferences-computer.science/data/)
exposes `paper_deadline_announced=2026-05-06`, `paper_deadline=2026-05-20`,
and `paper_extended_days=14`. Its [calendar-feed documentation](https://www.conferences-computer.science/ics/)
says deadline changes update an existing event in place.

At retrieval, the public per-series
[ACV ICS feed](https://www.conferences-computer.science/acv/acv.ics) returned
2,235 bytes with SHA-256
`c0fb41a4246075ca37d74dc958427539d4bdc9d635851b857b3c12c3f193ebf5` and
`Content-Type: text/calendar`. The ACV 2026 paper VEVENT has UID
`acv-2026-paper@conferences-computer.science`, `DTSTART;VALUE=DATE:20260520`,
and `SEQUENCE:1`. No ETag was returned. This is a real current feed snapshot
from the calendar publisher, paired with the publisher's retained announced
date. The old `SEQUENCE:0` ICS input below was reconstructed from that explicit
announced-date field; it is not claimed as an archived historic feed
response.

## Canonical import

Both imports used the primary checkout's `.ozagia/outcomes` journal under
intent `stage4-acv-sequence-audit-20261204`, source ID
`conferences-computer-science-acv`, and policy `inspect`. The baseline input
used May 6 and sequence 0. `HTTPSICSCalendarSource` then fetched the current
ACV series feed from the exact allowlisted host
`www.conferences-computer.science`, importing the same UID at May 20 and
sequence 1, along with the feed's two other ACV events.

The importer projected the ACV paper deadline as one occurrence, revision 2,
action `rescheduled`, scheduled for May 20, 2026. Canonical refs are:

- Baseline import: `or-00000166-4fb404ce42e3`
- Live HTTPS import: `or-00000169-af6c638233aa`
- Rescheduled occurrence: `or-00000170-ec567ac3ff76`
- Initial audit evidence: `or-00000176-ae0a2967954b`
- Corrected per-intent scope evidence: `or-00000177-47a2086883dd`

The intent has 12 records, zero attempts, zero effects, and zero decisions.
The initial audit artifact accidentally reported store-wide counts; the later
canonical correction supersedes those counts while preserving the original
append-only evidence. No notification or workflow action was triggered. The
source snapshot and artifacts are content-addressed under the same journal's
state directory.

This verifies one actual live higher-sequence same-UID revision through the
HTTPS ICS importer and the current occurrence projection. The initial date is
publisher-recorded rather than an archived provider response, and `inspect`
policy deliberately stopped before a scheduled-work reevaluation. Stage 4
still needs reevaluation of a routed occurrence, installed supervisor
recovery after host/manager downtime, notification/approver routing, a named
human's verified response, configurable identity/intake limits, and sourced
staff availability/booking data in estimates.
