# Stage 3 pilot evidence assessment

Date: 2026-12-02. This assessment uses only checked-in local pilot artifacts
and repository records. It does not claim Stage 3 exit or a causal effect.

## Candidate selected

The best existing local HyperQwen evidence is the pre-registered paired-frame
smoke in [the frame-smoke report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md).
It compared the same timeout-default task with and without caller evidence
about the legacy `timeout=0` contract. An independent test validator checked
both the visible default behavior and the withheld zero-value behavior.

| Measure | Context A | Context B |
| --- | ---: | ---: |
| Correct full outcomes | 3/3 | 0/3 |
| Visible checks passed | 3/3 | 3/3 |
| Harness wall time, median | 16.958 s | 8.575 s |
| Harness wall time, range | 9.597–22.018 s | 6.962–8.660 s |
| Rescue prompts | 0 | 0 |

The full outcome is the withheld assertion that explicit zero retains its
legacy meaning while changing the default. B changed the default but retained
truthiness-based handling, so it failed that assertion. The fixture test and
pre-run registrations are preserved and hashed in the report's artifact
directory. The local endpoint's sampling default was not recorded, and the
six runs share one synthetic task. These values therefore describe this
bounded frame smoke only; wall time is not operator time or time to verified
real-work outcome.

The one transfer task is not independent: its retry-count sentinel uses the
same falsy-value pattern. It passed 1/1 with the A-style context, which is
evidence of transfer to a near-neighbor, not an independent held-out result.

## Why no new run is scored as Stage 3 evidence here

The repository has a manual starting expertise candidate for resuming from
canonical state, and an existing local HyperQwen-to-MCP smoke, but no captured
real work episode where the model resumed an operator's interrupted intent,
used that candidate, produced a verified outcome, and exposed a matched
without-expertise run. Existing coding examples with test labels are synthetic
fixtures or test tasks; relabeling them as real operator outcomes would invent
the population and expertise applicability. Existing model studies also do
not record expertise author/review/maintenance time or directly observed
operator attention.

The frame smoke is useful as a bounded model-context pilot and an initial
expertise hypothesis: when changing a default, preserve documented legacy
caller behavior for explicit sentinel values, and test that behavior
separately from the new default. Applicability is limited to behavior-changing
default edits with known callers; it says nothing about unrelated changes.
The smoke does not test canonical expertise activation, dependency resolution,
attempt pins, revocation, or reuse without authoring-model calls.

## Next defensible real-work pilot

Use the next operator-selected Ozagia task that already has an outcomes intent
and an independently checkable acceptance test. Before work starts, the
operator records the acceptance test/source and selects whether the task is
within the expertise candidate's applicability. Run one bounded local
HyperQwen attempt with the manually authored expertise active and pinned; use
the existing journal to retain start, finish, evidence, expertise pin and
revision references. Record author/review/maintenance minutes separately
from model wall time and token counts. The operator records any attention or
resumption intervals directly; do not infer them from logs.

For a matched comparison, select a second held-out task from a different
source case before inspecting its model result. Establish its expected outcome
from its existing acceptance test and repository evidence, not from model
output. Run the same model and harness without the expertise, with order
interleaved if further repeats are feasible. Include an escalation case only
when an existing acceptance criterion requires escalation; do not invent one.
If no second independently sourced task exists, report a single-case
instrumentation pilot and leave the comparative effect undefined.

The existing scorer can then report paired correctness, execution time/cost,
expertise setup overhead, and amortized cost/time per verified expected
outcome. Keep local provider spend as unknown unless a defensible metering
source exists; `$0` billing is not zero compute cost. Preserve the case source,
acceptance-test reference, run/evidence IDs, exact expertise version and
content digest, model/service identity, and scorer inputs with the report.

## Exit evidence still missing

- At least one independently sourced held-out expertise comparison with
  expected outcomes and evidence quality reviewed independently of the model.
- A bounded research run with the manually authored expertise, applicability
  conditions, observed exceptions, and author/review/maintenance overhead
  recorded.
- Demonstrated reuse without authoring-model calls, plus activation scope,
  dependency resolution, attempt pinning and revocation behavior in the actual
  run path.
- Empirical forecast accuracy from an explicitly justified cohort and
  follow-up policy; caller-selected membership alone is not validation.
- Real quota readings or provider metering calibration, in addition to the
  existing simulated evaluator and journal-atomic admission fixture.

The prior frame-smoke result is a starting signal and measurement example. It
does not satisfy these criteria or establish Stage 3 exit.

## Repository-history candidate audit (2026-12-02)

A source-history check considered two real Ozagia fixes as possible held-out
cases: `2d001fd` adds an excessive JSON-nesting guard in
`src/ozagia/harness/structured_output.py`, and `7a893c8` fixes reporting of a
fast daemon exit in `src/ozagia/harness/session.py`. Both commits change only
the implementation file; neither includes an independent acceptance test or
pre-task registration. The current test tree does not contain a regression test
for the JSON-depth guard. More importantly, neither change tests whether
“resume from canonical state” expertise applies, and no operator-selected
intent, independently sourced task acceptance or matched no-expertise run is
attached to either history. Treating them as Stage 3 held-out cases would
misstate provenance and applicability. They remain possible engineering replay
fixtures, not human workflow outcome evidence.

The next pilot should be selected from one or more real operator intents whose
acceptance checks already exist independently of model output. Before dispatch,
record the task source, expected result, expertise applicability, comparison
condition, and author/review/maintenance effort. If only one suitable intent is
available, report instrumentation only and leave the matched effect undefined.
The runnable blank preregistration and observation sheet is now in
[`intent_to_outcomes_stage3_real_case_preregistration.md`](intent_to_outcomes_stage3_real_case_preregistration.md).
