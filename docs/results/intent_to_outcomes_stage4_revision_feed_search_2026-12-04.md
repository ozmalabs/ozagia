# Stage 4 search for provider-published reschedule evidence

Date: 2026-12-04. Status: **no qualifying live feed found**.

## Search outcome

A read-only search of public ICS feeds, repository issues and merged fixes did
not find a publicly accessible feed with an event-level same-UID revision
whose rescheduled date and higher `SEQUENCE` can both be verified from source
history. No token-protected feed was accessed, no calendar was edited, and no
notification or workflow effect was triggered.

The Cal.com issue [#22779](https://github.com/calcom/cal.diy/issues/22779)
describes a bug where the first reschedule sets `iCalSequence` to 1 but later
reschedules keep it at 1. It links a closing change, but the issue does not
provide old and corrected event instances, their dates, or a current public
ICS source. It is useful implementation/review context, not evidence that a
specific provider feed published an ordered correction.

RFC 5546 §3.2.2.1 says a reschedule is identified when the existing UID is
present and the incoming `SEQUENCE` (or `DTSTAMP`) is greater; its published
event example shows the same UID with an adjusted sequence after changing the
event time. See the [RFC text](https://www.rfc-editor.org/rfc/rfc5546.html#section-3.2.2.1)
and [published-event example](https://www.rfc-editor.org/rfc/rfc5546.html#section-4.1.2).
This confirms the protocol rule, not behavior of any live provider.

The strongest current event-level evidence remains the PGDay Boston correction
recorded in the [provider audit](intent_to_outcomes_stage4_provider_correction_2026-12-03.md):
the curator's dated posts establish the date change from 2027-04-12 to
2027-04-10 for the same event, and the current ICS matches the corrected date
and UID. The ICS omits `SEQUENCE` and `LAST-MODIFIED`; Ozagia correctly refuses
to import it as an ordered revision. The history-normalized replay is useful
source-history reconstruction but is not raw provider revision conformance or
live provider-triggered reevaluation. The selected VIC feed remains an
accessible live source, but its 42-event repoll was unchanged.

## Stage 4 consequence

This search does not close any Stage 4 exit criterion. Continue to require a
provider-published higher-sequence reschedule and observed downstream
reevaluation, alongside the still-missing named-approver response,
provenance/freshness-linked staffing snapshot, and manager/host restart
recovery. Do not infer those observations from RFC examples, issue/PR history,
normalized replay, or unchanged feed polls.
