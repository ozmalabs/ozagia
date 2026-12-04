# Stage 4 public calendar source import

Date: 2026-12-03. Status: **public calendar selected and imported through the
canonical journal; provider reschedule and human-response evidence remain open.**

## Source

The source is the NSW Department of Education's published [2027 term-dates
calendar](https://education.nsw.gov.au/schooling/calendars/2027), which states
that its 2027 iCalendar file contains school development days, term dates and
NSW public holidays. The page was last modified 26 November 2026 and notes
that dates may change. The page supplies the file for import; it does not
describe a live subscription endpoint. Direct HTTPS GET of the linked asset
returned status 200, `Content-Type: text/calendar`, ETag
`"94ca-65deab2b1ef80"`, `Last-Modified: Fri, 16 Oct 2026 01:01:02 GMT`, and
38,090 bytes.

The downloaded source file is retained as `nsw-education-2027.ics` with
SHA-256 `69f5ffd812764aea0b8335a388ca66665fe4583353801d0ca465f922ca89609b`.
It uses the Windows TZID `AUS Eastern Standard Time`, which the current
strict iCalendar parser does not recognize as an IANA zone. The companion
`nsw-education-2027-iana.ics` changes only the two event TZID parameters to
`Australia/Sydney`; it leaves event UIDs, dates, sequence values and other
source content unchanged. Its SHA-256 is
`4370e3f4870d5036b78b0c06553bdb4550da9eaf147be49e174dd1110c17453c`.

## Import evidence

The normalized snapshot parsed as 85 events. It was imported with
`source_id=nsw-education-2027`, policy `inspect`, and default timezone
`Australia/Sydney` into one disposable project with one canonical
`<project>/.ozagia/outcomes/` journal. The first import created 85 occurrences;
reimporting the exact same bytes returned a duplicate, and reopening the
journal preserved all 85 occurrences and the same 172-record journal. The
workflow had zero attempts, effects and decisions. No notification was sent,
no work was authorized, and no personal calendar data was used. The temporary
journal was removed after verification.

## Scope

This satisfies the source-selection input with a real public calendar and
proves bounded, idempotent import into canonical state. It does not prove a
provider subscription, remote update recovery, an actual source-side
reschedule, service recovery following a host restart, or a named human's
receipt and response. Stage 4 remains open for those exit criteria.

The unmodified feed is preserved so future adapter work can address provider
timezone aliases without rewriting source data. The official page says to
check with local schools because dates can change; this public example is not
used for real staffing or notification decisions.
