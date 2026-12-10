# Project operator-stop browser rehearsal

Date: 2026-12-04. Firefox headless opened the token-authenticated loopback
console against a disposable repository and outcomes journal. The test setup
created a project-linked intent, work item and queued worker assignment before
opening the browser.

## Workflow exercised

1. Opened the Projects view and expanded the linked intent.
2. Confirmed the queued worker assignment was presented with the
   `Stop queued assignment` action.
3. Accepted the reason and confirmation prompts in browser automation.
4. Confirmed the browser refreshed to show `work.interrupted` in recent
   activity and the work item in `cancelled` state.
5. Replayed the journal and confirmed the work was cancelled and the attempt
   was terminal with outcome `cancelled`; the worker and assignment references
   remained attached.

The journal advanced from cursor 4 to 5. The stop event was recorded through
the canonical project route and `OutcomeStore.interrupt_work`. The rehearsal
did not launch a worker or model, and it used disposable data only.

## Limits

This verifies the browser stop control and canonical state transition for a
queued worker assignment. Route tests separately cover project scoping and
idempotent retry. The browser rehearsal did not exercise a running external
worker, unresolved effects, protected study attempts, or a stale revision.
The cooperative-stop signal does not forcibly terminate external processes.
