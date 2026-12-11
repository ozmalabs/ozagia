# Instruction IR, I1: task report (2026-12-11)

Branch `instruction-ir-i1`, worktree `.worktrees/ir1`, base `83b7624`. Nothing is committed. The
canonical checkout was not touched. Measurement: [`2026-12-11_instruction_ir_i1_qwen.md`](2026-12-11_instruction_ir_i1_qwen.md).
Raw logs: [`instruction_ir_i1_qwen_2026-12-11/`](instruction_ir_i1_qwen_2026-12-11/).

**Status: both parts ran live and are scored.** Part A (IFEval, 100 prompts, reference verifiers) and
Part B (Exercism, 8 exercises, native Qwen agent loop) are complete. Part B has one interrupted run, which
is recorded, and one agent run that stalled at the gateway (also recorded). Neither is hidden.

This report supersedes the earlier blocker report of the same date. Both blockers are resolved: the IFEval
verifiers are vendored, and the Exercism corpus is vendored in place of `evaluation/agent_e2e/tasks.json`.

## Blockers resolved

1. **IFEval verifiers.** Vendored unchanged at `evaluation/instruction_ir/ifeval_vendor/` (google-research,
   Apache-2.0, `b8e0b28`), with LICENSE and SOURCE.txt. The eval adds that directory to `sys.path` and sets
   `NLTK_DATA`, only inside `load_official_verifier`. Dependencies are the new optional extra `eval-ifeval`
   in `pyproject.toml` (absl-py, langdetect, nltk, immutabledict). A missing dependency raises
   `OfficialVerifierUnavailable` with the extra's name. Nothing is imported at module load.
2. **Exercism corpus.** Vendored at `evaluation/instruction_ir/exercism/` (`exercism/python` at `455380b0`,
   MIT, 12 exercises). All 12 reference solutions pass their tests (test
   `test_every_vendored_reference_passes_its_tests`).

## Files

| file | status | purpose |
|---|---|---|
| `src/ozagia/eval/instruction_ir_i1.py` | modified (new in I1) | part A: fetch, sample, gold maps, arms, reference verifier adapter, cluster bootstrap, compile score, score CLI. Part B: corpus loader, fixed selection, workdirs, diffs, scope, test restore, transcript facts, agent run, compile step, batch runner with stop rules, controls, refresh, summary. CLI with dry and live modes. |
| `tests/test_instruction_ir_i1.py` | extended | 67 offline tests (was 30). The runner and scorer run on the toy fixture with real pytest, and on a fake native runner and fake compile model. None calls the network. |
| `tests/fixtures/instruction_ir_i1/exercism/toy-adder/` | new | a small exercise written for the tests (not Exercism), with its own `NOTICE.md` |
| `evaluation/instruction_ir/ifeval_vendor/` | vendored | verifiers |
| `evaluation/instruction_ir/exercism/` | vendored | 12 exercises |
| `pyproject.toml` | modified | optional extra `eval-ifeval` |
| `docs/results/2026-12-11_instruction_ir_i1_qwen.md` | new | measurement report |
| `docs/results/instruction_ir_i1_qwen_2026-12-11/` | new | raw logs, scores, selection, controls |

`REPO_SHAPE.md` was not regenerated.

## Gate evidence

**Part A dataset and sample.** `google/IFEval` at `966cd89`. The 100-prompt sample (seed 20261211, 157
constraints) is in `manifest.json`. Logs reference no other prompt (checked against the cache).

**Part A generation.** 400 calls (100 each of prose, ir_gold, compile, ir_compiled generation). 0 errors,
0 retries, no stop. `partA/run_summary.json`.

**Part A scoring.** Reference strict and loose from the vendored `evaluation_lib`, called unchanged. Prompt
and instruction level, per type, paired bootstrap (10,000 resamples, 95%). Results and intervals are in the
report and in `partA/score.json` and `score.md`.

**Part B controls (no model).** 24 controls on the 8 selected exercises: reference passes, stub fails, and
reference plus a test-file edit gives a `read_only` violation with the test restored and passing. All
as expected (`partB_dry/controls.json`).

**Part B runs.** 18 scored runs (9 per arm) and 1 aborted run. Tests passed in 17 of 18. Scope was clean in
all 18. Reference access was zero in all 18 scored transcripts and in the aborted run's transcript. The
native loop ran in plain mode with the same settings in both arms.

**Gates.** `--live` and `OZAGIA_EVAL_LIVE=1` were required for every live call. The key was read in-process
from its default file and never printed. A test checks the refusal.

## Checks

```
cd .worktrees/ir1 && .venv/bin/ruff check src tests
All checks passed!

cd .worktrees/ir1 && .venv/bin/python -m pytest -q tests/test_instruction_ir*.py
147 passed in 4.51s          (80 I0 + 67 I1)
```

The full suite was not run; the brief names only the instruction tests. `grep -F -f` on the key file finds
no key in `docs/results/instruction_ir_i1_qwen_2026-12-11/`.

## Calls and budget

| part | model calls | budget |
|---|---|---|
| A generation and compile | 400 | 450 combined with B's compile |
| B compile | 9 | (409 of 450 together) |
| B agent runs started | 19 (18 scored, 1 aborted) | 20 |
| B agent model turns | 146 (108 scored, 38 aborted) | each run at most 20 min |

## Deviations and decisions to review

1. **Compile recall scoring changed after the first pass.** The first pass read only the `criterion` key
   of acceptance nodes. After reading the output I changed it to read `text` as well and to count
   invariant texts. The first-pass numbers (recall 27.4%) are kept in `partA/score_pass1_criterion_key_only.*`.
   The threshold (Jaccard 0.5) and the greedy matching did not change. The acceptance-only figure is
   reported beside the primary one.
2. **Constants** (module level, listed here for review): `COMPILE_MATCH_THRESHOLD` 0.5 (supervisor
   decision), `BOOTSTRAP_RESAMPLES` 10000, `BOOTSTRAP_LEVEL` 0.95, bootstrap seed = sample seed,
   `AGENT_TIMEOUT_S` 1200 (the brief's ceiling), `TEST_TIMEOUT_S` 120 (scoring pytest), `PART_B_MAX_RUNS` 20,
   `AGENT_TEMPERATURE` 0 (requested), `AGENT_CHAT_KWARGS` thinking off (as in I0 and part A).
   The batch stop rule (stop on a gateway error, or after two agent timeouts in a row) is also a constant.
3. **Primer v0.1 was used for generation.** It was written for answering probes, not for generating text.
   The generation arms use it unchanged. Its effect is part of what was measured.
4. **`ir_gold` has a system message and restates constraints; prose has neither.** The gain of `ir_gold` over
   prose cannot be attributed to the map format. Stated as threat 1 in the report. A plain-prose control is
   the next thing to run.
5. **Part B scope rule.** The test file is `read_only`. The scope check runs before the restore, so a test
   edit counts as a violation, and the score uses the original test.
6. **Part B artefacts.** Pytest cache and bytecode writes are switched off for the agent's shell and for
   scoring. Any cache file the scorer sees is listed apart from violations (none were seen).
7. **Interrupted run.** `forth__prose__r1` was stopped at step 38 while still working. I stopped it to fix the
   scratch layout (the first six runs' scratch sat beside control copies of the reference solutions; their
   transcripts show no access to them, and the copies were then deleted). The run is kept in
   `partB/runs_aborted/` and counts toward the cap.
8. **One gateway stall.** `two-bucket__ir_compiled__r1` got no model reply for 20 minutes at step 6 and was
   recorded as `timeout`. The repeat (`r2`) passed in both arms. This was the only second-repeat trigger, and
   the repeat stayed within the cap.
9. **`partB/summary.json` fields.** `compile_calls` and `completed_runs` show the last invocation only. Totals
   are 9 compile calls (`calls.jsonl`) and 18 scored runs (`results.json`).
10. **Transcript facts were recomputed once.** When the reference-access rule was corrected, facts for the first six
    runs were recomputed from their transcripts (`exercism-refresh`). Tests, scope, tokens and timings were not touched.
    The old rule flagged the word `exercism` in the scratch path, which was a false positive.
11. **Part B selection rule.** The eight longest exercises by instruction characters, fixed before any run.
    The second-repeat rule takes the first disagreeing exercises by slug that fit the cap.
12. **Reference-access check is text-based.** It catches tool inputs that name the references, the repository
    or another run's directory. It is not a sandbox.

## Known gaps and open questions

- **IFEval gold gaps.** Prompt 30's gold list does not match its text (I1 review). I did not audit the other
  sampled prompts. The gold arm and compile recall both depend on the gold lists.
- **`docs/eval_agent.md`** refers to `evaluation/agent_e2e/tasks.json`, `pilot_opencode.md`, `validation.json`
  and `docs/features/AGENT_E2E_EVAL.md`. None of them exists in the repository. The Exercism corpus replaces
  the task file for Part B, and nothing in I1 reads the missing files.
- **Compile fails the schema for structural reasons.** The schema requires a verifier on every acceptance node,
  and IFEval prompts name no checks. Should the schema allow criteria without verifiers in a compile, or should the
  compiler be told to write checks? The owner should decide before I2.
- **Part B is at ceiling.** To measure scope or tests, the next exercise set needs tasks that the model fails
  sometimes.
- **Next step.** A plain-prose control arm with the same restated constraints (threat 1), then rerun `ir_gold`
  against it.

## Control step (2026-12-11, supervisor decisions)

Scope: the `prose_restated` control, the proposal validation mode, the compile recall audit, and a
Part B status line. Still uncommitted, in `.worktrees/ir1` on `instruction-ir-i1c` (base `0195f61`).
Results: [`2026-12-11_instruction_ir_i1_qwen.md`](2026-12-11_instruction_ir_i1_qwen.md), section "Control".

**Control arm (`prose_restated`).** 100 live calls, sequential, against the 120 allowed for this step.
0 errors, 0 retries, no stop. Format parity passed on 100 of 100 prompts for each of five checks
(`control/parity.json`). The control re-scores the Part A records and reproduces all Part A numbers and
comparisons exactly. Paired bootstraps, 10,000 resamples, 95%, prompt strict:

- restatement (`prose_restated` minus prose): +11.0 [+3.0, +19.0];
- format (`ir_gold` minus `prose_restated`): −3.0 [−11.0, +4.0];
- compiled (`ir_compiled` minus `prose_restated`): −6.0 [−14.0, +2.0]; loose prompt −9.0 [−17.0, −1.0].

The format effect is not shown. The earlier `ir_gold` gain over prose is the restatement.

**Proposal validation.** `validate_map(doc, mode="proposal")` accepts an empty `verified_by` and
`incomplete_acceptance` lists those nodes. The strict default is unchanged, and a test keeps the gold rule.
Part A compile validity: strict 13 of 100 (unchanged), proposal 83 of 100. 287 incomplete acceptance nodes
in 86 maps. The 16 proposal-invalid maps all use `text` in place of `criterion` (57 nodes).

**Compile recall.** The lexical score stays primary at 42.7% (67 of 157), reported as a lower bound. A hand
audit of 20 compiled maps (seed 20261212, 36 gold constraints) gives audited recall 83.3% (30 of 36), against
47.2% (17 of 36) for the lexical score on the same maps. Two lexical matches are distorted constraints, so
the lexical score is not a strict lower bound. Classifications: `compile/audit_classifications.json`.

**Part B.** At ceiling. Nothing run.

**Deviations and decisions to review:**

1. The brief asked for the IR system message and also for no primer. The IR system message contains the
   primer, so the control sends the task line only (`GEN_TASK`). The parity check records the primer as the
   format difference.
2. Only 3 of 157 `ir_compiled` constraint texts match gold verbatim. That is expected, because the texts come
   from the compile model. The parity check does not require a match for that arm.
3. The compile audit is a hand classification by the agent that wrote the report. It had no second coder and
   read the first write-up before classifying. The sheet omitted the lexical matches. Get a second reviewer for
   the 36 classes before relying on 83.3%.
4. New constants: `AUDIT_SEED = 20261212`, `AUDIT_SIZE = 20`, `VALIDATION_MODES`, `CONTROL_ARM_ORDER`,
   `REQUIREMENTS_HEADING`. The audit seed is a sampling seed, not a tuning value.
5. Prompt 30's gold list (quotation twice, no lowercase constraint) and prompt 3311's gold list (omits
   `objective`, which the prompt names) are gold gaps. Both arms share them.
6. Source changed after the live run began: none. Later edits were tests and docs only, mainly
   test expectations that I got wrong on first run.

**Checks.**

```
.venv/bin/ruff check src tests
All checks passed!

.venv/bin/python -m pytest -q tests/test_instruction_ir*.py
166 passed in 5.00s          (test_instruction_ir.py 84 incl. 4 new; test_instruction_ir_i1.py 67; test_instruction_ir_i1_control.py 15)
```

The full suite (`.venv/bin/python -m pytest -q`) did not finish within a 15-minute limit, so it is not
reported as passing. `REPO_SHAPE.md` was not regenerated. A grep of the key file's contents found nothing in
the new logs or the docs.
