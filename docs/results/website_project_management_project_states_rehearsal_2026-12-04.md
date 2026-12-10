# Project workspace source-state browser rehearsal

Date: 2026-12-04. Firefox 153 headless opened the loopback console against
four disposable project registrations: a valid journal, an absent journal, a
journal with an incomplete final record, and a missing repository root.

## Results

- The valid project rendered normally with source state `current`.
- The empty project stated that no outcomes journal exists and warned that
  this does not establish that the project has no work (`absent`).
- The torn journal displayed the 11-byte tail warning and directed the operator
  to inspect with recovery preview before writing (`partial`).
- The missing repository displayed an explicit unavailable error
  (`unavailable`).

The workspace projection states matched those UI messages. A file snapshot of
the disposable test roots was byte-for-byte unchanged across browser reads;
no empty project journal or missing repository was created.

## Limits

This verifies absent, partial and unavailable handling in synthetic data.
It does not verify stale-snapshot rendering under a live concurrent writer,
or show representative active work, blockers, decisions or evidence in the
other Ozma repositories.
