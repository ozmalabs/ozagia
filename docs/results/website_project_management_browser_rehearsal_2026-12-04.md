# Project management browser rehearsal

Date: 2026-12-04. A Firefox 153 headless session exercised the loopback console
on a disposable repository and outcomes journal. This was an end-to-end UI and
canonical-state rehearsal, not a representative Ozma repository or team
deployment test.

## Workflow exercised

1. Opened the token-authenticated console and selected Projects.
2. Created an intent with a success criterion and linked it to the registered
   project through the UI.
3. Reviewed and recorded current-revision evidence through the web form.
4. Added a queued work item through the project view.
5. Started the work item from the project view.
6. Finished the attempt as succeeded with the recorded evidence reference.
7. Replayed the canonical journal and confirmed the work item was completed,
   the attempt was terminal/succeeded, and it referenced the evidence record.

The resulting journal cursor was 6. The automation accepted browser
confirmation and stubbed the local TTY evidence confirmer; the individual
noninteractive refusal and canonical evidence recording behavior are covered
by the project workflow tests. The browser run did not exercise a real human
terminal interaction, gate decisions, multiple repositories, concurrent
writers, or organization identity and membership.
