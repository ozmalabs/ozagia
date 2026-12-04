# Stage 7 offline evaluation of a signed expertise import · 2026-12-04

## Result

The local Stage 7 workflow now links a signed imported expertise package to a
bounded held-out comparison recorded as canonical outcome evidence. The path
is offline: it verifies an import already present in the selected journal,
resolves typed case evidence from that same intent and revision, derives the
comparison from those evidence records, and records a replay-validated
comparison evidence record. It does not activate the imported version.

The recorder requires a signed package provenance pin, exact package digest,
expertise definition/version/content digest, and publisher-key fingerprint.
Each case must reference three earlier evidence records: an independently
sourced expected outcome, a baseline arm and a with-expertise arm. The
with-expertise source evidence must pin the same package and definition. The
evaluator derives all outcome and metric values from those records; callers
cannot provide a second, conflicting set of score values. Input is limited to
four cases and the canonical journal detail bound. The projected score is
recomputed on replay from the imported definition and source evidence refs.

The imported package must be inactive when this evaluation is recorded. The
path never calls activation or changes a gate. Tests verify default inactive
state, refusal of unsigned imports, refusal of mismatched package evidence,
refusal after activation, exact idempotent retry, reopened-journal projection,
and replay refusal after a co-mutated package pin and digest. All test journals
are disposable temporary directories; the primary journal was not opened or
modified.

## Limits

The evidence API is a trusted internal integration. It checks that cited
records exist, are current-revision, have the typed shapes, and bind to the
package; it does not authenticate who supplied the task answer or metrics,
inspect the referenced artifact bytes, or establish independent human review.
The descriptive score is not a causal estimate and does not prove that a model
actually consumed the package. No network fetch, live model call, publication,
organization key, automatic activation or policy approval occurred. This
closes a local evidence-link gap only; Stage 7 remains open for its organization
trust, disclosure, privacy, publication and end-to-end withdrawal requirements.

## Verification

```sh
.venv/bin/python -m pytest -q \
  tests/test_outcomes_expertise_eval_journal.py \
  tests/test_outcomes_expertise_eval.py \
  tests/test_outcomes_expertise_package.py \
  tests/test_outcomes_expertise_package_signing.py
.venv/bin/ruff check \
  src/ozagia/core/outcomes/expertise_eval.py \
  src/ozagia/core/outcomes/state.py \
  tests/test_outcomes_expertise_eval_journal.py
git diff --check -- \
  src/ozagia/core/outcomes/expertise_eval.py \
  src/ozagia/core/outcomes/state.py \
  tests/test_outcomes_expertise_eval_journal.py
```

Results: **27 passed in 2.36s**; scoped Ruff passed; scoped `git diff
--check` passed.

| File | SHA-256 |
| --- | --- |
| `src/ozagia/core/outcomes/expertise_eval.py` | `6d3963e471b2760bf2aff460d3d4e8994a61d90d470aa53b4fe820564d3f7893` |
| `src/ozagia/core/outcomes/state.py` | `6c1d989c00b2a96e476a30e314b8a1b18c0083f201a9dfc615f7d1c1fa3a090a` |
| `tests/test_outcomes_expertise_eval_journal.py` | `57d468c14c4166a6e9ad4658c34cc0dca488901cadf17e240d01848af82bca8a` |
