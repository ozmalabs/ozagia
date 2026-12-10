# Project gate-decision browser rehearsal

Date: 2026-12-05. Firefox headless opened the local Projects view against a
disposable git repository, outcomes journal and validation evidence store.
The fixture applied a bounded one-file effect, ran the canonical validator,
and created a required gate through `create_gate`; the gate was confirmed
pending before the browser session.

## Workflow exercised

1. Opened the linked intent and reviewed the gate's target, action digest,
   expected base and current validation evidence.
2. Selected **Approve**, entered a rationale and reviewed the exact decision
   in Firefox.
3. Requested terminal confirmation from the browser.
4. Confirmed the loopback console printed the exact phrase
   `APPROVE gate-browser-approval` and entered it in the interactive PTY.
5. Replayed the journal and confirmed one decision record, gate status
   `approved`, actor `local-tty-uid:1000`, and cursor 10 (from cursor 9 before
   the decision). The refreshed project view showed `decision.recorded`, no
   pending decision and no decision form.

The decision was recorded through the project API and canonical
`decide_gate` operation. No real project files or external actions were
involved; the changed file and validation fixture were disposable.
