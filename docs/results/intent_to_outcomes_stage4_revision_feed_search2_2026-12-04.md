# Stage 4 follow-up search for public calendar revisions

Search date: 2026-12-04 (UTC retrieval window ending 2026-12-03 15:14 UTC).
Status: **no qualifying provider revision found**.

## Scope and method

The search targeted a publicly accessible calendar whose original and corrected
event instances can both be verified, retaining the same `UID` and showing an
ordered event revision (`SEQUENCE`, or another trustworthy source revision
field). The objective was to identify a source usable for the Stage 4 adapter
and reevaluation path, not merely an iCalendar example or a report that an
event moved.

Fresh web searches covered public ICS feeds and repository history, including
`SEQUENCE:1`/`SEQUENCE:2` reschedule examples, event-date changes, and
rescheduled university/conference events. Results were screened for direct
old/new event data from the provider. The results were RFC examples, format
guides, test data, and issue discussions; none showed a provider's historical
and corrected event instances from an accessible feed.

As a focused repository-history check, cloned the public
[MakeICS repository](https://github.com/DisabledAbel/MakeICS) at search time.
Its README describes a live ICS generator for sports, TV and movie events and
says it emits `SEQUENCE`/`LAST-MODIFIED` when source metadata is trustworthy;
otherwise it emits `SEQUENCE:0` and omits `LAST-MODIFIED`. It also describes
archiving removed source events. I checked its recent 180 sports-data commits
and compared same-`idEvent` records for changes in `strTimestamp`, `dateEvent`
or `strTime`. No event-time changes were found in that window. Even if a
current generated feed were sampled, the repository's archived source data
and generated output are not evidence that its upstream provider published
the ordered reschedule. Therefore this candidate does not meet the required
provider-revision evidence.

Additional focused queries for public feeds associated with rescheduled
university/conference events returned no source with a verifiable old/new
pair. Protocol examples from [RFC 5546](https://www.rfc-editor.org/rfc/rfc5546.html)
remain useful for adapter semantics but are not live-source observations.

## Result and consequence

This follow-up does not change the earlier conclusion. The PGDay Boston
curator-post/current-ICS pair remains evidence of a real event-date correction
but the ICS lacks `SEQUENCE` and `LAST-MODIFIED`; the existing importer must
continue to refuse to infer ordered provider history from it. The previously
selected VIC subscription feed remains a bounded live source, but unchanged
repolls do not exercise a provider correction.

No source in this search supplies both provider-published old/new event
instances and ordered revision metadata. It does not close Stage 4's live
provider-revision criterion or the separate downstream reevaluation,
named-human response, provenance/freshness-linked staffing snapshot, and
manager/host restart criteria. No calendar was edited, subscribed, or
republished; no notification, workflow action, or external service effect was
triggered.
