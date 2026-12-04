# Stage 3 v5 follow-up proposal

Date: 2026-12-04. Status: **independent review complete; revisions required
before preregistration.** This proposal is not frozen, registered, or
dispatch-authorizing. The v4 run remains append-only and unretried. See the
[independent readiness review](intent_to_outcomes_stage3_v5_independent_review_2026-12-04.md).

## Evidence that motivates the revision

The v4 CASE_B prompt requested a plateau velocity and interval, but its rubric
additionally required the duration as a separate field. The returned
`[T,5T]` interval entails `4T`, while the independent reviewer rejected the
answer for not writing that implication separately. The canonical rejection
and pair skip remain historical facts; the registered comparison is
inconclusive because prompt and rubric output requirements were inconsistent.
The canonical post-run audit is `or-00000164-b3db0a390e07`.

CASE_A reached its 2,048-token response cap and returned no nonempty text. The
runner recorded neither the provider's `finish_reason` nor enough information
to distinguish an output-limit stop from another no-text response. The
failure was not retried. The present evidence does not establish why it
stopped.

## Proposed changes

1. Freeze a new package version. In CASE_B, request the plateau's velocity,
   interval, and duration as three explicit fields. Keep the physical expected
   values and all existing criteria unchanged. The rubric should say that all
   three fields must be explicit and correct; an interval alone does not fill
   the separate duration field. Update every prompt digest, manifest,
   controller pin, and registration schema that depends on the package.
2. Consider a uniform 8,192 completion-token cap for all six possible calls,
   retaining zero temperature, no tools, 300 seconds per call, no retries,
   the six-call ceiling, and identical settings across Phase 2 conditions.
   This is risk allowance, not a demonstrated fix. It raises the maximum
   completion bound from 12,288 to 49,152 tokens; the local provider reports
   no billable cost, but runtime and energy remain measurable and provider
   output limits still apply.
3. **Implemented as a diagnostics-only change in the current tree.** Native
   text calls now record only a bounded allowlisted `finish_reason` value
   (`stop`, `length`, `content_filter`, `tool_calls`, `function_call`,
   `other`, or null) in the summary and canonical attempt evidence. Tests
   verify that arbitrary provider strings are reduced to `other`. No provider
   response body or hidden reasoning is persisted. This does not explain the
   prior CASE_A failure; the old summary cannot be retroactively populated.
4. Implement a versioned, hash-pinned v5 package and registration/claim/replay
   path while preserving v4 replay. Verify exact outgoing request bytes and
   aggregate limits, terminal skips, no retry, score embargo, and refusal of
   generic attempts that bypass study claims. Then request fresh independent
   review of the exact package, task fit, scoring criteria, controller changes,
   and tests before preparing a new seed, IDs and registration in the canonical
   journal. Keep the existing user approval and live-driver gates, and do not
   reuse v4 attempts or outcomes.

## Decision required before any future dispatch

This proposal does not itself authorize a new call. Independent review must
confirm the prompt/rubric alignment, the larger local output cap and its
aggregate limit, the diagnostic field's privacy/safety properties, and the
updated controller hashes. Only after that review and a fresh registration
could a new study run. Even a completed v5 study would need enough independently
scored returned answers to support a matched expertise comparison; a pair of
Phase 1 answers or zero-answer packets cannot close the empirical Stage 3
exit.
