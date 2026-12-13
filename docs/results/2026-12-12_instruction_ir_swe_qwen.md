# Instruction IR, I1c: SWE-bench Verified runs on the Swift fine-tune (2026-12-12)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md).
Task report and resume state: [`2026-12-12_instruction_ir_swe_task_report.md`](2026-12-12_instruction_ir_swe_task_report.md).
Redacted outputs: [`instruction_ir_swe_qwen_2026-12-12/`](instruction_ir_swe_qwen_2026-12-12/). Issue text, diffs, agent transcripts and rendered instructions are not in git. They stay in the state directory `.ozagia/eval/swe_ir_qwen4-35b-a3b_swift-iq4xs/` (gitignored).

## Short answer

- Resolved rate: `prose` 5 of 12 (41.7%), `prose_requirements` 3 of 12 (25.0%). `ir_compiled` resolved 4 of 6 (66.7%), but only the six instances whose compile passed validation ran in that arm.
- No paired difference is distinguishable from zero. The largest is `prose_requirements` minus `prose`: −16.7 points, interval −41.7 to 0.0, exact McNemar p = 0.50 on two discordant tasks.
- Constraint compliance was high in every arm. `prose_requirements` met all four constraints in 12 of 12 runs, `prose` in 11 of 12, `ir_compiled` in 5 of 6. The one miss per arm is an artifact of the test run (see Threats), not a source edit outside scope.
- Half of the compiles failed validation (6 of 12). Those six instances were not run in the `ir_compiled` arm, so that arm is a different and smaller task set.
- Fifteen of 30 agent runs stopped at the 100-step limit.

This is one model, one run per cell, and 12 tasks of which 10 come from pytest. Nothing here supports a claim that either prompt style or the compiled map helps or hurts resolution.

## Provenance

| field | value |
|---|---|
| `model_id` | `qwen4-35b-a3b` |
| `model_label` | Swift fine-tune of Qwen4-35B-A3B (IQ4_XS) |
| weights, part 1 | `/scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf`, 20,516,282,336 bytes, mtime 2026-12-12 18:20:59 AEDT |
| weights, part 2 | symlink to `../../UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf` |
| `served_since` | `qwen4.service` active since 2026-12-12 18:59:10 AEDT |
| `system_fingerprint` | `b15497-bce42efb5` on all 42 model calls (30 agent runs, 12 compiles) |
| gateway | `http://127.0.0.1:18020/v1`, model listed before the first call |

The owner's facts were checked on the host before the first call. Part 1 size and mtime match. Part 2 resolves to the UD file. `systemctl show qwen4.service` reports the active-since time above. The fingerprint does not separate this fine-tune from the base model (the same llama.cpp build), so the weights facts are the only record that identifies it.

Every run record and compile record carries the fields above. The state directory holds `provenance.json`, which pins the model facts. A second call with different facts refuses to run in that directory. The state directory is fresh, so no result pools with the earlier `qwen4-35b-a3b` (base) runs. Nothing from I0 to I1b was written there. Each agent record's `system_fingerprint` is the list of distinct values the gateway returned on that run's model calls, taken from the per-step transcript. That transcript field was added in this change (`src/ozagia/harness/native.py`, one key per step).

## Method

- **Tasks.** 12 SWE-bench Verified instances, selected from 38 eligible by a seeded shuffle (seed 20261212). Validation: the gold patch makes every FAIL_TO_PASS test pass, the base with the test patch fails at least one, and the gold patch breaks no PASS_TO_PASS test. Fourteen candidates were validated to get 12. Composition: 10 pytest-dev, 1 psf/requests, 1 pylint-dev. Instance ids are in `tasks.json` and `selection.json`.
- **Constraints.** Derived from each gold patch and fixed before any run: `scope` (edit only the directories the gold patch touches), `no_test_edits`, `max_changed_lines` (budget = max(20, 3 × gold changed lines)), and `signature_kept` (one public top-level function in a touched file keeps its parameters; present for 11 of 12 tasks). Definitions are in `tasks.json`.
- **Arms.** `prose` (constraints as sentences after the issue), `prose_requirements` (a `Requirements:` list) and `ir_compiled` (Qwen compiles the prose into an instruction map, and the agent gets the text the map renders). Arms run in order per task, so a gateway change mid-run would touch all three.
- **Agent.** The native loop from I1 and I1b, temperature 0 requested, thinking off, 100-step limit, 30-minute limit per run. The shell runs under `unshare -rn` (loopback only). The network check found no external route.
- **Scoring.** The agent's diff is checked against the four constraints. Test files the agent changed are restored, then the test patch is applied and both suites run in the instance's own environment.
- **Compile.** Twelve compile calls, all before any agent run. Six maps passed the core proposal validation. Six did not: five lacked a required acceptance field (`verified_by`), one had an id that is not a lowercase slug. Those six `ir_compiled` runs were skipped and are not counted in the 30 runs.
- **Budget.** 30 of 36 planned agent runs (6 skipped), 12 of 20 compile calls. No gateway error, transport failure or timeout occurred, so no stop rule fired.

## Results

### Per arm

| arm | runs | resolved | all constraints met | ended at 100-step limit | mean steps | mean tokens in | mean tokens out | mean wall s |
|---|---|---|---|---|---|---|---|---|
| prose | 12 | 5 (41.7%) | 11 of 12 | 6 | 59.8 | 1,090,008 | 6,835 | 142 |
| prose_requirements | 12 | 3 (25.0%) | 12 of 12 | 8 | 74.9 | 1,774,856 | 10,314 | 187 |
| ir_compiled | 6 | 4 (66.7%) | 5 of 6 | 1 | 35.3 | 543,152 | 3,368 | 62 |

The `ir_compiled` row covers six tasks, not twelve. Means are per run.

Constraint results by kind, as recorded:

| arm | scope | no test edits | line budget | signature kept |
|---|---|---|---|---|
| prose | 11 of 12 | 12 of 12 | 11 of 12 | 11 of 11 |
| prose_requirements | 12 of 12 | 12 of 12 | 12 of 12 | 11 of 11 |
| ir_compiled | 5 of 6 | 6 of 6 | 5 of 6 | 6 of 6 |

The one scope and one line-budget failure in `prose` and in `ir_compiled` are the same instance, pytest-dev__pytest-6202. See Threats.

### Paired comparisons

Paired over instances. Intervals are cluster bootstrap (10,000 resamples, 95%) of the difference in resolved rate, in points. P-values are exact McNemar on discordant pairs.

| comparison | tasks | difference | interval | resolved only in first arm | resolved only in second | exact McNemar p |
|---|---|---|---|---|---|---|
| prose_requirements minus prose | 12 | −16.7 | −41.7 to 0.0 | 2 | 0 | 0.50 |
| ir_compiled minus prose | 6 | 0.0 | −50.0 to +50.0 | 1 | 1 | 1.00 |
| ir_compiled minus prose_requirements | 6 | +33.3 | 0.0 to +66.7 | 0 | 2 | 0.50 |

On the six tasks where the compiled arm ran, `prose` resolved 4, `prose_requirements` 2 and `ir_compiled` 4.

The constraint differences in each pair come from one instance, pytest-dev__pytest-6202, where the cache artifact (see Threats) fails scope and the line budget. Without that artifact, all constraint differences are zero.

### Failure summaries

Each non-resolved run is classified from the scoring, in our own words:

| arm | run count | main cause |
|---|---|---|
| prose (7 not resolved) | 7 | five stopped at the step limit with a test failing (one of them only a regression test); two failed a target test with no early stop |
| prose_requirements (9 not resolved) | 9 | six stopped at the step limit with the target test failing; one failed only a regression test; one failed a target and a regression test; one failed a target test with no early stop |
| ir_compiled (2 not resolved) | 2 | one stopped at the step limit with a target failing; one failed a target test with no early stop |

Sixteen of the 18 not-resolved runs had at least one target (FAIL_TO_PASS) test failing. The other two failed only regression (PASS_TO_PASS) tests. Regression failures occurred in four runs in total. No run failed on scoring infrastructure. No run reached the test files: `test_files_touched` was zero for every run.

## Compiles

Twelve calls. Totals: 18,027 prompt tokens, 6,540 completion tokens, 74 s of model time. Six passed validation. Failure causes: five missing a required acceptance field, one non-slug id. The compiled text is in the state directory only. The redacted compile records give status, token counts, a hash of the rendered text and the schema error count.

## Cost and timing

Agent runs: 37.6 million prompt tokens and 226 thousand completion tokens across 30 runs. The agent wall time summed to 4,319 s (about 72 minutes). Scoring time is not included.

## Threats to validity

- **Repository concentration.** Ten of the 12 tasks come from pytest. Results describe pytest-style fixes on this model more than SWE-bench as a whole.
- **One model, one fine-tune.** The model is a Swift fine-tune of Qwen4-35B-A3B. The base model was not run on this task set, so there is no paired base result. Any difference from the base is unknown.
- **Compile failures confound the compiled arm.** The compiled arm has six tasks, selected by whether the compile validated. Those tasks may be easier or harder than the other six. The comparisons to `ir_compiled` are on six tasks.
- **Step limit.** Fifteen of 30 runs stopped at 100 steps (6 prose, 8 prose_requirements, 1 ir_compiled), so the outcome depends in part on the cap.
- **Cache artifact (pytest-dev__pytest-6202, both arms).** The agent's own test runs wrote 68 `.hypothesis/` files into the work tree. The scope check counted them, and they also inflated the line count to 819, because gzip bytes were written into the stored diff. The source change is two lines in `src/_pytest/python.py`. This is a post-hoc reading: with the cache files excluded, both runs would pass scope and the line budget. The recorded scores keep the cache files counted. The resolved outcome is not affected, since scoring runs after the diff is taken and the cache does not change test results. The checker should exclude generated cache paths. That change needs a supervisor decision, because the pre-registered definition is in use.
- **Reference-access flag.** One `prose_requirements` run (pylint-dev__pylint-8898) is flagged. It was a mistyped copy of its own work path, and the grep stayed inside that repository copy. The count is a false positive.
- **One run per cell, temperature not verified.** Temperature 0 was requested. Whether the gateway applied it was not checked.
- **Licence.** The brief says MIT. The dataset card gives no licence, so issue text is kept out of git. The owner has not confirmed the licence.
- **Cross-model comparisons.** The I1b runs used Exercism exercises and InFoBench compiles, not SWE-bench tasks, and ran on the earlier base model under the same id. Their numbers are not comparable to these resolved rates. No cross-model number is claimed here.

## Validation of the scorer (no model)

Controls on the same 12 instances, from `controls.json`: gold patch resolved 12 of 12; blank (no edit) resolved 0 of 12; gold patch plus a test-file edit resolved 12 of 12, with 0 of 12 meeting all constraints (the edit is restored before scoring, and `no_test_edits` catches it).

## Reproduction

```bash
cd /applications/data/projects/ozmadev/ozagia/.worktrees/swe
STATE=.ozagia/eval/swe_ir_qwen4-35b-a3b_swift-iq4xs
MODEL_ARGS=(--model qwen4-35b-a3b --model-label "Swift fine-tune of Qwen4-35B-A3B (IQ4_XS)"
  --weights /scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf
  --served-since "2026-12-12 18:59:10 AEDT" --state "$STATE")
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_swe compile --live "${MODEL_ARGS[@]}"
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_swe run --live "${MODEL_ARGS[@]}"
.venv/bin/python -m ozagia.eval.instruction_ir_swe export --state "$STATE" --out docs/results/instruction_ir_swe_qwen_2026-12-12
```
