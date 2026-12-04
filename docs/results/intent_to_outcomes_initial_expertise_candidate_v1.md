# Starting expertise candidate: resume from canonical state

Status: **manual candidate v1; review and adapt before activation**. This is a
starting procedure for Ozagia-managed work, not an empirically validated
productivity intervention. Its purpose is to restore the operator's place in
the work and keep decisions and effects attached to one journal.

## Procedure

1. Read the current intent summary and one bounded `return-to-work` page. Check
   the revision, current work, blockers, decisions, evidence references and
   continuation cursor. If history is truncated, continue from the cursor
   before acting.
2. Treat only a recorded decision for the exact current gate as approval.
   Pending requests, consultation agreement and a proposed outcome do not
   authorize an effect or branch selection.
3. Confirm the exact project link and active scope for any project-bound work.
   Check the target base, current intent revision and unresolved effects before
   proposing a write.
4. Choose one bounded next action that follows the projected dependencies.
   Record the attempt, validation evidence and outcome in the canonical
   outcomes journal. Do not infer success from elapsed time or a tool response
   without linked verification evidence.
5. When interrupted, record the interruption and resume observations where
   available. On return, repeat the summary check, then measure directly
   observed operator attention separately from elapsed run time.
6. If the journal reports a gap, stale revision, missing gate, revoked scope,
   or uncertain effect, stop at that boundary and follow its recovery path.
   Do not work around the journal with an untracked write.

## Applicability and exceptions

Use when the task is tracked by an Ozagia intent in the canonical local
outcomes store and the operator can inspect its current evidence and gates.
This candidate does not cover untracked work, remote/distributed journals,
automated approval, organization identity, or external calendar and messaging
actions. A missing or truncated summary, unresolved write, stale scope, or
unclear operator decision is an exception to the normal procedure and requires
reconciliation or human review before continuing.

## Evidence and evaluation

- The Stage 1B native pilot records one local effect, validation receipt,
  required review gate, later decision and replay in the same outcomes journal.
  It demonstrates the procedure's local safety checkpoints, not time saved.
- The return-to-work summary and journal cursor have offline pagination and
  replay tests; those tests establish implementation behavior, not a human
  resumption benefit.
- Local session-history findings motivate showing the blocker and next action
  on return. Parnin and Rugaber report that only 10% of the studied sessions
  resumed programming activity within one minute after interruption, based on
  10,000 sessions and a survey of 414 programmers. This is rationale for
  measuring resumption, not a target or an Ozagia effect estimate
  ([paper](https://doi.org/10.1007/s11219-010-9104-9)).
- A small model-specific paired-frame pilot is now available in the
  [HyperQwen smoke report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md),
  but it evaluates legacy-caller context on a synthetic coding edge case; it
  does not validate this resume-from-canonical-state procedure. No attention
  sample, independent expertise-held-out outcome or causal estimate validates
  this candidate. Capture outcome quality, time to verified completion,
  directly observed attention, interruption recovery, correction/rescue effort
  and exceptions during the first three real outcomes. Revise or discard the
  procedure from those observations.

## Recording a reviewed version

Create an immutable, inactive expertise version with `expertise-define`, using
this document as the content file and its cited reports as provenance refs.
Review the applicability fields and text for the specific intent before
activation. Activation is a separate terminal-confirmed operation; no model
call is required to author, import or review this candidate.
