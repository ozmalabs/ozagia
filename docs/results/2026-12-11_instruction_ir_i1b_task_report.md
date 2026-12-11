# Instruction IR, I1b: task report (2026-12-11)

Branch `instruction-ir-i1b`, worktree `.worktrees/i1b`, base `29754e1`. Nothing is committed, pushed or staged. The canonical checkout was not touched. Measurement: [`2026-12-11_instruction_ir_i1b_qwen.md`](2026-12-11_instruction_ir_i1b_qwen.md). Raw logs: [`instruction_ir_i1b_qwen_2026-12-11/`](instruction_ir_i1b_qwen_2026-12-11/).

**Status: both parts ran live and are scored.** Part A: 30 of 30 agent runs, one per task and arm, with no stop rule and no gateway error. Part B: 100 of 100 InFoBench compile calls, a lexical score, and a hand audit of 25 maps. `ir_gold` was not run, because the 30-run cap was spent on the three required arms.

## Files

| file | status | purpose |
|---|---|---|
| `src/ozagia/eval/instruction_ir_i1b.py` | new | constraint checkers, arms, Part A runner, InFoBench fetch/sample/compile/score/audit, CLI with dry and live modes |
| `tests/test_instruction_ir_i1b.py` | new | 48 offline tests: each checker with pass and fail fixtures, reference and satellite checks, arms, end-to-end Part A with a fake runner and fake compile, InFoBench mapping, scoring, audit, dry mode and the live gates |
| `tests/fixtures/instruction_ir_i1b/infobench_synthetic.jsonl` | new | three synthetic rows (not InfoBench text) for the mapping and scoring tests |
| `evaluation/instruction_ir/exercism_i1b/` | vendored | ten Exercism exercises at `455380b0`, with `LICENSE` and `SOURCE.txt` |
| `docs/results/2026-12-11_instruction_ir_i1b_qwen.md` | new | measurement report, with threats to validity |
| `docs/results/instruction_ir_i1b_qwen_2026-12-11/` | new | raw logs, controls, plans, runs, InFoBench sample, compile records, audit sheet, classes and scores; `NOTICE.md` for the InFoBench sample |
| `docs/results/2026-12-11_instruction_ir_i1b_task_report.md` | new | this report |

`REPO_SHAPE.md` was not regenerated. No existing file was modified.

## Gate evidence

**Licence (InFoBench).** The dataset card and the tags give `license: mit`. The gate passed. The dataset name is `InfoBench` in the repository, and the brief's `InFoBench` is the paper's name. The file is `InfoBench.json`, pinned at revision `cef03a28…`, with sha256 `66a2ee8d…c6559`. The module refuses any other file.

**Corpus (Exercism).** Fetched once by a sparse, blobless git checkout at `455380b0`, plus one raw download of the track `config.json` for difficulty ratings. The clone was deleted after vendoring. Each chosen exercise's `.meta/example.py` passes its tests (`partA_dry/controls.json`, and the test `test_every_reference_passes_the_exercise_tests`). The starting file of `ledger` and `markdown` passes its tests. The starting file of `tree-building` does not (see deviations).

**Constraints.** Each task has three constraints, each checked mechanically on the final solution file. Thirty constraints in total, listed with their checkers in the measurement report. Before any live run, the no-model controls showed four constraints that the reference solutions failed. Three were corrected (`api_kept` now compares parameter counts, not names; the ledger check names two functions; the sgf check requires only the class). One was replaced (markdown: the reference imports `re`). The satellite `no_recursion` constraint stays, because the reference recurses. An iterative solution is tested to pass all tests and all constraints.

**Live gates.** `--live` and `OZAGIA_EVAL_LIVE=1` were required for every live call. A test checks the refusal. The key was read in-process from its default file. `grep -rlF -f` against the key file over the results folder returned nothing.

**Dry mode.** The `controls`, `plan`, `ib-sample`, `ib-score`, `ib-audit-sheet` and `ib-audit-score` commands make no model call. `run` and `ib-compile` without `--live` write a plan or a refusal and make no call. Tests enforce this by making the live model raise when called.

## Calls and budget

| item | used | cap |
|---|---|---|
| Part A agent runs (scored) | 30 | 30 |
| Part A compile calls | 10 | 300 combined |
| Part B compile calls | 100 | 300 combined |
| total compile calls | 110 | 300 |
| `ir_gold` runs | 0 | not run |

- Agent runs: each ended in under 13 minutes (the longest was 724 s). The ceiling is the I1 `AGENT_TIMEOUT_S` of 1,200 s, which is inside the brief's 25 minutes.
- Agent turns (native `steps`): 573 in total. Prompt tokens summed over turns: 21.2 million. Completion tokens: 229 thousand. Wall time: 1,952 s.
- Compile token cost: InFoBench 58,495 prompt and 67,358 completion tokens over 100 calls. Part A compile: 12,761 prompt and 11,223 completion over 10 calls.
- Gateway: no error, no timeout, no retry in Part A and no retry in Part B (attempts equal records in both). The stop rules did not fire.

## Checks

```
cd .worktrees/i1b && .venv/bin/ruff check src tests
All checks passed!

cd .worktrees/i1b && .venv/bin/python -m pytest -q tests/test_instruction_ir*.py
214 passed in 8.75s        (80 I0 + 67 I1 + 15 I1 control + 48 I1b; run after the last code change)
```

The full suite (`pytest -q` over the whole repository) was not run. I1 found that it does not finish within 15 minutes, and the brief names only the instruction tests.

## Deviations and decisions to review

1. **Difficulty band.** The brief asked for hard practice exercises at difficulty 8 to 10 that have an append file. Only `pov` (9) meets both. `rest-api` (8) has no append file. The other hard slots went to the hardest remaining exercises with an append file: `satellite` and `sgf-parsing` (7), `affine-cipher`, `bank-account` and `two-bucket` (6), and `relative-distance` (5, the longest instructions in that band). Four of the ten were in I1. The owner should decide whether this band is the right one.
2. **`tree-building` starts with 6 failing tests** (7 of 13 pass). The brief says the starting code of a refactor passes its tests. This one does not, because its append asks for meaningful exception messages and the starting file's messages are short. I kept the exercise, since the brief names it. The tree-building results measure behaviour repair as well as refactoring.
3. **`ir_gold` was not run.** The brief said to run it only if budget remained, and it did not. The gold map and its renderer are built and tested. A test confirms the `ir_gold` text is identical to the `prose_requirements` text.
4. **Renderer.** `ozagia.core.instruction_map.render_requirements` does not exist in this worktree (no `instruction_map` module under `src/ozagia/core/`). I wrote a local `render_requirements` in the eval module, as the brief allows.
5. **Compile scope.** The brief says Qwen compiles "the prose" into a map. I compiled the `prose` arm text, which is the exercise text and the constraints as sentences. The constraint block of `ir_compiled` is the list of texts the compiled map states. The exercise text is not compiled and is sent as written in every arm. Compiling the task text as well would test goal loss, which is a separate question.
6. **Compiled blocks are longer than gold.** Each compiled map carries 4 to 16 extra texts from the exercise (13.3 on average). The `ir_compiled` arm is therefore confounded with block length. The measurement report states this as threat 3.
7. **Audit blinding.** I printed the aggregate lexical recall (36.4%) before I read the audit sheet. I did not open any per-map lexical result before classifying, and the sheet itself contains no lexical information. The classes were written by hand by the same agent that wrote the sheet and the rules. This is one coder.
8. **Schema validity.** InFoBench maps are 100 of 100 JSON-valid, 69 of 100 proposal-valid, and 15 of 100 strict-valid. Part A maps are 10 of 10 JSON-valid and 0 of 10 proposal-valid. The compiler writes `text` in place of `criterion`, as in I1. Both renderers read either key, so the compiled texts are complete. The schema finding stands for I2 and is not fixed here.
9. **Constants.** New module constants: `EXERCISM_COMMIT`, `MAX_RUNS` (30, from the brief), `TOTAL_COMPILE_CAP` (300, from the brief), `PROSE_LEAD` ("Also, the following must hold."), `REQUIREMENTS_HEADING`, and the InFoBench pins and seeds (`IB_SAMPLE_SEED` 20261213, `IB_AUDIT_SEED` 20261214, `IB_SAMPLE_SIZE` 100, `IB_AUDIT_SIZE` 25 from the brief, `IB_MAX_BYTES` 5 MB, `IB_FETCH_TIMEOUT_S` 120 s). The compile call timeout is the I0 default of 300 s. The agent timeout (1,200 s) and the test timeout are reused from I1. Per-task constraint values (such as 120 lines) are task specifications, not tuning values.
10. **Reference-access check.** Text-based, as in I1. It names `evaluation/instruction_ir`, `exercism_i1b`, `exercism-python`, `ozagia_i1b`, `ozagia_ir1_` and the repository path. None of the 30 transcripts matched. The check is not a sandbox, and the reference files are in the worktree.
11. **Two agent runs hit the step limit with failing tests, and one more hit the limit with passing tests.** These are recorded as they ended. No run was repeated, and none was dropped.

## Known gaps and open questions

- **Which difficulty band is the right one for hard exercises?** Only one exercise in 8 to 10 has an append file. The owner should say whether to keep the band, or accept 7 as the floor.
- **Can the constraints discriminate at all?** 29 of 30 runs met every constraint. The mechanical checks need harder or more error-prone constraints before a format effect can show up.
- **Second coder for the audit.** The 36.4% lexical and 96.9% audited figures need an independent classifier. Start with the 98 disagreements.
- **Schema.** The `text`/`criterion` mismatch is the main reason compiled maps fail the strict schema. Should I2 accept it, or should the compile step be told to use the schema key? This is the same question I1 raised.
- **Length-matched control.** A control that gives the constraints plus a restated exercise spec, at the same length as `ir_compiled`, would separate block length from compile fidelity.
- **Repeats.** One run per cell is too few for a 10-point effect. The next step needs repeats, or a larger task set, and the budget for that is the owner's decision.
