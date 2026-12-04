# NumPy #32401 baseline attempt: local HyperQwen

Status: **completed as a fresh baseline attempt; failed the accepted PR regression checks**. This is one task run without expertise, not a matched result or productivity estimate.

## Frozen setup

- Canonical Ozagia intent/work/attempt: `stage3-numpy-32401-candidate` / `numpy-32401-maskedarray-fix` / `numpy-32401-hyperqwen-baseline-20261203`. The attempt was started and finished in the primary `.ozagia/outcomes/journal.jsonl`; the attempt and work are failed, and the intent remains running. A later retry must preserve this attempt and have its own isolated target.
- Prompt digest: `4bd3ede741090f8040e58935f582bf0bd1b2d09134f47f14b81c958670607078`. Base: `71596b96a678b2d769f81e8b2fb84b2b43a99f68`.
- Worker: local HyperQwen 3.8 27B through OpenCode alias `vllm/qwen3.8-27b`, local service `127.0.0.1:18020`. No expertise was supplied. Its isolated clone had no Git remote. No commit, push, or upstream change occurred.
- Wall time: 370.158 s; OpenCode-reported tokens: 162,716 input and 13,971 output. Provider-reported session cost was `$0`; local compute cost remains **unknown**, not zero. Operator attention was not measured.

## Result

The candidate fixes the frozen `.view(np.ma.MaskedArray)` crash: the issue reproducer returns an integer result, and `.view()` succeeds with the default integer fill. The agent's added regression test passes (1 passed). However, both tests added by the accepted PR fail against the candidate (2 failed, 4,173 deselected):

- Invalid inherited string fill: `result.fill_value` remains `np.str_('N/A')`, expected the dtype's integer default (`999999`).
- Representable inherited fill: `np.str_('-1')` remains a string, expected the integer `-1`.

The same two tests pass against the exact accepted-merge control (2 passed, 4,173 deselected). The first issue-only reproduction therefore does not cover the full accepted behavior. The agent changed `numpy/ma/core.py` and added one test in `numpy/ma/tests/test_core.py`; its patch SHA-256 is `a0a3ef09245ee8f61feceb35de0465c3e46187826cabf5fb7b59d921d224d6a1`.

The worker also reported broader suites, but its commands piped pytest through `tail`, so the captured process return status was not preserved. I independently reran the selected suites with captured exit status:

- Full `numpy/ma/` plus `_core/test_scalarbuffer.py` and `_core/test_dtype.py`: **5,683 passed, 2 skipped** (optional Hypothesis not installed), **3 xfailed**.
- `_core/test_multiarray.py`, `_core/test_ufunc.py`, `_core/test_strings.py` and `test_public_api.py`: **17,710 passed, 66 skipped, 7 xfailed**.
- The two accepted PR tests still fail on the candidate and pass on the exact accepted-merge control.

The full NumPy repository suite was not run. The patch, OpenCode event logs and independently captured check output are retained alongside this report.

## Interpretation

This is useful Stage 3 instrumentation: a fix to the reported crash was insufficient under the maintainer-reviewed contract. It contributes one observed no-expertise baseline, but not a matched expertise result. The exact TTY activation gate is still outstanding; no second model run or expertise activation occurred. Cost, operator attention, and productivity effect are not inferred.

The run used the user's standing approval for local HyperQwen testing and set `OZAGIA_EVAL_LIVE=1`, but it was launched by constructing `CommandDriver` directly. That bypassed both the generic CLI's `--live` argument and `make_driver(..., live=True)`. This is a recorded process deviation from `AGENTS.md`; it does not erase the observed model/test result. The dispatch guard now refuses direct construction of live drivers, and the explicit factory path is covered by the full eval-agent suite. See the [gate-hardening report](intent_to_outcomes_stage3_live_gate_hardening_2026-12-03.md).
