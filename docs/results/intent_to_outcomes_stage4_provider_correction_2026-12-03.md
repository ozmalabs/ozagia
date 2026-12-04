# Stage 4 public provider correction audit

Audit updated 2026-12-04. Status: **real provider-side event date correction
confirmed. The raw current feed is correctly rejected because it does not
provide a new revision sequence; a separate source-history-normalized replay
was accepted. Stage 4 remains open.**

## Source and correction evidence

The PostgreSQL Event Calendar (`ics.postgresql.life`) publishes a public ICS
feed. Its republisher says community event data is curated by Andreas
Scherbaum, with permission, and that upstream corrections reach the feeds
within an hour ([feed description](https://pg.ddx.io/calendars), [source
calendar](https://ics.postgresql.life/)).

The curator's public event-account posts show the same PGDay Boston 2027 event
and ICS UID before and after a date correction:

- On 2026-10-06, the new entry listed 2027-04-12 at Tufts University
  ([original announcement](https://fosstodon.org/@pgeventscalendar/117393072273513523)).
- On 2026-10-09, the curator marked that entry updated to 2027-04-10, at the
  same location and with the same event-specific ICS URL
  ([update announcement](https://fosstodon.org/@pgeventscalendar/117411474842995874)).
- A bounded HTTPS GET on 2026-12-03 fetched that current event ICS with the
  same UID, `DTSTART;VALUE=DATE:20270410`, and the updated location. Response:
  200, 341 bytes, ETag `"6adfd10b-155"`, SHA-256
  `76714c6f1f0e08ac861c69c8744e6dbf31786daade0d99ff503ae87c921026c0`.
  The feed bytes were not retained.

## Importer behavior

I created a disposable project and its one canonical outcomes journal. The
initial state was reconstructed from the curator's original public post, not
from an archived ICS response: same UID, event name, location and 2027-04-12
date. I imported that snapshot in `inspect` policy, then polled the current
HTTPS source with the same source ID. The adapter rejected the changed date
with `iCalendar DTSTART changed without a newer SEQUENCE`. The publisher's
current event ICS contains neither `SEQUENCE` nor `LAST-MODIFIED`; absent
`SEQUENCE` defaults to zero. RFC 5545 defines `SEQUENCE` as the revision number
and says the organizer monotonically increments it for significant revisions
([RFC 5545, section 3.8.7.4](https://www.rfc-editor.org/rfc/rfc5545.html#section-3.8.7.4)).

This fail-closed result is correct: the public announcements prove that the
event date changed, but the machine feed does not carry a version that lets
Ozagia safely order the old and new event. The initial reconstructed snapshot
and current poll were confined to `/tmp`; the project and journal were
removed. Policy was `inspect`; there were no notification routes, attempts,
effects or decisions. The adapter did not silently accept a possibly stale
provider revision. The focused ICS parser/importer and HTTPS-source regression
suites pass: 26 tests; scoped Ruff and `git diff --check` pass.

## Source-history-normalized replay (2026-12-04)

To test the plan's alternative of ordering a revision from source history, I
reconstructed the 2026-10-06 event from the curator's dated original post and
the 2026-10-09 corrected event from the curator's dated update post. In a
second disposable project, both were imported under the same source identity
and UID into one canonical journal. I assigned event-local `SEQUENCE:0` to
the original and `SEQUENCE:1` to the correction, using the dated source posts
as the ordering evidence. This sequence is a replay normalization; it is not
present in the current provider ICS, and no historical ICS response was
available. The current raw HTTPS adapter result remains the fail-closed result
above.

The normalized replay accepted both revisions: the latest occurrence was
revision 2 at 2027-04-10, with `inspect` policy and zero attempts, effects or
decisions across seven journal records. The temporary project and journal
were removed. This establishes that the observed provider correction can be
represented and ordered from dated source history in the existing importer;
it does not establish direct provider `SEQUENCE` conformance, a live
provider-backed reschedule import, or downstream reevaluation after that
import. No external notification or human response was generated.

## Runtime and staffing audit (2026-12-04)

The current user systemd manager reports `degraded`. It has active D-Bus,
PipeWire, WirePlumber, desktop-integration and document-portal services, plus
the `launchpadlib-cache-clean.timer` and `music-import.timer`. No Ozagia-specific
calendar unit is installed. I did not restart or re-exec this shared manager:
there is no isolated Ozagia service state to exercise, and changing the
manager could disrupt those active user-session services. Existing temporary
unit experiments remain the restart/catch-up evidence; actual installed
service or host restart recovery remains open.

The staffing API can produce an offline estimate only from a caller-supplied
fresh availability/booking snapshot with source references. It explicitly
marks the snapshot unauthenticated and does not query staff or booking
providers. No verified live staff snapshot or named approver response is
available, so neither is claimed here. The existing local notification test
proves local delivery only, not receipt or response by a named person.

A later bounded service increment stages a uniquely named installed user
service and persistent timer, proves first import, timer downtime and immediate
idempotent catch-up, then removes those exact units and the disposable project.
It used inspect-only local ICS and did not restart/re-exec the shared manager.
See the [named-unit catch-up result](intent_to_outcomes_stage4_installed_named_unit_catchup_2026-12-04_1165627-1796304606/README.md).

## Stage 4 impact

This adds real external source-correction evidence and exercises the live
bounded fetch against the same UID. A source-history-normalized replay
successfully orders and imports the corrected revision, while raw provider
ICS remains unversioned and rejected. Neither establishes a direct
provider-backed reschedule import or downstream reevaluation. The prior local
`SEQUENCE:1→2` persistent-timer case still supplies only synthetic lifecycle
evidence; it remains clearly labeled as such. Installed user-service/host
restart recovery, a named approver receipt/response and a provenance/freshness
linked real staffing estimate also remain open. Therefore Stage 4 does not pass.
