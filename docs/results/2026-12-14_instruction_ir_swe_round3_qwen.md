# Instruction IR, I1c round 3: loop guard and runtime change on the Swift fine-tune (2026-12-14)

**Status: complete.** All 72 agent runs finished (12 instances, 3 arms, loop guard off and on). The round did not stop early. No compile call was made. No run had an infrastructure failure.

Task report: [`2026-12-14_instruction_ir_swe_round3_task_report.md`](2026-12-14_instruction_ir_swe_round3_task_report.md).
Round 2 (the comparison baseline): [`2026-12-14_instruction_ir_swe_round2_qwen.md`](2026-12-14_instruction_ir_swe_round2_qwen.md).
Redacted outputs: [`instruction_ir_swe_round3_qwen_2026-12-14/`](instruction_ir_swe_round3_qwen_2026-12-14/), with `analysis.json` (every number below) and `analyse.py` (reproduces it from the exports of rounds 2 and 3).
Issue text, diffs, transcripts, test output and rendered instructions stay in the state directory `/home/matt/.cache/ozagia-eval-state/swe_ir_round3_swift-iq4xs/`, outside git.

## Short answer

- **Loop guard, guard on against guard off** (36 paired task by arm cells): resolved 13 against 11. Four cells resolved only with the guard on, two only without it. Exact McNemar p = 0.69. If a model error is counted as not resolved (see Threats), the counts are 12 against 11, p = 1.00.
- **What the guard does change is the step count.** Mean steps fell from 145.8 to 95.3, and the step cap was hit 12 times instead of 24. The guard ended 7 runs as `loop`, at steps 24 to 74.
- **Arms within each condition** (12 instances each): with the guard off, `prose` 3, `prose_requirements` 4, `ir_compiled` 4 resolved; no difference is significant (all p = 1.00). With the guard on, `prose` 5, `prose_requirements` 2, `ir_compiled` 6. With the guard on, `ir_compiled` resolved four cells that `prose_requirements` did not, and none the other way (p = 0.125). `prose` resolved three that `prose_requirements` did not, and none the other way (p = 0.25). Neither is significant.
- **Runtime change, round 2 against round 3 guard off** (same tasks, same maps, same harness): resolved 8 of 36 against 11 of 36. Four cells gained, one lost, exact McNemar p = 0.375. The runtime change alone does not establish a difference.
- **The runtime changed the fingerprint.** Every round 3 call returned `system_fingerprint` `b1-ae6445a`. Round 2 recorded `b15497-bce42efb5`.
- **The guard has a gap.** A run can repeat one call five times, make one different call, and repeat again. That resets the streak every time, so the stop at ten never fires. Four guard-on runs warned without stopping, and one of them warned 32 times and ran to the 200-step cap.

## Provenance

| field | value |
|---|---|
| `model_id` | `qwen4-35b-a3b` (as in rounds 1 and 2) |
| `model_label` | Swift fine-tune of Qwen4-35B-A3B (IQ4_XS) |
| weights, part 1 | `/scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf`, 20,516,282,336 bytes, mtime 2026-12-12 18:20:59 +1100 (unchanged) |
| weights, part 2 | symlink to `../../UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf`, 11,520,258,240 bytes, mtime 2026-12-04 23:01:48 +1100 (unchanged) |
| `runtime_path` | `/scratch/qwen4/runtime/llamampere-v0.9.0.1-ae6445a-queen/llama-server` |
| `runtime_label` | llamAmpere v0.9.0.1 (ae6445a) |
| `served_since` | 2026-12-14 14:27:56 AEDT (`qwen4.service` restart; round 2 was 2026-12-12 18:59:10 AEDT) |
| `system_fingerprint` | `b1-ae6445a` on all 72 runs and on all 8,678 model calls in them |
| gateway | `http://127.0.0.1:18020/v1`; lists `qwen4-35b-a3b` |

Every run record carries these fields, and `provenance_missing` is empty in all 72. The state directory holds the pin in `provenance.json`.

**Drift check.** Before each of the 72 runs, the harness read `systemctl show qwen4.service` (start time and `ExecStart` path), and recomputed the weights' path, size and mtime. Nothing changed. The round would have stopped at the next run boundary if anything had.

**Fingerprint against round 2.** It differs. Round 2 used `b15497-bce42efb5` on all 36 runs and all 21 compile calls. Round 3 used `b1-ae6445a` on all 72 runs. The per-call values were not recorded in round 2, so the comparison is per run only. The fingerprint is the only runtime identifier the gateway returns. The runtime path, label and start time are recorded from the service, not from the gateway.

**Compile records.** The 12 compile records are round 2's files, copied unchanged. They carry round 2's provenance (`served_since` 2026-12-12 18:59:10 AEDT, fingerprint `b15497-bce42efb5`) and no `runtime_path` or `runtime_label`. Nothing was recompiled, as the design says. The `ir_compiled` arm therefore uses maps written on the round 2 runtime, and runs the agent on the round 3 runtime. This is a known gap in provenance, listed under Threats.

**Calls and cost.** 72 agent runs, 8,678 model steps, 332.2 million input tokens and 1.3 million output tokens. Summed agent wall time was 5.4 hours. Calls were sequential. The API key was read in process and never printed. A search of the 90 committed and pinned files for the key's value found none.

## Design, as run

- Tasks: the same 12 SWE-bench Verified instances as round 2 (`tasks.json`, `selection.json`). Maps: round 2's compiled maps. Harness: round 2's, with the loop guard added. Scorer: unchanged.
- Guard order alternates by task position in `tasks.json` (0-based): guard off first at positions 0, 2, 4, 6, 8 and 10, guard on first at positions 1, 3, 5, 7, 9 and 11.
- Limits per run: 200 steps and 30 minutes, as in round 2.
- Loop guard, as built: a call counts as identical when its tool name and canonical arguments match the call before. At five in a row the harness adds one `user` message after that turn's tool results, with this exact text: **"You have made the same tool call 5 times in a row. Change approach."** The guard stops the run with `loop` at ten in a row. A different call resets the count. Identity is name and arguments, not the tool's output.

## (1) Loop guard effect: on against off

Paired by task and arm: 36 pairs. The direction is guard on minus guard off.

| | guard off | guard on |
|---|---|---|
| resolved (scorer) | 11 of 36 | 13 of 36 |
| mean steps | 145.8 | 95.3 |
| median steps | 200 | 52 |
| step-cap hits (200) | 24 | 12 |
| exit `done` | 11 | 16 |
| exit `max_steps` | 24 | 12 |
| exit `loop` | 0 | 7 |
| exit `error` (model-side) | 0 | 1 |
| exit `timeout` | 1 | 0 |
| runs with a warning | 0 | 11 |

Paired resolved outcomes: resolved in both 9 cells, resolved only with the guard on 4, only with the guard off 2, in neither 21. Exact McNemar p = 0.69 (two-sided). The paired mean step difference is −50.4 steps, and the median is −6.5.

By arm (12 pairs each, resolved off to on, with the discordant pairs):

| arm | off | on | only on | only off | exact McNemar p |
|---|---|---|---|---|---|
| `prose` | 3 | 5 | 2 | 0 | 0.50 |
| `prose_requirements` | 4 | 2 | 0 | 2 | 0.50 |
| `ir_compiled` | 4 | 6 | 2 | 0 | 0.50 |

**Loop stops.** Seven runs ended as `loop`, at steps 24, 34, 38, 40, 49, 71 and 74. Their guard-off counterparts resolved in one case (`xarray-3095` `prose_requirements`, at the cap). The other six did not resolve: five hit the 200-step cap, and `pytest-10081` `prose_requirements` timed out at step 37. One loop stop was resolved by the scorer: `sphinx-doc/sphinx-9658` `prose` stopped at step 40 with a passing tree. The guard ended that run before the cap, and the scorer still counted it resolved.

**Warnings without a stop.** Eleven guard-on runs warned. Four of them never reached ten in a row:
- `pylint-dev/pylint-4970` `prose` warned 32 times (steps 10, 17, 23, ...). Its pattern was five identical calls, one different call, then five identical calls again. It changed 2 lines, did not resolve, and ran to the 200-step cap.
- `psf/requests-6028` `prose` warned once and ran to the cap.
- `mwaskom/seaborn-3069` `prose` warned once and finished with `done`, unresolved.
- `pydata/xarray-3095` `ir_compiled` warned once and finished with `done`, resolved.

I read the first pattern from the transcript: the warnings fall every six or seven steps, which matches a streak of five, a different call, and five again. The rule is as built ("warns once per streak, the count resets on a different call"), so this is the rule working as written, and the gap is in the rule.

## (2) Arm comparison within each guard condition

Each condition has 12 instances, one run per arm. Sign is the second arm minus the first. Exact two-sided McNemar on the discordant pairs.

| condition | comparison | resolved first | resolved second | only first | only second | exact p |
|---|---|---|---|---|---|---|
| guard off | `prose_requirements` minus `prose` | 3 | 4 | 0 | 1 | 1.00 |
| guard off | `ir_compiled` minus `prose` | 3 | 4 | 0 | 1 | 1.00 |
| guard off | `ir_compiled` minus `prose_requirements` | 4 | 4 | 1 | 1 | 1.00 |
| guard on | `prose_requirements` minus `prose` | 5 | 2 | 3 | 0 | 0.25 |
| guard on | `ir_compiled` minus `prose` | 5 | 6 | 0 | 1 | 1.00 |
| guard on | `ir_compiled` minus `prose_requirements` | 2 | 6 | 0 | 4 | 0.125 |

The largest gap is `ir_compiled` against `prose_requirements` with the guard on: four cells against none, p = 0.125. That is not significant, and the bootstrap in `analysis.json` covers zero. The guard-on `prose_requirements` arm is the weakest. Its resolved count is lower, and five of its runs ended as `loop` (four) or model error (one).

Constraint compliance: three runs failed a constraint, and the arms do not differ in that count (see Failure summaries).

## (3) Round 2 against round 3, guard off

This isolates the runtime change. The tasks, the maps, the instruction text (identical `instruction_sha256` in 36 of 36 pairs) and the harness with the guard off are the same. Only the serving runtime differs, and the fingerprint.

| arm | round 2 resolved | round 3 guard off resolved | round 2 only | round 3 only | exact p |
|---|---|---|---|---|---|
| `prose` | 2 | 3 | 0 | 1 | 1.00 |
| `prose_requirements` | 2 | 4 | 0 | 2 | 0.50 |
| `ir_compiled` | 4 | 4 | 1 | 1 | 1.00 |
| all 36 pairs | 8 | 11 | 1 | 4 | 0.375 |

Mean steps: 139.1 in round 2, 145.8 in round 3 guard off. The paired mean difference is +6.6 steps. Round 2 had 23 step-cap hits and round 3 guard off had 24. Round 2 had one model error (`seaborn-3069` `prose`), and round 3 guard off had one timeout at 37 steps (`pytest-10081` `prose_requirements`).

The +3 resolved is not significant. It is a difference between two sampled runs of the same tasks on two runtimes. The runs use temperature 0, and this round does not measure run-to-run variation on a fixed runtime, so the size of the runtime effect cannot be separated from that variation.

## Failure summaries

Unresolved runs, from the public run records. All 25 guard-off and all 23 guard-on unresolved runs failed at least one fail-to-pass test. None failed a pass-to-pass test. Two runs edited test files, and the scorer restored them before scoring.

| condition | unresolved | exit `max_steps` | exit `loop` | exit `done` | exit `timeout` | no edit to the repository |
|---|---|---|---|---|---|---|
| guard off | 25 | 21 | 0 | 3 | 1 | 19 |
| guard on | 23 | 12 | 6 | 5 | 0 | 14 |

The guard converts cap hits into `loop` stops, and the unresolved count falls from 25 to 23. Most unresolved runs made no edit: 19 without the guard and 14 with it. The agents mostly searched and read, and did not reach a fix.

Other outcomes:
- **Constraint breaks (3 runs).** `mwaskom/seaborn-3069` `prose_requirements` (guard off) is resolved, but it breaks the scope, line-budget and test-edit constraints (341 changed lines, three test files edited and restored before scoring). `pylint-dev/pylint-6386` `ir_compiled` (guard on) breaks scope and is not resolved. `sphinx-doc/sphinx-11510` `ir_compiled` (guard on) breaks all three and is not resolved. The scorer's `resolved` does not check constraints, so the first run is counted as resolved in the tables above.
- **Model error (1 run).** `pydata/xarray-6461` `prose_requirements` (guard on) got a model-side error at step 107, after output. The scorer ran on the tree the agent left, which passes, so `resolved` is true. Treated as not resolved, per the round 2 rule, the counts change (see Threats).
- **Timeout (1 run).** `pytest-dev/pytest-10081` `prose_requirements` (guard off) reached the 30-minute limit at step 37. It had model output, so it is a run outcome, not an infrastructure stop.
- **Infrastructure stops.** None.
- **Reference access and network.** Zero calls matched the reference pattern in all 72 runs, and zero network commands were attempted.

## Threats to validity

- **Small samples.** Each condition has 12 instances and one run per cell. Every comparison above is non-significant. The largest gap (`ir_compiled` against `prose_requirements`, guard on) rests on four discordant pairs.
- **Error handling changes the answer.** The scorer counts `xarray-6461` `prose_requirements` (guard on) as resolved. Counting model-side errors as not resolved, as round 2 did, gives: guard on 12 against guard off 11, exact p = 1.00 (3 cells resolved only with the guard off, 4 only with it on). With the guard on, `ir_compiled` resolved five cells that `prose_requirements` did not, and none the other way (p = 0.0625). `prose` resolved four cells that `prose_requirements` did not, and none the other way (p = 0.125). Both sensitivity results are in `analysis.json`. Neither is significant. The owner should pick the rule before these numbers are quoted.
- **The guard's stop depends on identical calls.** Loops that vary the call slightly, or alternate with one other call, do not reach ten. The pylint run above is an example. The guard therefore underestimates loops, and the guard-on arm's resolved counts still include runs that loop in other ways.
- **The guard changes cost, not only outcomes.** Guard-on runs used about two-thirds of the steps. The step cap binds less often, so the guard changes which runs can finish. The resolved counts do not show a clear effect of that.
- **Compile records were made on round 2's runtime.** The `ir_compiled` maps came from the round 2 runtime with the same weights. The agent runs in round 3 used the new runtime. The rendered instructions are the same text, so the instruction is fixed, but the provenance of those 12 files is incomplete (see Provenance).
- **Runtime versus noise.** The round 2 against round 3 comparison is a single pair of samples on two runtimes. Temperature 0 does not guarantee identical output across runs or builds. The noise floor on a fixed runtime was not measured.
- **Reference-access pattern.** Round 2's reference flags were false positives on the state directory name. Round 3 used the corrected pattern, which matched nothing. Round 2's flags do not affect its resolved counts, so round 2's numbers stand as recorded, and the round 2 comparison is not affected by the pattern change.
- **Loop identity.** The guard counts identical name and arguments. It does not count identical results. A streak of one call whose output changes, such as rerunning a test after an edit, reaches the warning and the stop. The notice text says "same tool call", which matches the rule as built.
- **Task set.** Twelve instances from five repositories (requests, pylint, pytest, xarray, sphinx, seaborn). Sympy, astroid and marshmallow are absent, as in round 2.
- **Licence.** The dataset card does not state a licence, as in round 2. Issue text is not in git.
- **Constraint checks do not test correctness.** Constraints catch test edits, scope and line budget. They do not show that a patch is right.

## Reproduction

```bash
cd /applications/data/projects/ozmadev/ozagia/.worktrees/swe3
S=/home/matt/.cache/ozagia-eval-state/swe_ir_round3_swift-iq4xs
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_swe run --live --state "$S" \
  --model-label "Swift fine-tune of Qwen4-35B-A3B (IQ4_XS)" \
  --weights /scratch/qwen4/models/Swift-IQ4_XS/IQ4_XS/Swift-Qwen4-35B-A3B-IQ4_XS-00001-of-00002.gguf \
  --served-since "2026-12-14 14:27:56 AEDT" \
  --runtime-path /scratch/qwen4/runtime/llamampere-v0.9.0.1-ae6445a-queen/llama-server \
  --runtime-label "llamAmpere v0.9.0.1 (ae6445a)" --service-unit qwen4.service
.venv/bin/python -m ozagia.eval.instruction_ir_swe export --state "$S" --out docs/results/instruction_ir_swe_round3_qwen_2026-12-14
.venv/bin/python docs/results/instruction_ir_swe_round3_qwen_2026-12-14/analyse.py \
  --r2 docs/results/instruction_ir_swe_round2_qwen_2026-12-14 \
  --r3 docs/results/instruction_ir_swe_round3_qwen_2026-12-14 \
  --out docs/results/instruction_ir_swe_round3_qwen_2026-12-14/analysis.json
```

The run is complete, so the first command is for reference only. Running it again on this state directory makes no model call, because all 72 records exist. It still reads the gateway's model list first.
