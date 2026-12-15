# Instruction IR, I1c round 3: task report (2026-12-14)

**Status: complete.** All 72 runs (12 instances, 3 arms, loop guard off and on) finished on the new runtime. The round did not stop early, so no resume command is needed. Results: [`2026-12-14_instruction_ir_swe_round3_qwen.md`](2026-12-14_instruction_ir_swe_round3_qwen.md).

Worktree: `.worktrees/swe3`, branch `instruction-ir-swe3`, base `f2cf3db`. Nothing committed. The main checkout was not touched. `REPO_SHAPE.md` was not regenerated.

State directory: `/home/matt/.cache/ozagia-eval-state/swe_ir_round3_swift-iq4xs/` (raw transcripts, prompts, scorer output and the 72 run records; none of it is in git). Redacted outputs: `docs/results/instruction_ir_swe_round3_qwen_2026-12-14/` (72 run files, compile records, `summary.json`, `analysis.json`, `analyse.py`, `run.log`).

## What the owner decided, and how it was carried out

- **Runtime accepted as the new pin.** `runtime_path`, `runtime_label` ("llamAmpere v0.9.0.1 (ae6445a)") and `served_since` ("2026-12-14 14:27:56 AEDT") are now in `provenance.json`, in every run record, and in the required-field list (`PROVENANCE_KEYS`, `instruction_ir_swe.py` line 132). The weights were unchanged, and `system_fingerprint` is recorded per model call (`system_fingerprint_by_call`, set in `run_agent`).
- **Fingerprint differs.** Round 2: `b15497-bce42efb5`. Round 3: `b1-ae6445a` on all 72 runs and all 8,678 model calls. The brief asked for this to be reported, not for a stop, so the round went on. Reported in the results document.
- **Design (b).** 72 runs, guard off and on, guard order alternating by task position (0-based). Round 2's compiled maps reused, with no compile call. Limits unchanged: 200 steps, 30 minutes.
- **Notice wording** changed to the owner's exact text, "You have made the same tool call 5 times in a row. Change approach." (`native.py` line 70). The tests and the results document record it. The notice stays a `user` message after the turn's tool results.
- **Open questions from the earlier report.** Notice role: `user`, confirmed. Identity versus output: the count stays on name and canonical arguments, as the owner's rule says; the new wording matches that rule.

## Changes this round

1. `src/ozagia/harness/native.py`: notice text (line 70). The guard itself is as built in the earlier round (`LOOP_WARN_AFTER`, `LOOP_STOP_AFTER`, `_LoopGuard`, `_call_key`).
2. `src/ozagia/eval/instruction_ir_swe.py`:
   - `RUN_CAP = 72` (line 117); `GUARD_LABELS` (line 123); `AGENT_LOOP_GUARD` removed, and the guard is now a per-run argument to `run_agent` (line 1171).
   - `plan_rows` builds the 72-row plan, with a guard order per task (line 1304).
   - `run_plan` takes a `boundary_check` and calls it before each new run (line 1389). It also reports `by_guard` and `guard_effect`.
   - `summarise_by_guard`, `guard_effect`, `_render_block`, `render_markdown` (lines 1571 to 1650).
   - Provenance: `model_provenance` takes the runtime fields (line 1657); `stamp` and `pin_provenance` carry them; `transcript_fingerprints_by_call` (line 1737).
   - `runtime_drift` (line 1764): one read-only `systemctl show` for the service start time and `ExecStart` path, plus the weights recomputed from disk. Returns the reason string or `None`.
   - CLI: `--runtime-path`, `--runtime-label`, `--service-unit` (lines 2075 to 2077). `run` passes `runtime_drift` as the boundary check (line 2172).
   - `dry_run` reports the guard-off condition (the scripted agent does not depend on the guard). `scripted_runner` transcript lines now carry `step`, like the real loop.
   - `RUN_PUBLIC_KEYS` (line 1951) gained the runtime fields and `system_fingerprint_by_call`.
3. Tests: `tests/test_harness_native.py` (notice text); `tests/test_instruction_ir_swe.py` (provenance, plan of 72, guard order, guard effect, markdown, boundary stop, drift checks, per-call fingerprints, public fields, and the updated 3-run expectations now six runs).

## Problems found and how they were handled

1. **The canonical venv tests the wrong code.** `/home/matt/ozmadev/ozagia/.venv` has an editable install of the canonical checkout, so `import ozagia` from the worktree loads `/applications/data/projects/ozmadev/ozagia/src`. My first pytest run from the worktree therefore tested code without the loop guard and failed. All gates were rerun with the worktree's own `.venv`, which imports `.worktrees/swe3/src`. The canonical venv was not changed. Worth fixing in the canonical environment.
2. **Export regression, caught before the final export.** The `RUN_PUBLIC_KEYS` edit dropped `provenance_missing`, `resolved` and `constraints_all_passed`. The live run was unaffected, because it writes the full record to `results.json`. The first export was therefore wrong. Fixed, a regression test was added, and the export was rebuilt from the state directory. The rebuilt export has `resolved` in all 72 files.
3. **Compile records copied from round 2.** They have round 2's provenance and no runtime fields. Not regenerated, as the design says. Disclosed in the results document. The run gate reads only their stored `provenance_missing` field, which is empty.
4. **Full suite.** Run after the live round, log at `/tmp/ozagia_swe_ir_round3/full_suite_final.log`: `3 failed, 9943 passed, 92 skipped, 17 warnings in 1149.44s`.
   - `tests/test_repo_shape.py::test_this_repository_check_ignores_a_new_head` and `..._reference_is_stable_and_secret_free`: the committed `REPO_SHAPE.md` heading is `# ozagia`, and this checkout is `swe3`. Same as rounds 2 and 3 before. Not regenerated, as instructed.
   - `tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down`: a 60-second timeout after SIGINT, not in the earlier full run. It passes alone three times, and the whole OpenCode harness file passed on rerun (82 passed). That module does not import `native.py`. Recorded as a timing flake under full-suite load.
   - The pre-live gates: `ruff check src tests` passed, and `pytest -q tests/test_instruction_ir*.py tests/test_harness_native.py` gave `447 passed, 3 skipped` (after the export fix, when the regression test was added).

## Pre-live and live checks

- Plan only (no model call): `dry: 72 runs planned; no model call.`
- Drift check against the real service and weights, before the first call: no drift.
- Live run: `OZAGIA_EVAL_LIVE=1`, `--live`, sequential, logged to `run_round3.log` in the state directory. Gateway listed the model. The key was read in process and is not in any committed output (checked: 0 hits in 90 files).
- Stop conditions: none fired. No infrastructure failure, no timeout before model output, no pin change, `stopped: null`.

## Outcome in brief

- 72 of 72 runs finished; 13 resolved with the guard on, 11 with it off. Guard-on runs had 95.3 mean steps, against 145.8 off. Exact McNemar on resolved is p = 0.69 across 36 pairs.
- The guard ended 7 runs as `loop`. It did not stop a pattern of five identical calls, one different call, and five again, which ran to the cap once. Details in the results document.
- Round 2 against round 3 guard off: 8 against 11 of 36 resolved, p = 0.375. Labelled as a runtime change only.
- Error and timeout runs: one model-side error (`xarray-6461` `prose_requirements`, guard on, step 107, scored as resolved), one timeout (`pytest-10081` `prose_requirements`, guard off, step 37). Both are run outcomes.
- Constraint breaks: 3 runs. One is resolved (`seaborn-3069` `prose_requirements`, guard off), which the scorer does not catch.

## Open questions for the owner

**Answered 2026-12-15.** The owner accepted the recommendations: (1) a model error counts as not resolved, and a run that breaks a checked constraint is not resolved either; (2) later rounds use a window rule (6 of the last 10 calls warn, 8 stop); (3) the compile records are re-stamped with the round 2 runtime; (4) worktree work uses the worktree's own venv. The results document has the revised numbers. The questions as first asked:


1. **Model errors in the headline numbers.** The scorer counts the `xarray-6461` error run as resolved. Round 2's rule counted model errors as not resolved. Both sensitivity versions are in `analysis.json`. Which one is the headline?
2. **The guard's gap.** The five-then-one pattern never reaches ten. Should the next round count identical calls over a window, not in a row? That changes what "loop" means, so it is the owner's call.
3. **Compile provenance.** Should the 12 round 2 compile records be re-stamped with a note that they came from the round 2 runtime? I left them as they were.
4. **Canonical venv.** The editable install points at the canonical checkout, which can mislead worktree test runs. Re-install it from the worktree, or use the worktree venv as the rule for worktree work?
