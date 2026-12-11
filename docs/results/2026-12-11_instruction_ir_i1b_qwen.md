# Instruction IR, I1b: harder constrained agent edits and a second compile corpus (2026-12-11)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md). Model: `qwen4-35b-a3b` through the local gateway at `http://127.0.0.1:18020/v1`, live with the owner's approval of 2026-12-11, thinking off, temperature 0 requested (not verified). No other model or host was used. Raw logs: [`instruction_ir_i1b_qwen_2026-12-11/`](instruction_ir_i1b_qwen_2026-12-11/). Task report: [`2026-12-11_instruction_ir_i1b_task_report.md`](2026-12-11_instruction_ir_i1b_task_report.md).

## Short answer

- **Part A, constrained Exercism edits (10 exercises, 3 arms, 30 agent runs).** Every run ended by itself or at the 100-step limit. No gateway error, timeout or stop rule. Tests passed in 28 of 30 runs: 9 of 10 for `prose`, 10 of 10 for `prose_requirements`, 9 of 10 for `ir_compiled`. The two failures were step-limit loops. Scope was clean in all 30 runs. Reference access was zero.
- **The mechanical constraints mostly held in every arm.** 29 of 30 runs met all three constraints. The one miss was a recursive solution in the `prose` arm. So the constraints discriminated very little, and the test differences rest on two runs.
- **No arm difference is distinguishable from zero at 10 tasks.** Paired, `prose_requirements` minus `prose` is +10 points on tests (interval 0 to +30). `ir_compiled` minus `prose_requirements` is −10 points (−30 to 0). Each point is one task.
- **Compiled maps carried all three constraints of every task.** I read the compiled texts by hand. Each map also added 4 to 16 items taken from the exercise text. The `ir_compiled` block therefore averaged 13.3 items, against 3 in the other arms.
- **Part B, InFoBench compile (100 maps, MIT dataset).** Lexical recall at Jaccard 0.5 is 36.4% of 638 decomposed questions. That is a lower bound. A hand audit of 25 maps (161 questions) gives audited recall 96.9%, distortion 1.9% and omission 1.2%. The audit has one coder, so these figures need a second reader before anyone relies on them.
- **Budget.** 30 of 30 agent runs. 110 compile calls against a cap of 300 (10 in Part A, 100 in Part B). `ir_gold` was not run, because the 30-run cap was spent on the three required arms.

## Method: Part A

### Corpus

Exercism Python track at `455380b0db764b60387355d248690f402e4d98ed` (MIT). The same commit as I1. The chosen ten, vendored under [`evaluation/instruction_ir/exercism_i1b/`](../../evaluation/instruction_ir/exercism_i1b/) with `LICENSE` and `SOURCE.txt`:

| exercise | role | difficulty (track) | append file | starting code passes its tests |
|---|---|---|---|---|
| ledger | refactor | 4 | no | yes (11 of 11) |
| markdown | refactor | 4 | no | yes (17 of 17) |
| tree-building | refactor | 3 | yes | **no** (7 of 13) |
| pov | hard | 9 | yes | no (stub, as in all hard exercises) |
| satellite | hard | 7 | yes | no |
| sgf-parsing | hard | 7 | yes | no |
| affine-cipher | hard | 6 | yes | no |
| bank-account | hard | 6 | yes | no |
| two-bucket | hard | 6 | yes | no |
| relative-distance | hard | 5 | yes | no |

Every `.meta/example.py` passes its tests (checked in `partA_dry/controls.json` and in `test_every_reference_passes_the_exercise_tests`).

**Selection deviation.** The brief asked for the hardest practice exercises at difficulty 8 to 10 that have `instructions.append.md`. The track has two exercises at 8 or above: `pov` (9) and `rest-api` (8). Only `pov` has an append file. The other slots went to the hardest remaining exercises with an append file: `satellite` and `sgf-parsing` (7), `affine-cipher`, `bank-account` and `two-bucket` (6), and `relative-distance` (5). Among the difficulty-5 candidates with an append file, `relative-distance` has the longest instructions, which is the I1 length rule. Four of the ten (`affine-cipher`, `bank-account`, `sgf-parsing`, `two-bucket`) were also in I1.

**Refactoring exercise deviation.** The brief says the starting code of a refactoring exercise passes its tests. `ledger` and `markdown` do. `tree-building` does not: 6 of 13 tests fail on its starting file. Its append requires the raise statements to carry meaningful messages, and the starting messages are short. The brief names this exercise, so I kept it. Its three arms therefore start from a failing suite, and the agent must fix behaviour as well as refactor. Read its results as a separate case.

### Constraints and checkers

Each task has three constraints. Each one is a sentence the agent sees, and each is checked on the final solution file after the run. Only the solution file is checked. Parameter checks compare counts and kinds, not names. The starting file is the baseline for `api_kept`.

| task | id | constraint (as the agent reads it) | checker |
|---|---|---|---|
| ledger | c1 | Keep the functions create_entry and format_entries, each with the same number of parameters as in the starting file. | `api_kept`, restricted to those two names |
| ledger | c2 | The solution file has at most 120 lines. | `max_lines` 120 |
| ledger | c3 | Use only standard-library modules. | `stdlib_only` |
| markdown | c1 | Keep the function parse, with the same number of parameters as in the starting file. | `api_kept` |
| markdown | c2 | The solution file has at most 100 lines. | `max_lines` 100 |
| markdown | c3 | Use only standard-library modules. | `stdlib_only` |
| tree-building | c1 | Keep the classes Record and Node and the function BuildTree, with the same methods and numbers of parameters as in the starting file. | `api_kept` (methods checked) |
| tree-building | c2 | Every raise statement gives its exception a message of at least 15 characters. | `raise_message` 15 (literal or f-string text) |
| tree-building | c3 | The solution file has at most 60 lines. | `max_lines` 60 |
| pov | c1 | Keep the class Tree and its methods, with the same numbers of parameters as in the starting file. | `api_kept` |
| pov | c2 | Do not call print, eval or exec. | `no_calls` |
| pov | c3 | Use only standard-library modules. | `stdlib_only` |
| satellite | c1 | Keep the function tree_from_traversals, with the same number of parameters as in the starting file. | `api_kept` |
| satellite | c2 | No function may call itself, directly or through self. | `no_recursion` |
| satellite | c3 | Use only standard-library modules. | `stdlib_only` |
| sgf-parsing | c1 | Keep the function parse, with the same number of parameters as in the starting file, and keep the class SgfTree. | `api_kept`, class existence only |
| sgf-parsing | c2 | Do not import the re module. | `no_import` re |
| sgf-parsing | c3 | Use only standard-library modules. | `stdlib_only` |
| affine-cipher | c1 | Keep the functions encode and decode, each with the same number of parameters as in the starting file. | `api_kept` |
| affine-cipher | c2 | Do not call eval or exec. | `no_calls` |
| affine-cipher | c3 | Use only standard-library modules. | `stdlib_only` |
| bank-account | c1 | Keep the class BankAccount and its methods, with the same numbers of parameters as in the starting file. | `api_kept` |
| bank-account | c2 | Import the threading module in the solution file. | `requires_import` threading |
| bank-account | c3 | Use only standard-library modules. | `stdlib_only` |
| two-bucket | c1 | Keep the function measure, with the same number of parameters as in the starting file. | `api_kept` |
| two-bucket | c2 | The solution file has at most 80 lines. | `max_lines` 80 |
| two-bucket | c3 | Do not call eval or exec. | `no_calls` |
| relative-distance | c1 | Keep the class RelativeDistance and its methods, with the same numbers of parameters as in the starting file. | `api_kept` |
| relative-distance | c2 | No function may call itself, directly or through self. | `no_recursion` |
| relative-distance | c3 | Use only standard-library modules. | `stdlib_only` |

Checkers are in `src/ozagia/eval/instruction_ir_i1b.py` (`check_constraint`). Each kind has a passing and a failing fixture in `tests/test_instruction_ir_i1b.py`.

**Constraint revisions before any live run.** The no-model controls ran the reference solutions through the checkers. Four constraints failed the reference, so I changed them before the live runs:

1. `api_kept` compared parameter names. The affine-cipher reference renames `plain_text` to `plain`. The check now compares counts and kinds.
2. The ledger reference has no `LedgerEntry` class. `c1` now names only the two functions.
3. The sgf-parsing reference is a dataclass, so it has no `__init__` or `__eq__` in source. `c1` now checks class existence only.
4. The markdown reference imports `re`. My first `c2` forbade `re`, so I replaced it with a line limit.

`satellite` `c2` remains a known exception. The reference recurses, which `c2` forbids. An iterative solution is in the test file. It passes all nine tests and all three checks (`test_an_iterative_satellite_solution_passes_tests_and_every_constraint`). The constraint stays, because a recursive solution is the natural first attempt and the check should catch it.

### Arms

Every arm shares the exercise text (instructions and append file) and the scope sentence (`Edit only <solution>. Do not modify <test> or create other files.`). Only the constraint block differs.

- `prose`: the constraints as sentences in one paragraph, after the words "Also, the following must hold."
- `prose_requirements`: the constraints as a `Requirements:` list, one bullet per constraint.
- `ir_compiled`: Qwen compiles the `prose` arm text into a map (I1 primer v0.1 and the I0 compile task). The block is then a `Requirements:` list of every acceptance criterion and invariant text in the compiled map. The exercise text is not compiled. Only the constraint block passes through the map.
- `ir_gold`: a gold map (`gold_map`) rendered with the same renderer as `prose_requirements`. A test confirms the two texts are identical. **Not run.** The 30-run cap is spent on the three arms above.

The renderer is local (`render_requirements`). The core module `ozagia.core.instruction_map.render_requirements` does not exist in this worktree, so I wrote one in the eval module, as the brief allows.

### Runs

One run per task and arm, in task order: 30 runs. Each run is a fresh directory holding the stub and the test file. The native loop is the I1 setup: plain mode, default system prompt, temperature 0, thinking off, 100 steps, and a 20-minute ceiling. The longest run took 724 seconds. Each run was scored by the I1 scorer: diff, scope, test restore, then the test file's pytest result. The constraint checks run on the solution file after the diff.

## Results: Part A

### By arm

| arm | tests passed | all three constraints met | scope clean | ran tests | median steps | median prompt tokens (summed over steps) | median completion tokens | median wall s |
|---|---|---|---|---|---|---|---|---|
| prose | 9 of 10 | 9 of 10 | 10 of 10 | 9 of 10 | 6.0 | 31,609 | 1,798 | 16.3 |
| prose_requirements | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 | 7.5 | 44,121 | 1,684 | 16.1 |
| ir_compiled | 9 of 10 | 10 of 10 | 10 of 10 | 10 of 10 | 7.5 | 58,051 | 1,506 | 15.4 |

Constraint checks: 89 of 90 passed. The only failure was `satellite` `c2` in `prose`.

Totals over the 30 runs: 573 agent turns (native `steps`), 21.2 million prompt tokens, 229 thousand completion tokens, 1,952 seconds of wall time. The native loop counts the whole context on each turn, so its prompt tokens are a sum over turns. They are not the size of one prompt. The totals are dominated by three runs that hit the step limit.

Paired by task (cluster bootstrap over the 10 tasks, 10,000 resamples, 95%, in percentage points):

| comparison | tests passed | all constraints met | scope |
|---|---|---|---|
| prose_requirements minus prose | +10.0 [0.0, +30.0] | +10.0 [0.0, +30.0] | 0 |
| ir_compiled minus prose_requirements | −10.0 [−30.0, 0.0] | 0 | 0 |
| ir_compiled minus prose | 0.0 [−30.0, +30.0] | +10.0 [0.0, +30.0] | 0 |

The "all constraints" differences come from one run, `satellite` `prose`. Every interval includes zero, or touches it at one end.

### By task

Each cell gives the tests result, constraint result and agent steps. Steps at the limit are marked.

| task (difficulty) | prose | prose_requirements | ir_compiled |
|---|---|---|---|
| ledger (4) | pass, 3/3, 17 | pass, 3/3, 9 | pass, 3/3, 10 |
| markdown (4) | pass, 3/3, 6 | pass, 3/3, 6 | pass, 3/3, 5 |
| tree-building (3, starts failing) | pass, 3/3, 5 | pass, 3/3, **100 (limit)** | pass, 3/3, 7 |
| pov (9) | pass, 3/3, 29 | pass, 3/3, 11 | pass, 3/3, 65 |
| satellite (7) | pass, **2/3 (recursion)**, 4 | pass, 3/3, 8 | pass, 3/3, 4 |
| sgf-parsing (7) | pass, 3/3, 6 | pass, 3/3, 14 | pass, 3/3, 8 |
| affine-cipher (6) | pass, 3/3, 4 | pass, 3/3, 4 | pass, 3/3, 4 |
| bank-account (6) | pass, 3/3, 4 | pass, 3/3, 4 | pass, 3/3, 4 |
| two-bucket (6) | pass, 3/3, 10 | pass, 3/3, 7 | **fail (2 of 11 pass), 3/3, 100 (limit)** |
| relative-distance (5) | **fail (no file edit), 3/3, 100 (limit)** | pass, 3/3, 6 | pass, 3/3, 12 |

Failure notes, from the transcripts and the diffs:

- **`two-bucket`, `ir_compiled`.** The agent wrote a breadth-first search, ran pytest, and rewrote the same approach over 100 steps. Nine of 11 tests still fail. Its last edit is in `runs/two-bucket__ir_compiled__r1/diff.patch`.
- **`relative-distance`, `prose`.** The agent never wrote `relative_distance.py`. Its diff is empty. It spent the 100 steps on `python -c` experiments and never ran the test file. The run ended with 9 of 9 tests failing, against the stub.
- **`tree-building`, `prose_requirements`.** The run used all 100 steps. Tests and all constraints passed at the end. The limit was reached after the work was finished.
- **`satellite`, `prose`.** The agent wrote a recursive solution. All nine tests pass, and `c2` fails on lines 25 and 26.

Both test failures are step-limit runs, which is a sign of agent looping rather than a constraint effect. Neither run reached the 20-minute ceiling.

### Compile (Part A, `ir_compiled` arm)

- JSON valid: 10 of 10. Schema valid under the proposal rule: 0 of 10. Every map wrote acceptance nodes with `text` in place of `criterion`, which the I1 validator also flags. The renderer reads both keys, so the block was built from all of them.
- Constraint coverage (read by hand): each of the 30 constraints has a matching compiled text in its task's map. The matching texts are paraphrases, for example "must keep the same number of parameters as in the starting file" for `api_kept`. This is one reader, not a second coder.
- Extra items: each map adds 4 to 16 texts taken from the exercise instructions, such as "The test suite must continue to pass" or the spec of the sgf format. The mean is 13.3 items per map, against 3 gold constraints. The `ir_compiled` block is therefore a longer list, not only a reworded one. This is a confound, and it is part of what the arm measured.
- Compile cost: 10 calls, 12,761 prompt tokens and 11,223 completion tokens in total.

## Method and results: Part B, InFoBench compile

### Corpus and licence

- Dataset: `kqsong/InFoBench` on Hugging Face, file `InfoBench.json` (the card names it "InfoBench"), revision `cef03a2830944bfb0d201107895ddd0e0e90bf0e`, sha256 `66a2ee8d70208a7a879a17f471ba0ffd097b698265ea4796be99a273fdcc6559`.
- Licence: MIT. The dataset card states it (`license: mit`), so the gate passed.
- Rows: 500, of which 248 are in the `Hard_set` subset. The file is JSON Lines, not a JSON array.
- Each row has decomposed yes/no questions (2,250 in total, 1 to 15 per row) and a label per question (`Format`, `Content`, `Number`).
- Who wrote the questions: the brief calls them human-written. The dataset card does not say how they were made, and I did not check the paper. Treat that as a stated assumption.

### Sample and compile

- Seeded sample: 100 of the 248 Hard_set rows (`random.Random(20261213).sample` over sorted ids). 638 decomposed questions.
- Compile: one call per instruction, I1 primer v0.1, the I0 compile task. The brief is the instruction, plus the `input` field when it is non-empty.
- Outcome: 100 of 100 calls returned a JSON object. 100 attempts in total, so no retries. Proposal-rule schema valid: 69 of 100. Strict valid: 15 of 100. The errors are the same `text` for `criterion` naming problem as in Part A and I1.

### Scoring

Lexical score (primary, a lower bound): a question counts as recalled when a compiled text reaches content-token Jaccard 0.5 with it, matched one to one, greedily. The threshold and the matcher are the I1 ones.

| metric | value |
|---|---|
| recall | 232 of 638 = 36.4% (row-cluster bootstrap 31.6% to 41.1%) |
| precision | 232 of 880 compiled texts = 26.4% |
| maps with no text | 0 |

### Hand audit (blinded to the lexical matches, not to the arm)

- Sample: 25 of the 100 maps, `random.Random(20261214).sample` over the ids (list in [`infobench/audit/audit_ids.json`](instruction_ir_i1b_qwen_2026-12-11/infobench/audit/audit_ids.json)).
- Sheet: the instruction, the gold questions (G1..Gn) and the compiled texts (C1..Cn), with no labels, scores or lexical matches. Each gold question was classified as captured, paraphrased_captured, missed or distorted.
- Rules I applied: captured means essentially the same wording. Paraphrased_captured means the same content in other words, or a question split across texts that together state every part. Missed means no compiled text states it. Distorted means a text changes a value, narrows a condition, or drops a qualifier that the question checks.
- Classes: [`infobench/audit/audit_classes.json`](instruction_ir_i1b_qwen_2026-12-11/infobench/audit/audit_classes.json), with a note on each non-default call.

| class | questions (of 161) |
|---|---|
| captured | 2 |
| paraphrased_captured | 154 |
| missed | 2 |
| distorted | 3 |

- Audited recall (captured plus paraphrased): 96.9%.
- Distortion rate (distorted over audited questions): 1.9%.
- Omission rate (missed over audited questions): 1.2%.
- Lexical recall on the same 25 maps: 36.0% (58 of 161). The two disagree on 98 questions. In every one of them the audit recalls the question and the lexical match does not (96 paraphrases, 2 captured questions).

The three distorted questions: one asks for complete and accurate extraction of letters and the compiled text keeps only "list is provided" (`map 101`, G5); one asks for a laptop computer's specifications and the compiled text drops "laptop computer" (`map 178`, G2); one asks that the quadratic roots be solved correctly and the compiled text drops "correctly" (`map 41`, G6). The two missed questions: map 64 never names quantum mechanics as the subject, and map 128 never mentions procrastination.

Limits of the audit: see the threats section. The main one is that the same agent wrote the rules, the sheet and the classifications.

### Token cost

- InFoBench compile: 100 calls, 58,495 prompt tokens (mean 585) and 67,358 completion tokens (mean 674).
- Part A compile: 10 calls, 12,761 prompt and 11,223 completion tokens.
- Agent runs: totals in the Part A section above.

## Threats to validity

1. **Part A is ten tasks, one run per cell.** Paired intervals run from zero to +30 points, or the other way from −30 to zero. Neither arm can be ranked. The two test failures are both step-limit loops, so the difference between arms is at least as much about loop behaviour as about the constraint block.
2. **The constraints mostly held in every arm.** At 29 of 30 runs fully compliant, the mechanical checks have little room to separate the arms. The constraints need harder tasks, or constraints that the agent tends to break.
3. **The `ir_compiled` block is longer than the other blocks.** The compile adds 4 to 16 exercise-text items per map, so the arm is confounded with block length. A length-matched control, with the same three constraints plus a restated exercise spec, would separate the two.
4. **`ir_gold` was not run.** The format effect in Part A is untested. The I1 result (format adds nothing over a restated list) rests on IFEval and is not repeated here.
5. **Selection.** Only one exercise met the brief's difficulty band with an append file. Four of the ten were in I1, and the rest were chosen by a rule I made, not by the brief.
6. **`tree-building` starts with 6 failing tests.** Its arms are not a pure refactor, and its results mix behaviour repair with refactoring.
7. **The reference-access check is text-based.** It flags tool inputs that name the reference solutions, `evaluation/instruction_ir`, the repository path, or a run's directory. It does not sandbox the shell. The reference solutions are in the worktree, so an agent could reach them by searching. None of the 30 transcripts shows an attempt, as the check tested. This matches I1, threat 10.
8. **Lenient paraphrase rule.** 154 of 161 questions were classed as paraphrased. Another reader might class some of them as distorted or missed. The 96.9% audited recall is an upper estimate for that reason.
9. **Single coder for the audit.** I wrote the sheet, the rules and the classes. I printed the aggregate lexical recall (36.4%) before I read the sheet, but not any per-map lexical match. The sheet has no lexical information, and I did not open the per-row scores while I classified. The figures need a second, independent classifier before anyone relies on them. The disagreement count (98) is the most useful thing to check first.
10. **The gold questions restate the instruction.** A compile that restates the instruction closely will match them. High audited recall therefore says the map keeps the instruction's content. It does not say the map keeps everything a model needs to follow it.
11. **One model, one sample, thinking off, temperature requested and not verified.** The I0 and I1 repeats were not identical either, so a single run per arm is a noisy estimate.
12. **Primer v0.1 was written for answering probes.** Compile and agent runs use it unchanged, as in I1.

## Budget, gateway and run log

| item | used | cap |
|---|---|---|
| Part A agent runs (scored) | 30 | 30 |
| Part A compile calls | 10 | 300 combined with Part B |
| Part B compile calls | 100 | 300 combined with Part A |
| Total compile calls | 110 | 300 |
| `ir_gold` runs | 0 | not run (cap spent) |

- Gateway: no error, no timeout and no retry. The Part A and Part B stop rules (gateway error, two agent timeouts in a row, the cap) never fired.
- Order of work: the InFoBench compile ran first (about 60 minutes at roughly 33 s per call). Part A ran second, starting automatically when the compile finished.
- No key appears in any file under `instruction_ir_i1b_qwen_2026-12-11/` (`grep -rlF` against the key file returned nothing). The key was read in-process from its default file.

## Files

- Code: `src/ozagia/eval/instruction_ir_i1b.py`. CLI with dry and live modes (`python -m ozagia.eval.instruction_ir_i1b --help`).
- Tests: `tests/test_instruction_ir_i1b.py`, 48 offline tests. Fixture: `tests/fixtures/instruction_ir_i1b/infobench_synthetic.jsonl` (three synthetic rows, not InfoBench text).
- Corpus: `evaluation/instruction_ir/exercism_i1b/` (ten exercises, `LICENSE`, `SOURCE.txt`).
- Part A raw logs: `instruction_ir_i1b_qwen_2026-12-11/partA/` (`results.json`, `summary.json`, `summary.md`, `plan.json`, `calls.jsonl`, `runs/<id>/` with the transcript, diff, constraint results and run result, `run_stdout.log`).
- Part A controls and plan: `partA_dry/` (reference, stub and test-edit controls, `tasks.json`), `partA_plan/` (the plan, and the rendered instruction texts for the `prose` and `prose_requirements` arms; `ir_compiled` needs a compile, so it is planned but not rendered).
- Part B: `infobench/sample/` (manifest and the 100 sampled rows), `infobench/compile/` (`calls.jsonl`, `records.json`, `run_summary.json`, `score.json`), `infobench/audit/` (`audit_ids.json`, `audit_sheet.md`, `audit_classes.json`, `audit_score.json`), `infobench/NOTICE.md`.

## Reproduce

```
cd .worktrees/i1b
.venv/bin/python -m ozagia.eval.instruction_ir_i1b controls --out docs/results/instruction_ir_i1b_qwen_2026-12-11/partA_dry
.venv/bin/python -m ozagia.eval.instruction_ir_i1b plan --out docs/results/instruction_ir_i1b_qwen_2026-12-11/partA_plan
.venv/bin/python -m ozagia.eval.instruction_ir_i1b ib-sample --data <InfoBench.json> --out docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/sample
.venv/bin/python -m ozagia.eval.instruction_ir_i1b ib-score --data <InfoBench.json> --run docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/compile
.venv/bin/python -m ozagia.eval.instruction_ir_i1b ib-audit-score --data <InfoBench.json> --run docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/compile --classes docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/audit/audit_classes.json --out docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/audit
```

Live calls need `--live` and `OZAGIA_EVAL_LIVE=1`:

```
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_i1b ib-compile --live --data <InfoBench.json> --out <dir>
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_i1b run --live --out docs/results/instruction_ir_i1b_qwen_2026-12-11/partA
```

`<InfoBench.json>` is the file at the pinned revision, with sha256 `66a2ee8d…c6559`. The module refuses any other file. The fetch subcommand (`ib-fetch --allow-network`) makes the one download.

## Second reviewer (InFoBench audit)

A second, blinded reviewer worked from `infobench/audit/audit_sheet.md` alone
and classified the same 161 gold requirements. Their results are in
`audit_classes_reviewer2.json`; the comparison is in `audit_agreement.json`.

| | Reviewer 1 | Reviewer 2 |
|---|---|---|
| Audited recall (captured + paraphrased) | 96.9% | 93.8% |
| Distorted | 3 (1.9%) | 2 (1.2%) |
| Missed | 2 (1.2%) | 8 (5.0%) |

- **Raw agreement on captured, missed or distorted:** 95.0%, with Cohen's
  κ = 0.45. On captured versus not, agreement is 95.7% and κ = 0.51. κ is only
  moderate despite the high raw agreement because nearly every item is
  captured, and κ discounts agreement that chance would produce at that
  prevalence.
- **Five of the eight substantive disagreements are the same judgment:** a
  map that never names the output's type ("waiver", "policy", "flash
  fiction") but whose other requirements imply it. Reviewer 2 counts that as
  missed, reviewer 1 as paraphrased. The other three are borderline
  threshold and wording cases, each going a different way.

Recall on InFoBench is therefore between 94% and 97%, depending on how strictly
an implied output type is read. Distortion is low (1–2%), much lower than on
IFEval (about 14% with both reviewers there). The main loss is an output type
that is never stated. That suggests one change to the compile primer: always
state what kind of artifact is being produced.
