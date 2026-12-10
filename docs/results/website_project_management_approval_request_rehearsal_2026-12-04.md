# Project approval-request browser rehearsal

Date: 2026-12-04. Firefox 153 headless drove the loopback console against a
disposable repository and outcomes journal. A current intent and active
project link were prepared before opening the Projects view.

## Workflow exercised

1. Opened the linked intent's approval-request form.
2. Reviewed the exact current revision, target, action digest/reference,
   policy version and request detail.
3. Confirmed creation of a required gate in the browser.
4. Replayed the canonical journal and confirmed the gate was pending, required,
   bound to the current revision and carried the reviewed target/action.
5. Confirmed the project view rendered the gate and a decision-review form.

The journal cursor advanced from 2 to 3 for the gate record. The rehearsal did
not approve or reject the gate and did not exercise the terminal phrase. Gate
decisions remain behind the existing exact gate-specific TTY confirmation.

## Limits

This verifies the gate form interaction on disposable data, but the setup did
not include validation evidence. A 2026-12-05 follow-up called the canonical
`gate_status` operation and found the resulting gate was **stale**, because a
required gate needs current passed validation evidence. The projection had
shown it as pending and exposed a decision form; that was not canonical
pending-state evidence. The implementation now creates web gates through
`create_gate`, requires an expected base and validation evidence, and refuses
invalid evidence before appending. The corrected full decision path is in
[`website_project_management_gate_decision_rehearsal_2026-12-05.md`](website_project_management_gate_decision_rehearsal_2026-12-05.md).

Neither rehearsal authenticates a reviewer or establishes project membership.
Team identity and multi-user authorization remain unimplemented.
