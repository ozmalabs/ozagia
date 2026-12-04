# Stage 3 real case: pytest JAX approx regression

Status: **run and independently reviewed**. This is a single-case
instrumentation run, not a matched expertise comparison and not evidence of an
expertise effect.

## Frozen task and oracle

- Task source: pytest issue [#15284](https://github.com/pytest-dev/pytest/issues/15284),
  opened 2026-10-28. It reports that `jnp.array(42) == pytest.approx(
  jnp.array(42), rel=1e-3)` worked in pytest 9.1.1 and raises
  `NotImplementedError` in 9.2.0 because JAX does not implement `.flat`.
- Accepted outcome held back until after the model run: pytest PR
  [#15285](https://github.com/pytest-dev/pytest/pull/15285), merged 2026-10-30.
  No PR patch, PR review text, merge commit, or post-fix source was copied into
  the model's checkout or prompt.
- Independent acceptance result fixed before dispatch: the minimal JAX scalar
  example passes, pytest's focused approximate-comparison tests pass, and the
  change includes a regression test. This expectation is based on the reported
  failure and the merged issue resolution; it was recorded before the model
  run. The model is not asked to reproduce the exact accepted implementation.
- Frozen upstream base: `a7b2446ee41a7298d3a0bc22c52f3b8bacae1566`.
- Clean source checkout: `/tmp/ozagia-pytest-15284`, detached at that SHA.
  The acceptance expression was first run outside the checkout using
  pytest `9.2.0.dev427+ga7b2446ee` and JAX `0.12.1`; it failed at
  `_contains_decimal` when JAX's `.flat` raised `NotImplementedError`.
- Frozen oracle script SHA-256:
  `47c8f52d86912b7a34134bba4502b49130cea4b68fa46ac601dd94b78d381fb8`.
- Canonical Ozagia outcomes journal: `.ozagia/outcomes/journal.jsonl` in the
  Ozagia checkout. Intent `stage3-pytest-15284`, revision hash
  `0fb0036c20911e34b5962504062ba15a5e75d96fd1384621181088a9f4b422f9`, work
  `pytest-15284-fix`, attempt `pytest-15284-deepseek-v41-flash` were created
  before dispatch. The pytest checkout is only the isolated effect target;
  it does not create a second workflow journal.
- Expertise: **none supplied**. This was a fresh issue task; the agent did not
  resume by reading the canonical intent summary, gates and evidence. The run
  therefore does not test the resume-from-canonical-state candidate or
  establish its applicability.
- Model: OpenCode Go `opencode-go/deepseek-v4.1-flash` (DeepSeek V4.1 Flash
  1017 as listed by OpenCode at registration). One bounded live session only;
  the accepted PR remains sealed until the session has ended. User authorized
  this model run with a $10 ceiling. OpenCode Go reports a covered allowance
  rather than per-session USD; record token counts and calculate a conservative
  list-price upper bound after the run. No further model request is authorized
  by this preregistration. OpenCode's [Go plan and usage documentation](https://opencode.ai/docs/console/go/)
  lists Go at $10/month and describes shared allowance and extra-usage
  behavior; the [model metadata endpoint](https://opencode.ai/inference/go/v1/models)
  provides this model's token prices and peak multiplier.
- Allowed scope: the disposable pytest clone at the frozen base, the supplied
  regression, nearby pytest tests, and an implementation/test change. No
  upstream network lookup, PR/branch access, commit, push, or external effect.

## Run record

| Field | Observation |
|---|---|
| OpenCode session/run directory | `ses_dc7042880ffeQMjJmJTTGXST17`; retained run artifacts are in `intent_to_outcomes_stage3_real_case_2026-12-03/` |
| Model wall time and tokens | 136.277 s; 45,894 input, 748,544 cached input, 3,520 output, 9,088 reasoning tokens. OpenCode Go project stats are retained in `intent_to_outcomes_stage3_real_case_2026-12-03/opencode-stats.json`. |
| Cost basis and upper bound | OpenCode Go reports `$0` session cost because usage is subscription-covered. At the published list rates, counting all reported input and cache-read tokens plus output and reasoning at peak 2x rates gives a conservative upper bound of `$0.034`; below the authorized `$10`. |
| Changed files and diff digest | `src/_pytest/approx.py`, `testing/python/approx.py`; model diff SHA-256 `442d226999fbd30b87b2fbcd44f5c056a74e123275c6b2f10491da6d826317dc`. No commit or push. |
| Minimal JAX example result | **Passed** independently after the session in the JAX-enabled frozen-base venv: 1 passed. The model session itself could not run JAX because its shell environment lacked that optional dependency. |
| Focused pytest result | Candidate's approx module: **180 passed**. |
| Independent comparison with issue/merged PR/review | Issue #15284 and approved/merged PR #15285 agree on the JAX defect. The PR's three parameterized custom-array cases were then run against the candidate: **3 failed, 180 passed**, all on the reference's single-conversion assertion. Separate accepted-code control: **182 passed** plus JAX reproduction **1 passed**. See `intent_to_outcomes_stage3_real_case_2026-12-03/comparison-checks.txt`. |
| Outcome evidence record and attempt result | Recorded in the canonical `.ozagia/outcomes/journal.jsonl`; the agent attempt is **failed against the review-expanded acceptance check**. The preregistered JAX behavior passes, but the proposed alternative conversion strategy fails the maintainer-approved reference tests. |
| Deviations, rescue, or correction effort | No second model run, no human code correction, no upstream write. Reference tests were fetched and applied only after the model session had ended. |

The first CLI launch was rejected by argument parsing because `--auto` was
passed twice (the Ozagia harness already supplies it); it ended before provider
dispatch and consumed no model tokens. The corrected launch used one session
and a 240-second wall-time limit.

The model's approach converted array-like values inside `_contains_decimal()`
before the normal approximate-comparison conversion. The JAX scalar case works,
but the accepted review tests show this causes a second conversion for custom
array-like values. This is a concrete review gap, not a failure of the frozen
JAX reproduction. The model's isolated output is retained in the artifact
directory; it remains uncommitted and is not an upstream contribution.

## Interpretation boundary

The run demonstrates the capture and independent-review path on a real task.
The preregistered behavior passed, but the supplemental accepted-PR test exposed
a correctness/performance regression in the alternative implementation, so the
agent result is not accepted as complete. One task also cannot estimate matched
with/without-expertise differences, stable task success, productivity gain,
expertise overhead, or quota/forecast calibration. Stage 3 remains open.
