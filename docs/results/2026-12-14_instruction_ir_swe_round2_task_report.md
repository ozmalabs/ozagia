# Instruction IR, I1c round 2: task report (2026-12-14)

**Status: complete. All 36 agent runs finished, and the round did not stop early.** Results: [`2026-12-14_instruction_ir_swe_round2_qwen.md`](2026-12-14_instruction_ir_swe_round2_qwen.md). Redacted outputs: [`instruction_ir_swe_round2_qwen_2026-12-14/`](instruction_ir_swe_round2_qwen_2026-12-14/).

Worktree: `.worktrees/swe2`, branch `instruction-ir-swe2`, base `a1fbc8a`. Nothing committed. The main checkout was not touched. `REPO_SHAPE.md` was not regenerated. State directory (all run state, outside the worktree): `/home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs/`.
Module: `src/ozagia/eval/instruction_ir_swe.py`. Tests: `tests/test_instruction_ir_swe.py`.

## Headline

- Resolved: `prose` 2 of 12, `prose_requirements` 2 of 12, `ir_compiled` 4 of 12. Paired exact McNemar p = 0.50 (`ir_compiled` vs `prose`) and p = 0.63 (`ir_compiled` vs `prose_requirements`). Neither is significant at 12 pairs.
- Constraints: all 36 runs met all their checks.
- Compile validity: 3 of 12 valid on the first pass. 12 of 12 valid after one repair (9 repairs).
- Step cap: 23 of 36 runs hit 200 steps. Twenty made no edit.
- Loops: ten runs repeated one identical tool call 93 to 192 times in a row. This is the main finding. Loop detection is proposed for round 3, not built.
- Exit reasons: `done` 12, `max_steps` 23, `model_error` 1 (`seaborn-3069` `prose`, kept as not resolved and not rerun).
- Reference-access flags: 3 runs, all false positives from the state directory's name.

## Model pin, checked before and after the run

- `qwen4.service`: active since `Sat 2026-12-12 18:59:10 AEDT`, `MainPID` 2266713. Unchanged after the round.
- Weights part 1: 20,516,282,336 bytes, mtime 2026-12-12 18:20:59 +1100. Matches `provenance.json`.
- Weights part 2: symlink to `UD-IQ4_XS/...-00002-of-00002.gguf`, 11,520,258,240 bytes, mtime 2026-12-04 23:01:48 +1100. Matches.

## Resume command run

```bash
cd /applications/data/projects/ozmadev/ozagia/.worktrees/swe2
S=/home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_swe run --live --state "$S" \
  --model-label "Swift fine-tune of Qwen4-35B-A3B (IQ4_XS)" \
  --weights /scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf \
  --served-since "2026-12-12 18:59:10 AEDT"
```

Started in the background with output to `/tmp/ozagia_swe_ir_round2/resume.log`. The final line reads `{"isolation": false, "gateway": {"listed": true, "count": 1}, "completed_runs": 36, "compile_calls": 21, "stopped": null}`. `isolation: false` is the probe result: the external host was not reachable. Nothing is pending.

## What changed before the resume

The owner's decisions, and how each was applied:

1. **Seaborn `prose` run kept, not rerun.** Its record is unchanged. Its stored `exit_reason` is `error`, and its `exit_class` is derived as `model_error` (step 108, after model output).
2. **Stop rule.** The code stopped on any native `error`, which contradicted the owner's decision. Before the resume I changed the stop logic in `src/ozagia/eval/instruction_ir_swe.py`:
   - `classify_exit` gives each run an `exit_class` (`done`, `max_steps`, `model_error`, `timeout`, `infrastructure`, `infrastructure_timeout`). The native `exit_reason` is kept.
   - `error` with model output is `model_error`, a run outcome. `error` before any model output (`steps == 0`) is `infrastructure`. The round stops on that at once. `timeout` before any output counts toward a stop, and two in a row stop the round. `timeout` after output is a run outcome.
   - `run_plan` stops only on those infrastructure classes, or on a provenance or missing-compile failure, as before.
   - This edit is in the stop logic only. The agent loop, prompts, scorer and step cap did not change.
   - The `steps == 0` rule is my reading of the owner's list. Errors before any model output are treated as infrastructure, because a model cannot produce a side error without output.
3. **No loop detection.** Not added. The loops are reported in the results document, and a detector is proposed for round 3.
4. **Sympy out.** Unchanged.
5. **Reference-access pattern.** Unchanged. The flags were checked and reported as false positives. The fix is for after the round.

## Tests

New tests in `tests/test_instruction_ir_swe.py` (11 items, all offline):

- `classify_exit`: 8 parametrized cases, one per exit class and error type.
- `test_a_model_error_is_a_run_outcome_and_the_round_continues`: a model error after output is recorded as `model_error` and the round continues.
- `test_an_error_before_any_model_output_stops_the_round`: an unreachable gateway before output stops the round.
- `test_two_timeouts_before_output_stop_the_round_and_a_timeout_after_output_does_not`: the timeout rule.

Checks, in the worktree with its own `.venv`:

```
.venv/bin/ruff check src tests
All checks passed!

.venv/bin/python -m pytest -q tests/test_instruction_ir*.py
361 passed, 3 skipped in 28.88s
```

Full suite, `.venv/bin/python -m pytest -q` (1,004.6 s):

```
2 failed, 9906 passed, 92 skipped, 17 warnings in 1004.60s (0:16:44)
```

The two failures are `tests/test_repo_shape.py::test_this_repository_check_ignores_a_new_head` and `test_this_repository_reference_is_stable_and_secret_free`. Both compare the committed `REPO_SHAPE.md` heading (`# ozagia`) with this checkout's directory name (`swe2`). They are not caused by this round. `REPO_SHAPE.md` was not regenerated, as instructed. Round 1 recorded a timing failure in `test_harness_opencode.py`, which passed in this run.

## Live calls

| item | used | cap |
|---|---|---|
| agent runs | 36 (7 before the stop, 29 in the resume) | 36 |
| compile calls | 21 (12 first pass, 9 repair) | 24 |
| model steps, all agent runs | 5,009 | none set |
| input / output tokens, agent runs | 198,502,820 / 882,880 | none set |
| agent wall time | 2.66 h | none set |

Calls were sequential. The key was read in process from the key file and never printed. The export has no copy of it. A search of the export for the key value found none.

## Decisions and deviations for the owner to review

- **Stop-rule change.** The owner's decision needed a change to the code, which the owner's "no harness changes" instruction did not anticipate. The change is limited to the stop logic and the exit classes. Please confirm the classes and the `steps == 0` reading.
- **Exit-reason labels.** The stored `exit_reason` for the seaborn `prose` run is `error`, not `model_error`. The owner's label is kept in `exit_class`, and the stored record was not edited.
- **Reference-access flags.** 3 runs flagged (`seaborn-3069` `prose`, `pytest-5840` `prose_requirements`, `sphinx-11510` `prose_requirements`). All are false positives from `swe_ir` matching the state directory name. Every flagged input matches only through the state path. The agents used only `scratch/` and `envs/` under that path.
- **Stop-rule effect.** No run in the round reached an infrastructure class, so the stop rule never fired after the change.

## Open questions for the owner

1. **Loop detector for round 3.** The loops consumed about a third of all model steps. A detector needs a repeat count and a response (a message, or a `loop` exit). Both change which runs count as resolved, so please choose them before round 3 starts.
2. **Reference pattern fix.** Match the dataset and gold files by their own names, not `swe_ir`. This changes the scorer, so please approve it for round 3.
3. **Model-side errors in the denominator.** The owner ruled that they count as not resolved. The results show that this changes one pair only.
4. **Sympy and bare test names.** Still out. Adding a bare-name mapping would change the scorer.
5. **Dataset licence.** Still unconfirmed. Issue text stays out of git.

## Files

- Results: `docs/results/2026-12-14_instruction_ir_swe_round2_qwen.md`
- Export (redacted): `docs/results/instruction_ir_swe_round2_qwen_2026-12-14/`, including `summary.json`, `compile/`, `controls.json`, `repair_prompt.txt`, `selection.json`, `tasks.json`, `runs/`.
- Code: `src/ozagia/eval/instruction_ir_swe.py` (`classify_exit`, `run_plan`, `summarise`).
- Tests: `tests/test_instruction_ir_swe.py`.
- Logs (outside the repository): `/tmp/ozagia_swe_ir_round2/resume.log`, `/tmp/ozagia_swe_ir_round2/full_suite.log`.

## Re-export

```bash
cd /applications/data/projects/ozmadev/ozagia/.worktrees/swe2
.venv/bin/python -m ozagia.eval.instruction_ir_swe export --state /home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs --out docs/results/instruction_ir_swe_round2_qwen_2026-12-14
```

The export was run after the round. The results document is written by hand from it.
