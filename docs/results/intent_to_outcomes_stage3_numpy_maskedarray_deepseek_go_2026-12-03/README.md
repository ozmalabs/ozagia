# OpenCode Go DeepSeek baseline: NumPy issue #32401

Date: 2026-12-03. Status: **one successful no-expertise baseline; Stage 3 remains open**.

## Task and reference

The task is based on the real [NumPy issue #32401](https://github.com/numpy/numpy/issues/32401) and accepted [PR #32423](https://github.com/numpy/numpy/pull/32423), merged at `b265412e500cda2a2aa4b90c409807eda70523e5`. The BSD-3-Clause repository provides a published issue reproduction, accepted regression tests and maintainer-reviewed behavior. The separate existing [candidate card](../intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03.md) retains the exact pre-fix base and full review history.

The evaluator used the accepted merge commit with only the production fix reverted. The two PR-added checks passed on the accepted commit and failed after that hunk was reverted. This isolates the accepted behavior while retaining the PR tests in the checkout; it is not a rerun on the exact pre-fix commit.

## Model run

- Provider/model: OpenCode Go, `opencode-go/deepseek-v4.1-flash`.
- Arm: baseline, with no expertise activated.
- Frozen run prompt: [`agent-prompt.txt`](agent-prompt.txt). It is an abbreviated issue-derived prompt, not the exact bytes of the original candidate prompt; this variation is recorded so the run is not mistaken for an exact prompt replication.
- Run: one task, one repeat, `--live`, `OZAGIA_EVAL_LIVE=1`, `--max-total-usd 10`.
- Outcome: model repaired `MaskedArray._update_from`; tracked diff was limited to `numpy/ma/core.py`. The harness reports localized output and success.
- Model-side summary: 28 steps; 1,080,320 cached input tokens, 62,447 uncached input tokens, 5,224 output tokens and 8,928 reasoning tokens. Model wall time was 139.006s; total run wall time was 336.152s, including a 138.976s final check.
- The two accepted PR tests passed (**2 passed, 4,173 deselected**). The model's last reported `numpy/ma` run was **4,425 passed, 2 xfailed**. The evaluator check repeated the two focused tests after the model and passed.
- OpenCode reported session cost **$0.00**. Go accounts usage against an allowance, so this is not a provider dollar meter; the $10 harness ceiling could not estimate allowance consumption. No extra charge was reported. Treat the monetary cost as unknown.
- Operator-attention time and local compute cost were not measured.

The raw run JSON, transcript, configuration, check logs, patch extraction and pass/fail validation are preserved alongside this report. The model session did not write to the upstream repository.

## Interpretation and next gate

This is a single baseline on one task, with a prompt variant and no expertise. It adds evidence for the task-use framework and shows the accepted regression tests can serve as an oracle; it does not estimate expertise effect, productivity gain, cost per verified outcome or a stable model effect. Stage 3 still needs the exact TTY-approved expertise activation, a matched with-expertise arm on eligible held-out tasks, independent outcome review, direct attention/correction observation and defensible metering.
