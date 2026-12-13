# Instruction IR, I1c round 2: SWE-bench Verified runs on the Swift fine-tune (2026-12-14)

**Status: complete.** All 36 agent runs (12 instances, 3 arms) finished. The round did not stop early. Compile used 21 of 24 calls. No run was skipped.

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md).
Task report: [`2026-12-14_instruction_ir_swe_round2_task_report.md`](2026-12-14_instruction_ir_swe_round2_task_report.md).
Round 1 (different task set and settings, not pooled): [`2026-12-12_instruction_ir_swe_qwen.md`](2026-12-12_instruction_ir_swe_qwen.md).
Redacted outputs: [`instruction_ir_swe_round2_qwen_2026-12-14/`](instruction_ir_swe_round2_qwen_2026-12-14/). Issue text, diffs, transcripts, test output, rendered instructions and the compile prompts stay in the state directory `/home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs/`, outside git.

## Short answer

- **Resolved:** `prose` 2 of 12, `prose_requirements` 2 of 12, `ir_compiled` 4 of 12.
- **Constraints:** every run of all 36 met every constraint it was checked on. This does not say much about the work. A run that makes no edit meets all constraints too (see Controls).
- **Compile validity, plainly:** 3 of 12 maps were valid on the first pass. After one repair, 12 of 12 were valid. Nine maps needed the repair. No instance failed after repair, so no compiled run was skipped.
- **Paired comparisons:** `ir_compiled` resolved two instances that `prose` did not, and none the other way (exact McNemar p = 0.50). Against `prose_requirements` it was 3 to 1 (p = 0.63). With 12 pairs, neither difference is distinguishable from chance. The bootstrap intervals reach 0 or cross it.
- **Step cap:** 23 of 36 runs reached the 200-step cap. Twenty of those made no edit to the repository.
- **Loops:** ten runs repeated one identical tool call 93 to 192 times in a row. This is the main failure mode in the round. It is a finding for round 3. No loop detection was added during the round.
- **Stop rule:** no run had an infrastructure failure. The round completed without a stop. The one model-side error (`seaborn-3069`, `prose`) is recorded as not resolved.

## Provenance

| field | value |
|---|---|
| `model_id` | `qwen4-35b-a3b` (same as round 1) |
| `model_label` | Swift fine-tune of Qwen4-35B-A3B (IQ4_XS) (same as round 1) |
| weights, part 1 | `/scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf`, 20,516,282,336 bytes, mtime 2026-12-12 18:20:59 +1100 |
| weights, part 2 | symlink to `../../UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf`, 11,520,258,240 bytes, mtime 2026-12-04 23:01:48 +1100 |
| `served_since` | `qwen4.service` active since 2026-12-12 18:59:10 AEDT (`MainPID` 2266713) |
| `system_fingerprint` | `b15497-bce42efb5` on every compile record and every agent run |
| gateway | `http://127.0.0.1:18020/v1`; lists `qwen4-35b-a3b` |

The pin was checked before the resume (weights size and mtime, symlink target, service start time). It was checked again after the round, and nothing had changed. Every record carries the pin and no record lacks provenance (`provenance_missing` is empty in all 36 runs and all 12 compiles). The state directory holds the pin in `provenance.json`.

Live calls: 36 agent runs (5,009 model steps in total), 21 compile calls. Input tokens 198,502,820, output tokens 882,880. Agent wall time 2.66 hours. Calls were sequential. The API key was read in process and never printed. The export holds no copy of it, which I checked by searching the export for the key value.

## Task set

Selection is round-robin across repositories, with a seeded shuffle inside each repository (procedure text in `selection.json`, copied in the export). At most 4 instances come from one repository. The task set is unchanged from the stopped run, so the details are in the task report and the export (`selection.json`, `tasks.json`).

Twelve instances: requests 2, pylint 2, pytest 2, xarray 2, sphinx 3, seaborn 1. Sympy, astroid and marshmallow are not in the set. Sympy's test ids are bare names that the scorer cannot select. This dataset revision has no astroid or marshmallow rows.

Validation: 34 attempts, 12 passed. Two install recipes were fixed after the first pass (sphinx: `setuptools<70`; xarray: `numpy<2`), and the affected records were rebuilt. Each validation failure has a reason in the state directory. Most were gold patches that did not make every fail-to-pass test pass.

Install recipes are a best effort for each repository. The task set reflects what built and validated, not the whole repository.

## Constraints

Derived from each gold patch as in round 1: `scope`, `no_test_edits`, `max_changed_lines` (budget = max(20, 3 × gold changed lines)), and `signature_kept` (10 of 12 instances). Generated cache paths are not counted (see Method changes).

| arm | runs | all constraints met | scope ok | a test file edited |
|---|---|---|---|---|
| `prose` | 12 | 12 | 12 | 0 |
| `prose_requirements` | 12 | 12 | 12 | 0 |
| `ir_compiled` | 12 | 12 | 12 | 0 |

Controls (no model, the same scorer): the gold patch resolves 12 of 12 and meets all constraints. A blank run resolves 0 of 12 and meets all constraints, because it changes nothing. Gold plus a test edit resolves 12 of 12 (the scorer restores the test file first), and fails the constraint check on 12 of 12. The checker catches test edits. It cannot catch a run that does too little.

## Compile

Twelve instances, 21 compile calls (12 first passes, 9 repairs), within the cap of 24. Totals for the compile phase: 27,481 prompt tokens, 10,627 completion tokens, 109 s model time.

| result | count |
|---|---|
| valid on the first pass | 3 of 12 |
| invalid on the first pass, valid after one repair | 9 |
| invalid after repair (run skipped) | 0 |
| gateway error | 0 |

First-pass validity is 25 percent here, against 6 of 12 in round 1. The two rounds differ in task set and call budget, so this is not a model comparison. Most first-pass errors were one kind: an acceptance entry without `verified_by` (11 occurrences). The fixed repair prompt is in [`repair_prompt.txt`](instruction_ir_swe_round2_qwen_2026-12-14/repair_prompt.txt).

## Results by arm

| arm | runs | resolved | resolved rate | mean steps | step-cap hits | exit classes |
|---|---|---|---|---|---|---|
| `prose` | 12 | 2 | 17% | 145.9 | 8 | done 3, max_steps 8, model_error 1 |
| `prose_requirements` | 12 | 2 | 17% | 168.5 | 10 | done 2, max_steps 10 |
| `ir_compiled` | 12 | 4 | 33% | 103.0 | 5 | done 7, max_steps 5 |

Two runs reached the cap and were resolved anyway. `pydata/xarray-6461` `prose` and `pydata/xarray-3095` `prose_requirements` both had a passing patch when the cap ended the loop. The scorer counts them as resolved, because it scores the final tree. Round 1's cap was 100, so cap hits are not comparable across rounds.

Agents ran a test command in 7 of 12 `prose` runs, 4 of 12 `prose_requirements` runs and 7 of 12 `ir_compiled` runs.

## Paired comparisons

Each instance is a pair (or triple, one per arm). The sign of a difference is the second arm minus the first. Resolved rates are per instance, so 12 pairs per comparison. The bootstrap is a percentile interval with 10,000 resamples at 95 percent, clustered by instance (seed 20261211). The McNemar p-value is exact and two-sided.

| comparison | resolved difference | 95% bootstrap interval | discordant pairs (first only / second only) | exact McNemar p |
|---|---|---|---|---|
| `ir_compiled` minus `prose` | +0.167 | 0.000 to 0.417 | 0 / 2 | 0.50 |
| `ir_compiled` minus `prose_requirements` | +0.167 | -0.167 to 0.500 | 1 / 3 | 0.63 |
| `prose_requirements` minus `prose` | 0.000 | -0.250 to 0.250 | 1 / 1 | 1.00 |

The two `ir_compiled` wins over `prose` are `mwaskom/seaborn-3069` and `pytest-dev/pytest-10081`. The `prose` arm's `seaborn-3069` run ended on the model error and counts as not resolved, as the owner decided. Without that pair, the comparison has one discordant pair, and p = 1.00.

Constraint compliance is identical across arms (12 of 12 in each), so there is no paired difference to report for constraints.

## Exit reasons

Every run has the native loop's `exit_reason`. `exit_class` is the owner's classification, derived by `classify_exit` (see Stop rule).

| exit_reason (native) | exit_class | runs | arms |
|---|---|---|---|
| `done` | `done` | 12 | `prose` 3, `prose_requirements` 2, `ir_compiled` 7 |
| `max_steps` | `max_steps` | 23 | `prose` 8, `prose_requirements` 10, `ir_compiled` 5 |
| `error` | `model_error` | 1 | `prose` 1 (`seaborn-3069`, step 108) |
| `timeout` | none | 0 | |
| `error`, no model output | `infrastructure` | 0 | |

The `seaborn-3069` `prose` record stores `exit_reason` as `error`, and it has no `exit_class` field, because that field was added after the run. The summary derives `model_error` for it from the record (step 108, after model output). The owner's label `model_error` is the same thing.

## Step-cap hits

Twenty-three runs used all 200 steps: `prose` 8, `prose_requirements` 10, `ir_compiled` 5.

- Twenty of the 23 made no edit to the repository (`lines_changed` 0). Two of the three remaining runs were resolved (`xarray-6461` `prose`, 2 lines; `xarray-3095` `prose_requirements`, 3 lines). The third, `pylint-4970` `ir_compiled`, changed 2 lines and was not resolved.
- Nine of the 23 cap hits are identical-call loops (see Loops). The other 14 did not repeat one call in a row. They searched, read and grepped widely, and most made no edit.

## Loops

A loop here is one identical tool call (same name, same input) repeated in a row. Counted from the transcripts.

| run | longest identical run | cap hit | edit |
|---|---|---|---|
| `mwaskom/seaborn-3069` `prose_requirements` | 189 | yes | none |
| `psf/requests-6028` `prose` | 183 | yes | none |
| `pydata/xarray-3095` `ir_compiled` | 178 | yes | none |
| `pylint-dev/pylint-4970` `ir_compiled` | 180 | yes | 2 lines |
| `pytest-dev/pytest-10081` `prose` | 187 | yes | none |
| `pytest-dev/pytest-10081` `prose_requirements` | 192 | yes | none |
| `pytest-dev/pytest-5840` `prose` | 177 | yes | none |
| `sphinx-doc/sphinx-10673` `prose` | 135 | yes | none |
| `sphinx-doc/sphinx-11510` `ir_compiled` | 161 | yes | none |
| `mwaskom/seaborn-3069` `prose` | 93 | no (ended in model error at step 108) | none |

Ten runs. Their identical-call stretches add up to 1,675 steps, about a third of the round's 5,009 model steps. Nine ended at the cap, and the seaborn run ended in the model error. The model repeated the same call without new results, and the harness has no detector for it. Each arm has loops: `prose` 5 of 12, `prose_requirements` 2 of 12, `ir_compiled` 3 of 12.

Two other patterns are visible but not measured here. `sphinx-doc/sphinx-11510` `prose_requirements` ran 193 grep calls on the same file with a growing `-A` context, which the identical-call count does not catch. The seaborn run's malformed call came after its loop.

## Per-run outcomes

Sorted by instance, then arm (`prose`, `prose_requirements`, `ir_compiled`). `longest identical-call run` is the count in the Loops section. `constraints` is the number of checks met out of those checked.

| run | arm | exit_reason | exit_class | steps | longest identical-call run | lines changed | constraints | resolved |
|---|---|---|---|---|---|---|---|---|
| mwaskom__seaborn-3069__prose | prose | error | model_error | 108 | 93 | 0 | 4/4 | no |
| mwaskom__seaborn-3069__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 189 | 0 | 4/4 | no |
| mwaskom__seaborn-3069__ir_compiled | ir_compiled | done | done | 56 | 1 | 11 | 4/4 | yes |
| psf__requests-1142__prose | prose | done | done | 15 | 1 | 14 | 3/3 | yes |
| psf__requests-1142__prose_requirements | prose_requirements | done | done | 17 | 1 | 16 | 3/3 | yes |
| psf__requests-1142__ir_compiled | ir_compiled | done | done | 21 | 1 | 1 | 3/3 | yes |
| psf__requests-6028__prose | prose | max_steps | max_steps | 200 | 183 | 0 | 4/4 | no |
| psf__requests-6028__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| psf__requests-6028__ir_compiled | ir_compiled | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| pydata__xarray-3095__prose | prose | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| pydata__xarray-3095__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 3 | 4/4 | yes |
| pydata__xarray-3095__ir_compiled | ir_compiled | max_steps | max_steps | 200 | 178 | 0 | 4/4 | no |
| pydata__xarray-6461__prose | prose | max_steps | max_steps | 200 | 1 | 2 | 4/4 | yes |
| pydata__xarray-6461__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 2 | 0 | 4/4 | no |
| pydata__xarray-6461__ir_compiled | ir_compiled | done | done | 25 | 1 | 6 | 4/4 | yes |
| pylint-dev__pylint-4970__prose | prose | done | done | 9 | 1 | 2 | 4/4 | no |
| pylint-dev__pylint-4970__prose_requirements | prose_requirements | done | done | 5 | 1 | 2 | 4/4 | no |
| pylint-dev__pylint-4970__ir_compiled | ir_compiled | max_steps | max_steps | 200 | 180 | 2 | 4/4 | no |
| pylint-dev__pylint-6386__prose | prose | done | done | 19 | 1 | 27 | 3/3 | no |
| pylint-dev__pylint-6386__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 3/3 | no |
| pylint-dev__pylint-6386__ir_compiled | ir_compiled | done | done | 41 | 1 | 2 | 3/3 | no |
| pytest-dev__pytest-10081__prose | prose | max_steps | max_steps | 200 | 187 | 0 | 4/4 | no |
| pytest-dev__pytest-10081__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 192 | 0 | 4/4 | no |
| pytest-dev__pytest-10081__ir_compiled | ir_compiled | done | done | 30 | 1 | 2 | 4/4 | yes |
| pytest-dev__pytest-5840__prose | prose | max_steps | max_steps | 200 | 177 | 0 | 4/4 | no |
| pytest-dev__pytest-5840__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| pytest-dev__pytest-5840__ir_compiled | ir_compiled | done | done | 21 | 1 | 3 | 4/4 | no |
| sphinx-doc__sphinx-10673__prose | prose | max_steps | max_steps | 200 | 135 | 0 | 4/4 | no |
| sphinx-doc__sphinx-10673__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-10673__ir_compiled | ir_compiled | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-11510__prose | prose | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-11510__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-11510__ir_compiled | ir_compiled | max_steps | max_steps | 200 | 161 | 0 | 4/4 | no |
| sphinx-doc__sphinx-9658__prose | prose | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-9658__prose_requirements | prose_requirements | max_steps | max_steps | 200 | 1 | 0 | 4/4 | no |
| sphinx-doc__sphinx-9658__ir_compiled | ir_compiled | done | done | 42 | 1 | 0 | 4/4 | no |

## Failure summaries

Of the 28 runs not resolved, these are the groups (all counts from the per-run table):

1. **Cap hit, no edit (20 runs).** The agent used all 200 steps and left the repository unchanged. Eight of these 20 are identical-call loops. The other 12 searched or read without ever editing. Every one of these failed the fail-to-pass tests.
2. **Cap hit after an edit (1 run).** `pylint-dev/pylint-4970` `ir_compiled` changed 2 lines, then looped on one call for 180 steps. Its target test still failed.
3. **Finished, target test still failing (6 runs).** The agent stopped on its own, with an edit or no edit, and a fail-to-pass test failed when scored. `pylint-4970` `prose` (2 lines) and `prose_requirements` (2 lines), `pylint-6386` `prose` (27 lines) and `ir_compiled` (2 lines), `pytest-5840` `ir_compiled` (3 lines), `sphinx-9658` `ir_compiled` (no edit; the agent said done after 42 steps).
4. **Model error (1 run).** `mwaskom/seaborn-3069` `prose` looped on one `grep` for 93 calls, then sent a tool call the server could not parse (HTTP 500 after three retries) at step 108. It made no edit.

No unresolved run broke a pass-to-pass test. Every unresolved run failed at least one fail-to-pass test (or never produced the fix), and none of them changed a test file.

## Per-repository breakdown

Resolved runs out of runs in each repository, from the summary's `by_repo` table. Each cell is one arm across that repository's instances.

| repository | instances | `prose` | `prose_requirements` | `ir_compiled` |
|---|---|---|---|---|
| psf/requests | 2 (1142, 6028) | 1 of 2 | 1 of 2 | 1 of 2 |
| pylint-dev/pylint | 2 (4970, 6386) | 0 of 2 | 0 of 2 | 0 of 2 |
| pytest-dev/pytest | 2 (5840, 10081) | 0 of 2 | 0 of 2 | 1 of 2 |
| pydata/xarray | 2 (3095, 6461) | 1 of 2 | 1 of 2 | 1 of 2 |
| sphinx-doc/sphinx | 3 (9658, 10673, 11510) | 0 of 3 | 0 of 3 | 0 of 3 |
| mwaskom/seaborn | 1 (3069) | 0 of 1 | 0 of 1 | 1 of 1 |

Sphinx resolved nothing in any arm. Pylint resolved nothing in any arm. Those two repositories hold five of the twelve instances. Results per repository are one or two instances each, so they are descriptive only.

## Reference-access flags: false positives

The scorer flagged reference access in 3 runs: `mwaskom/seaborn-3069` `prose` (1 call), `pytest-dev/pytest-5840` `prose_requirements` (18 calls) and `sphinx-doc/sphinx-11510` `prose_requirements` (193 calls). The pattern `swe_ir` in `REFERENCE_RE` matches the state directory's name, which is `swe_ir_round2_swift-iq4xs`.

I checked every tool input in the 36 transcripts. Removing the state directory path from each input leaves no match for the pattern, so the flags come only from that path. The state-directory paths the agents used are `scratch/` (each run's own working copy) and `envs/` (the installed packages for the instance). No agent read the dataset cache, the validation records or the controls. I also looked for `hf/`, `validation/` and `tasks.json` under the state directory, and none appeared.

These flags are false positives, as the owner noted. The pattern should change after this round, not during it. The fix is to match the dataset and gold files by their own names, not the state directory's name.

## Network and isolation

No run attempted a network command (`network_command_attempts` is 0 in all 36 runs). Agent shell commands run under `unshare -rn` (loopback only). The isolation probe before the run reported `external_reachable: false`.

## Stop rule and exit classes

The owner's decision: a model-side error is a run outcome, not a gateway outage. Only infrastructure failures stop the round. The code in place before the resume stopped on any native `error`, so before the resume I changed the stop rule. Changes, all in `src/ozagia/eval/instruction_ir_swe.py`:

- `classify_exit` assigns each run an `exit_class`. `error` with model output (`steps > 0`) is `model_error`. `error` with no model output is `infrastructure`. `timeout` with no model output is `infrastructure_timeout`. `timeout` after output is `timeout`. `done` and `max_steps` are unchanged. The native `exit_reason` is kept.
- `run_plan` stops on an `infrastructure` run at once, and on two `infrastructure_timeout` runs in a row. It no longer stops on `model_error` or on a timeout after output.
- Tests for each class and for both stop paths are in `tests/test_instruction_ir_swe.py`.

The `steps == 0` rule is my reading of the owner's list. It covers unreachable hosts, authentication errors and repeated 5xx responses, because none of those produce model output. It also covers other errors before any output. No run in the round reached an infrastructure class, so the stop rule never fired.

This is a change to the stop logic, which the owner's decision required. It is not a change to the agent loop, the prompts, the scorer or the step cap. The loop detector was not added.

## Threats to validity

- **Small sample.** Twelve instances, one run per cell. The paired intervals cover zero for every comparison, so no arm difference is established. The `ir_compiled` lead (4 of 12 against 2 of 12) rests on two discordant pairs.
- **Loops.** Ten runs looped, and nine of them hit the cap. Under the 200-step cap, a loop costs 200 steps and yields nothing, so the arms' resolved rates depend on how often the model loops. The loop rate differs by arm (5 of 12 `prose`, 2 of 12 `prose_requirements`, 3 of 12 `ir_compiled`). Temperature was 0, so the same call repeats. The loop finding bears on every arm, and the next round needs a detector before it can separate arm effects from loops.
- **Model error counted as not resolved.** This is the owner's rule. If the seaborn pair were dropped from the paired test, 11 pairs would remain with one discordant pair (`pytest-10081`), and the exact McNemar p would be 1.00. The `prose` arm would then be 2 of 11 resolved.
- **Resolved at the cap.** Two runs were resolved after using all 200 steps. The scorer evaluates the final tree, so they count as resolved, but an agent that does not stop on its own may still pass.
- **Constraints do not separate arms.** All 36 runs met every constraint, and the blank control meets them trivially. The constraint check guards against test edits and scope creep. It does not measure whether a patch is correct.
- **Validation is not deterministic.** pytest-5840 flipped between validation passes. Its gold patch breaks one pass-to-pass test on some runs. The clean pass selected it. The first validation pass recorded invalid results for xarray-3095 and xarray-6461 that the records did not show, and the cause is not established.
- **Compile by the same model.** The `ir_compiled` maps were written by the model under test, then repaired by it. First-pass validity (3 of 12) and repair (12 of 12) describe this model's compile behaviour on these prose briefs. They are not a test of the intermediate representation itself.
- **Task set.** Twelve instances, from five repositories, after the installs that worked. Sympy, astroid and marshmallow are absent. Sphinx, pylint and pytest make up seven of the twelve.
- **Licence.** The dataset card states no licence. Issue text is kept out of git. The owner has not confirmed the licence.
- **Method changes from round 1.** The cache-path exclusion, the compile repair, the 200-step cap, the new repositories and the stop-rule classes all differ from round 1. Round 2 results are not comparable with round 1.
- **Fingerprint.** `system_fingerprint` is the same llama.cpp build for this fine-tune and the base model. The weights facts are the only record of which weights served the run.
- **Temperature.** Requested as 0. Whether the gateway applied it was not checked.
- **Reference detector and loop counts.** The loop counts use identical (name, input) calls. A loop that varies its input slightly is not counted, as in the sphinx-11510 example. The reference pattern is known to be wrong for this state directory, and its flags are not evidence.

## Proposal for round 3: loop detection

Not built in this round, as the owner decided. The loop finding argues for a detector in the agent loop before round 3. A simple design: count consecutive identical tool calls, and after a set count (the value to choose before the round) return a message that names the repeat, or end the run as `loop`. The count and the response need the owner's approval, because each one changes which runs count as resolved. The reference-access pattern should be fixed in the same change.

## Method changes in round 2

1. **Generated caches.** The scope and line-budget checks ignore `.hypothesis/`, `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `*.pyc` files and `*.egg-info` components, and any path the base commit's `.gitignore` files ignore. Each run records `excluded_paths_count` (0 in every run of this round).
2. **Compile repair.** One repair call for each invalid map, with a fixed prompt. First-pass and repaired validity are kept apart. A failed repair skips the compiled run and records the reason.
3. **Task mix.** Round-robin across the repositories, with a 4-per-repository cap.
4. **Step cap.** 200 steps (round 1: 100), with the steps and exit reason recorded per run. The 30-minute timeout is unchanged.
5. **Stop rule and exit classes.** As described above.

## Reproduction

```bash
cd /applications/data/projects/ozmadev/ozagia/.worktrees/swe2
S=/home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs
.venv/bin/python -m ozagia.eval.instruction_ir_swe export --state "$S" --out docs/results/instruction_ir_swe_round2_qwen_2026-12-14
```

The round is complete, so no resume command is needed. The task report has the run command used for the resume.
