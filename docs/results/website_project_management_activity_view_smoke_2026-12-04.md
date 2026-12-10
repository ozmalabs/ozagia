# Project activity view browser smoke

Date: 2026-12-04. Firefox 153 headless via geckodriver opened the loopback
console against the six registered main checkouts and selected Projects. This
was a read-only rendering smoke of the recent-activity UI.

## Result

All six project cards rendered with a Recent activity section. Ozagia's
section displayed 10 journal-event rows, matching the view limit; the five
projects without outcomes journals displayed the table's empty state. The
first pass showed raw epoch-millisecond timestamps, so the UI now formats
activity and intent update times as local date/time values. A repeat pass at a
requested 500-pixel window (Firefox effective viewport: 488 pixels) rendered
all six cards without horizontal overflow; each activity table fit its
container. The owner registry remained at revision 6, and per-project journal
cursors stayed at `[177, 0, 0, 0, 0, 0]` before and after the browser read. The
browser automation did not submit any project or journal mutation.

## Limits

This establishes that the follow-up activity table renders against the current
local data and does not mutate registered project state. Only Ozagia has
journal activity, so the event labels and timestamps were not reviewed across
representative Ozma project histories. Widths below 488 pixels, concurrent
writes, and organization access control remain unverified.
