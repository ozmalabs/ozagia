# Stage 3 candidate: NumPy MaskedArray dtype-changing ufunc

Status: **preferred independent science-library case; exact pre-fix failure
and accepted-code targeted tests verified; task prompt frozen, candidate
recorded in the canonical outcomes journal, and one local baseline attempt
independently checked against the accepted PR**.

## Reference history

- Repository: `numpy/numpy`
- Issue: [#32401](https://github.com/numpy/numpy/issues/32401), opened
  2026-08-24 and closed through the fix. It reports a stale string
  `MaskedArray.fill_value` surviving `np.strings.find`, which changes the
  result dtype to an integer; a later `.view(np.ma.MaskedArray)` raises a
  `TypeError`.
- Accepted PR: [#32423](https://github.com/numpy/numpy/pull/32423), merged
  2026-09-02 as
  [`b265412e500cda2a2aa4b90c409807eda70523e5`](https://github.com/numpy/numpy/commit/b265412e500cda2a2aa4b90c409807eda70523e5).
- Exact pre-fix base: `71596b96a678b2d769f81e8b2fb84b2b43a99f68`, the
  parent of the first PR commit (`fe4f04e12d42ed3ca83149df9210db4645a7ccd0`).
  The PR head observed during source review is
  `38b644d2ef673fbae69d085eff0e7f71907d5058`.
- Review trail: maintainers Nathan Goldbaum and Matti Picus reviewed and
  approved the changes. Review comments led to platform-neutral int32/int64
  expectations, correction of a castable-value corner case, complex-to-real
  warning coverage and release-note changes. The PR records 88 passing checks.
- Release confirmation: NumPy 2.5.3 release notes describe resetting an
  invalid inherited fill value to the default for the new dtype.

## Frozen task intent and acceptance oracle

On the pinned pre-fix base, investigate and fix the stale inherited
fill-value behavior when a dtype-changing ufunc creates a `MaskedArray`.
The exact issue reproducer should fail before the fix and pass after it:

1. Build a masked string array with `fill_value='N/A'`.
2. Apply `np.strings.find`, producing an integer-dtype masked result.
3. Confirm the result has a valid fill value for its dtype and that
   `result.view(np.ma.MaskedArray)` succeeds.
4. Preserve a representable inherited fill value rather than resetting it.
5. Run the PR's accepted regression tests and review-expanded checks in a
   separate reference checkout; compare behavior, not patch text.

Keep the PR diff, review comments, expected behavior and accepted-code
checkout hidden from the worker until its first attempt ends. Freeze the
prompt, environment and check list before dispatch. Record commit, input
digest, logs, patch digest, cost source, duration, direct correction/rescue
and reviewer decision in one canonical outcomes journal.

The candidate prompt is frozen at
[`task-prompt.txt`](intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03/task-prompt.txt),
SHA-256 `4bd3ede741090f8040e58935f582bf0bd1b2d09134f47f14b81c958670607078`.
It exposes the issue reproduction and task scope but
not the PR or review material.

## Local source verification

- The exact pre-fix base was built from `71596b96a678b2d769f81e8b2fb84b2b43a99f68`
  on Python 3.14.8. NumPy reported version
  `2.6.0.dev0+git20260824.71596b9`; the frozen reproducer produced an int64
  result with inherited fill `N/A`, and `.view(np.ma.MaskedArray)` raised the
  expected `TypeError: Cannot convert fill_value N/A to dtype int64`.
- The exact accepted merge commit
  `b265412e500cda2a2aa4b90c409807eda70523e5` was built from source on the same
  Python. It reported `2.6.0.dev0+git20260902.b265412`; the invalid inherited
  fill reset to `999999`, `.view()` succeeded, and a representable `-1` fill
  remained `-1`.
- The PR-added tests
  `test_fillvalue_reset_after_dtype_changing_ufunc` and
  `test_fillvalue_castable_after_dtype_changing_ufunc` passed against that
  build: **2 passed, 4,173 deselected**. The test file was copied to `/tmp`
  before pytest collection to avoid importing the checkout as an unbuilt
  source tree. This is focused PR-test evidence, not a full NumPy suite run.
- A separate wheel smoke on NumPy 2.5.2 also reproduced the issue; 2.5.3 is
  the first release whose notes describe the fix. The exact commit checks
  above are the decisive base/control evidence.

The candidate input digest is the SHA-256 above. The canonical journal
contains intent `stage3-numpy-32401-candidate`, work
`numpy-32401-maskedarray-fix`, evaluator-oracle evidence and one finished
no-expertise baseline attempt (records 18–23). The attempt fixes the issue
reproduction but fails both accepted PR-added tests; the accepted merge passes
both. The work item is failed and the intent remains running. No expertise was
activated. See the [baseline result](intent_to_outcomes_stage3_numpy_maskedarray_baseline_2026-12-03.md).
This remains single-case instrumentation, not a matched expertise result.

Exact build commands, outcomes and limitations are retained in
[`validation.json`](intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03/validation.json).
An independent preregistration review found and removed one mild prompt hint
that had come from the PR review rather than the issue. Its suitability and
scope findings are in
[`prompt-review.md`](intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03/prompt-review.md).

## Scope boundary

The requested behavior is limited to invalid inherited fill values copied
through dtype-changing ufunc results, plus preserving values that remain
representable. It does not claim to fix all `MaskedArray` fill-value casting
paths. Follow-up PRs #32508 and #32562 soon addressed adjacent floating-point
invalid-cast and constructor paths. Those are valuable boundary checks and
must not be silently folded into the original issue's acceptance scope.

This is an independent numerical/scientific-library case, unlike pytest
#15284. It is a strong candidate for a Stage 3 paired resumption study because
the issue-to-reproduction-to-code-path-to-regression-test workflow has natural
checkpoints. Its base failure and accepted-control tests are reproduced in
disposable checkouts, the prompt received independent review, and the candidate
and first attempt are recorded in the canonical journal. The fresh local
HyperQwen run fixes the issue reproducer but fails the two accepted PR tests;
the reference implementation passes them. No expertise was activated and the
run does not establish an expertise effect.
