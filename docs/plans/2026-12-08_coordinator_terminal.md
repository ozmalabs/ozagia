# Coordinator session in the Ozagia terminal

The [intent-to-outcomes specification](../intent_to_outcomes_spec.md) governs
this UI, including INT-1, ATT-1/2, PRO-1 and EST-1. The terminal presents those
decisions; it does not define a second authorization or budget policy.

The standard conversation is the coordinator session. The person talks to
one agent. The coordinator explains the intended outcome and scope, presents
a short plan, delegates where useful, and reports what was verified. A direct
question can still receive a direct answer without a plan or workers.

## What the person sees

1. **Plan.** Show the outcome, steps, and who is doing each step. Keep
   consequential changes and decisions visible. The person can redirect from
   the same composer before dispatch or while work runs.
2. **Activity.** Show each active worker in one or two replaceable lines:
   its assignment, current state, and latest meaningful update. For example,
   `Tests · running — checking session recovery` or
   `Review · waiting — needs the staged diff`. Keep these lines outside the
   coordinator transcript. A worker can be selected to inspect its full
   session; returning preserves the composer and the coordinator's position.
3. **Status report.** Record what changed, what was verified and with which
   evidence, what is blocked, and the proposed next step. Completed worker
   rows can leave the activity view once the report contains their result.
   Worker sessions and receipts remain available for inspection.

## Continue without making the person type “continue”

Routine requests start on the authority of the request itself. An estimate
produces a range and assumptions using read-only workers. An implementation
request delegates to one workspace editing worker. The terminal uses journaled
work attempts and hard quota reservations instead of a local approval prompt.
Its `worker-steps` limit is an execution allowance, not a cost forecast.
The saved-goal estimate uses the replay-validated comparable-run projection.
The terminal runs a separate tools-off reviewer for proposed overruns and
observed overruns before the next dispatch. The local forecast uses the mean
and sample standard deviation of up to 20 same-goal, same-revision, same-kind,
same-explicit-model observations, requires at least five, and uses mean plus
two standard deviations as a review trigger. Review itself consumes a bounded
step and cannot increase a hard cap. Provider spend conversion and mid-turn
review are not supported; the terminal defers if it cannot enforce a hard
quota. Work outside local permissions pauses with an explanation.

When the report has one clear, authorized next step, show its exact scope
and a visible countdown, for example:

> Next: run the recovery tests in this workspace · continuing in 10s
>
> Continue now · Pause · type to redirect

Use ten seconds as a starting default for usability testing. **Continue now**
and an undisturbed timeout dispatch the same step once. Any composer edit,
including paste, disarms the countdown before processing the input. Deleting
the draft does not silently re-arm it. Pause still works without entering
text. Opening a worker session or review also disarms the timer. When no
clear next step exists, show why the coordinator is waiting.

The coordinator proposes the next step; the runtime owns the countdown and
dispatch. Bind the proposal to the plan revision, next work item, scope and
authorization. Recheck those at dispatch. A pending decision, scope change,
stale plan, exhausted budget, or uncertain effect leaves the coordinator
waiting. Silence never grants new authority. If user input arrives on the
expiry boundary, process pending input before dispatch; after dispatch,
show that the work started and keep its stop control available. A restart
can show an interrupted proposal for review without replaying its timer.

## Delivery slices

### First executable slice

- Add `/coordinate REQUEST` alongside ordinary conversation. Ask OpenCode
  for a short structured investigation plan and review the exact assignments
  before starting. Support one parallel batch and one optional follow-up.
- Run workers in separate bounded OpenCode sessions with read-only workspace
  permissions. Show transient worker rows, and make their collected transcripts
  inspectable with the keyboard. Keep reported conclusions distinct from
  verified evidence.
- Bind continuation to the reviewed plan and local workspace revision. Pause
  on input, inspection, or interruption; do not automatically launch work
  after a failed worker or across session restarts.
- Verify with a fake backend and clock before running a live-provider rehearsal.

### Sessions and project work

Use the repository's [terminal UX skill](../../.opencode/skills/ozagia-tui-ux/SKILL.md)
for keyboard navigation and state design. Add a session switcher that preserves
composer drafts and scroll. Persist coordinator identity separately from worker
identity: resume a saved coordinator, or start a new coordinator with access to
the same worker records. A process that has exited cannot be shown as running;
live cross-process attachment needs an independent runtime and leases.

Add a Projects → Goals → Tasks navigator over the existing project projection.
Show prerequisites, downstream tasks, and readiness. Route reviewed local
attempt starts through `OutcomeStore`. Treat ordering preference and dispatch
authority separately; scheduling-wide priority needs a canonical priority
contract before worker schedulers can honor it consistently.

The first local implementation is in the checkout. It uses independent,
bounded OpenCode sessions for read-only investigations. Worker activity and
transcripts are available in the originating TUI and other local terminals;
workers are not detached from the launching TUI. Coordinator records support
resume or a new session sharing worker references. The project navigator
offers dependency inspection, reviewed investigations, manual attempt starts,
and a local priority preference. Coordinator receipts are local UI state;
the task navigator uses the canonical outcome journal.

Verified by 113 focused tests, including a PTY run through plan review,
parallel workers, Continue now, and opening a new coordinator on the same
workers. The clock test covers expiry, pause, duplicate dispatch, and changed
revision. Live model behavior and representative operator review remain open.

1. **Coordinator projection.** Feed a fixture plan, worker events and a
   report into the existing TUI. Show ephemeral worker rows independently of
   the transcript, support keyboard inspection, and keep the composer
   editable. Verify several workers updating at once and narrow terminals.
2. **Coordinator runtime.** Bind the same view to the outcomes journal and
   real worker sessions. Keep the existing direct-answer path. Use worker
   and attempt IDs to associate status, session and receipts. Prose can
   explain events; only recorded events establish progress or outcomes.
3. **Continuation.** Drive expiry and Continue now through the same guarded
   dispatch. Use a fake clock and fixture executor to exercise expiry,
   typing and paste at the boundary, pause, duplicate triggers, stale plan,
   missing authorization, and restart. Then rehearse explain → plan → parallel
   activity → report → automatic continuation with an operator.

## Reconcile interrupted work in one view

Show the goal revision, active assignment, remaining allowance and latest verified
effect from the journal. Coalesce repeated progress without discarding decisions.
On a correction, identify affected work and reconcile already committed effects
before dispatching a replacement.

Exercise a delayed worker reply, duplicate completion, terminal reconnect and
cancellation racing final verification. Compare browser and terminal views of the
same revision. Measure time to locate the next unresolved decision and ensure a
stale reply cannot close a revised goal.
