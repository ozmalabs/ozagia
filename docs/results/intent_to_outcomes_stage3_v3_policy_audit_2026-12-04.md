# Stage 3 v3 policy audit — stop after incomplete pair (2026-12-04)

## Verdict

The frozen v3 execution is non-retryable after the cart baseline failure. Do
not dispatch the queued cart expertise arm under this v3 registration. The
controller requires a successful, terminal, exact preregistered predecessor
before dispatching the next arm. Cart baseline is the predecessor for cart
expertise; its failed attempt cannot satisfy that gate. This is consistent
with the v3 frozen run order and the explicit stop-on-failure direction for
this partial run.

The two angular responses are frozen in the canonical journal, but remain
unscored. This audit did not open, inspect, or score either response. No
expertise effect or matched two-case comparison can be reported from this run.

## Canonical state checked

Read-only inspection of the primary outcomes journal confirmed:

| Case / condition | Work ID | Attempt | Current state |
| --- | --- | --- | --- |
| Pair A expertise | `stage3-mit-angular-expertise-20261203-phase2-v3` | `attempt-1094f6ca466680e6` | completed / succeeded |
| Pair A baseline | `stage3-mit-angular-baseline-20261203-phase2-v3` | `attempt-cc6d00a39b226247` | completed / succeeded |
| Pair B baseline | `stage3-mit-cart-baseline-20261203-phase2-v3` | `attempt-f04d724d558ac96d` | failed |
| Pair B expertise | `stage3-mit-cart-expertise-20261203-phase2-v3` | none | queued; no attempt |

The corresponding output/failure evidence refs are `or-00000112-85bb3ad9944e`,
`or-00000116-65bd4a121a5a`, and `or-00000120-2212484849b1`. This audit read
only work/attempt state and protocol/controller definitions; it did not read
the two successful output artifacts.

## Basis

- Frozen protocol: [v3 preregistration](intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md),
  SHA-256 `fb0fb4d7850045a7cd870a9aa719087eb0b22b2348e43e39f581816fd9a0e827`.
  It specifies ordered execution and requires both outputs frozen before
  inspection/scoring. Its bytes remain unchanged.
- Controller: [`src/ozagia/eval/resumption.py`](../../src/ozagia/eval/resumption.py).
  `STUDY_CASES` (lines 39–82) binds pair B order to baseline then expertise;
  `_validate_predecessor` (lines 184–286) requires exactly one successful
  terminal predecessor attempt and completed current work; `run_arm` (around
  lines 827–838) invokes that validation for the preceding condition before
  dispatch. `retry_failed=False` and the existing-attempt refusal prevent
  reuse of the failed baseline work as a new v3 dispatch.
- Canonical execution: [partial execution record](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md)
  and [current execution status](intent_to_outcomes_stage3_v3_execution_status_2026-12-04.md).
- Independent pre-execution controller review: [dispatch review](intent_to_outcomes_stage3_v3_dispatch_review_2026-12-04.md),
  SHA-256 `d0bf1490285e1427186ac1385bdbcf5a728a824eb6a4d3731c04774647536fa0`.

## Future work boundary

Any later Pair A-only analysis must be published as a separately labeled
exploratory addendum with its one-case scope explicit; it cannot be presented
as the registered paired result or as evidence of an expertise effect. A new
complete comparison requires a new preregistration version and new work IDs.
Neither action is started by this audit. Preserve the existing v3 artifacts
and journal records unchanged.

## Later Pair A-only scoring addendum

After this audit, a separately labeled pre-score packet was registered and
reviewed by independent agent `/root/pair_a_blind_scorer`. This later
exploratory review found both responses pass the frozen requested-interval
criteria; it did not establish saved-state use or an expertise effect. This
does not change the audit's no-retry conclusion or complete the two-case
result. See the [score JSON](intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json)
and canonical evidence events `or-00000127-4d82d121a407` and
`or-00000128-4e9344c8f320`.
