# Resume from a supplied canonical return card — expertise v3 candidate

Status: **worker-facing procedure independently reviewed; exact v3 definitions
and activations are recorded on both current expertise-arm revisions; the
controller and revised paired work passed independent review. Three Phase 2
arms were attempted: both angular arms returned outputs, while the cart
baseline exhausted the output cap without a final answer; cart expertise was
not dispatched. A separate exploratory review scored the angular pair against
the frozen requested-interval rubric and both outputs passed. This one-case
result does not establish use of saved state, a registered two-case comparison,
or an expertise effect. The cart case remains excluded and unscored.** See the
[`partial execution record`](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md)
and the [earlier endpoint preflight record](intent_to_outcomes_stage3_v3_execution_status_2026-12-04.md).
See also the [exploratory scoring record](intent_to_outcomes_stage3_pair_a_exploratory_addendum_2026-12-04.md).
The exact worker bytes are in
[`intent_to_outcomes_resume_expertise_v3.txt`](intent_to_outcomes_resume_expertise_v3.txt)
and have SHA-256
`d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590`. The Sol
review artifact is
[`intent_to_outcomes_resume_expertise_v3_sol_review.json`](intent_to_outcomes_resume_expertise_v3_sol_review.json)
with SHA-256
`10e10a86801b9327c04a02ef66313bce7d424236e087a37d63aebd6b2762b349`.
This version is deliberately limited to a worker that receives a read-only Ozagia
return card and saved continuation, with tools and journal access disabled.
It does not replace the broader operator procedure in v1/v2.

## Procedure

1. Read the complete return card. Check that it reports a completed Phase 1
   work item, a successful attempt, a current source revision, a passed review,
   and a supplied next task. Treat these fields as the controller's read-only
   projection; do not claim to have opened the journal or verified its hash
   chain yourself. The card intentionally contains no canonical IDs, evidence
   references, content digests, reviewer identity, or rubric details.
2. Read the saved continuation from beginning to end. Carry forward its
   definitions, assumptions, conventions, units, derivations, and unresolved
   work. Do not replace a stated convention with a different source
   convention without explaining the conversion.
3. Use the Phase 2 prompt to select the next bounded task. Reuse the checkpoint
   where it applies. Recompute only what the new task needs; do not claim that
   a result came from restored state if it can only be inferred from the new
   prompt.
4. If the card says the source revision is stale, the Phase 1 attempt failed,
   the review is absent, or the continuation is missing or inconsistent, stop
   and report the specific missing or conflicting field. Do not repair or
   invent canonical state.
5. Return the requested task result and enough working to score it. Do not
   claim to record an attempt, evidence, decision, approval, or external effect.
   The Ozagia controller records the model attempt and returned bytes in the
   canonical outcomes journal after the session.

## Applicability and exceptions

Use only when Ozagia supplies the bounded return card and the exact reviewed
continuation to the worker, the card is generated from the current source
intent revision, and the controller records the worker attempt. The same card,
continuation bytes, task prompt, model settings, and stateless session setup
must be supplied to baseline and expertise arms. Only this procedure may differ
between conditions. The worker has no journal, filesystem, network, or tool
access. This version does not authorize writes, approve gates, inspect hidden
source solutions, or provide a substitute for a human decision.

If the task requires a live journal query, project-specific scope resolution,
or an external effect, this version is not applicable; use the broader
reviewed operational procedure with its required interfaces and approval
gates. A missing or stale return card is an exception and requires the
controller to stop the arm before dispatch.

## Evidence and evaluation

The Phase 1 continuation and the return card are generated from canonical
records, then delivered identically to both paired arms. The source answer,
scoring rubric, full journal, and expertise provenance remain unavailable to
the worker. The model must not be asked to self-certify journal state. Score
task correctness separately from evidence that it used the saved continuation;
record elapsed time, correction/rescue work, and directly observed operator
attention separately. This candidate has no measured expertise effect.

Before use, preregister this reviewed content digest,
the arm order, the controller-generated card schema, and the revised Phase 2
prompt construction. Define the same immutable inactive v3 content on both
expertise intents only after that review. Do not modify the existing v2
definitions or run the current v2 treatment on these tasks.
