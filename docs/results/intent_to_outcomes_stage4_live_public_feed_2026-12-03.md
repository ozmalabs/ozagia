# Stage 4 live public calendar feed import

Date: 2026-12-03. Status: **live read-only feed selected and imported through
the HTTPS source adapter; source-side reschedule and human response remain
open.**

## Source and terms

The source is the Global School Calendar [Victoria ICS feed](https://globalschoolcalendar.com/feeds/australia/vic.ics), with event dates attributed to the [Victorian Government](https://www.vic.gov.au/school-term-dates-and-holidays-victoria). Its feed documentation says the URL is permanent, asks clients to refresh daily, preserves UIDs when dates change, and raises `SEQUENCE` for a corrected event. Its Victoria page says the dates were last verified against the official source on 21 September 2026.

Global School Calendar states that its compiled feed data is not licensed for redistribution but that subscribing to the feed is allowed. The feed body was used transiently for this run and was not retained in the repository or journal. Only transport metadata and a SHA-256 digest are recorded.

## Read-only fetch and journal import

`HTTPSICSCalendarSource` fetched the feed over HTTPS with an exact host
allowlist (`globalschoolcalendar.com`), no credentials, query, fragment or
redirects, a 10-second timeout, a 1 MiB response cap, and iCalendar validation.
The response was status 200, `Content-Type: text/calendar`, ETag
`"4f72df832b689ce0f6197de2b04bba0c"`, `Cache-Control: public, max-age=3600`,
18,130 bytes and SHA-256
`d8e3143ddd1691f597ed3553188fb52cf76aa4491ccdd1033fecd88af764606b`.
The parser accepted 42 unique events in `Australia/Melbourne` timezone.

The first `policy=inspect` poll imported 42 occurrences into one disposable
project with one canonical `<project>/.ozagia/outcomes/` journal. A second
poll fetched the remote URL again and was idempotent. After reopening, all 42
occurrences remained in the same 86-record journal. There were no attempts,
effects or decisions. The temporary project/journal and fetched feed bytes were
removed after verification. No personal calendar or notification route was
used.

The same source is available to `calendar-notify-supervise-local` through its
`--ics-url` option, with a required explicit `--allowed-calendar-host`. A
separate disposable CLI smoke used the live VIC URL, exact host allowlist,
empty routes and a loopback placeholder. It exited successfully, imported 42
events into the one canonical journal, and recorded zero attempts, effects or
decisions (86 journal records). The temporary project and feed bytes were
removed. Focused calendar supervisor/URL-source/CLI tests passed 19 cases and
scoped Ruff passed.

## Remaining Stage 4 evidence

This selects a real, publicly subscribed calendar source and proves bounded
HTTPS retrieval, canonical import, reopen and duplicate-fetch behavior. The
source documentation describes its reschedule versioning policy, but the run
did not observe an actual source-side date change or higher `SEQUENCE` for a
previously imported UID. It also did not exercise the installed OS service,
host restart, a named approver's receipt or response, or a provenance-linked
staffing estimate. The existing local `SEQUENCE:1→2` test remains synthetic
reschedule evidence. Stage 4 remains open.

## Bounded source-side update audit (2026-12-03)

A second read-only fetch of the selected feed returned the same 18,130-byte
body and SHA-256 digest recorded above. It contained 42 events, all with
`SEQUENCE:20260921`; no body or sequence change was observed. This confirms
that the selected feed can be polled without dispatching effects, but it does
not establish a real reschedule. A useful future check must compare same-UID
event metadata across two dated snapshots, retain only permitted
metadata/hashes, and use an empty notification route so import/re-evaluation
cannot dispatch workflow effects.

An alternate official Hong Kong EventHK specification documents per-event
ICS with `UID`, `STATUS`, and `SEQUENCE` fields, but its event API endpoints
were inaccessible (HTTP 403) during this read-only audit. It supplies no
better live update evidence, so the already validated VIC source remains the
selected feed. No external calendar was subscribed to or modified, and no
notifications were sent.
