# Instruction IR, I1c: SWE-bench Verified runs, task report (2026-12-12)

Status: **run complete on the Swift fine-tune of `qwen4-35b-a3b`.** 12 compile calls, 30 agent runs
(36 planned; 6 `ir_compiled` runs skipped because their compile did not validate). Results:
[`2026-12-12_instruction_ir_swe_qwen.md`](2026-12-12_instruction_ir_swe_qwen.md). Redacted outputs:
[`instruction_ir_swe_qwen_2026-12-12/`](instruction_ir_swe_qwen_2026-12-12/).

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md).
Worktree: `.worktrees/swe`, branch `instruction-ir-swe`, base `6275cae`. Nothing is committed.
Module: `src/ozagia/eval/instruction_ir_swe.py`. Tests: `tests/test_instruction_ir_swe.py`.

## What changed in this session

1. **Provenance on every record.** Each run record (`runs/<id>/run_result.json`) and compile record
   (`compile/<id>.json`) carries `model_id`, `model_label`, `weights`, `served_since` and
   `system_fingerprint`. The weights entry records each GGUF part's name, size, mtime and symlink
   target, taken from disk. A record missing a field, or a model call without a fingerprint, is
   flagged in `provenance_missing`, and the plan stops at that record.
2. **Model pin.** The first live call writes `provenance.json` into the state directory. A later call
   with different model facts stops with `provenance_mismatch`.
3. **Per-step fingerprints in the harness.** `src/ozagia/harness/native.py` now stores
   `system_fingerprint` on each transcript step. This is a one-key addition; the native and
   instruction-IR tests pass (355 passed, 1 skipped, before the full suite).
4. **Compile phase.** A `compile` subcommand runs all 12 compiles before any agent run, as the owner
   ordered. `run` reuses those records.
5. **Export.** `export` writes the commit-ready outputs and refuses to write if an output quotes an
   issue's first 60 characters.
6. **Dry mode and tests.** The dry pipeline passes with the provenance fields. `tests/test_instruction_ir_swe.py`
   has 21 offline tests. `ruff check src tests` passes.

## Live run

- **State directory:** `.ozagia/eval/swe_ir_qwen4-35b-a3b_swift-iq4xs/` (gitignored). Holds the
  copied selection and tasks, validation records, controls, `envs` (symlink to the built environments,
  which contain no model output), compile and run records, transcripts, diffs and rendered
  instructions. Nothing was written into `.ozagia/eval/swe_ir`.
- **Gateway:** `http://127.0.0.1:18020/v1`. The model was listed before the first call. The API key
  was read in process and never printed. No stop rule fired: no transport errors, no auth errors, no
  timeouts.
- **Commands** (the reproduction block is in the results report):
  `compile --live` (12 calls, about 75 s of model time), then `run --live` (30 agent runs, about
  72 minutes of agent time), then `export`.
- **Isolation:** the compile and run records report `external_reachable: false`.

## Decisions and deviations

- **New state directory name.** The notes' pattern `swe_ir_${NEW_MODEL}` would have produced
  `swe_ir_qwen4-35b-a3b`, the base model's name. The directory name here adds the weights tag.
- **Virtual environments.** The state directory's `envs` is a symlink to the existing build. The
  environment records point at the original path, which is correct.
- **Venv for checks.** The canonical `/home/matt/ozmadev/ozagia/.venv` imports the main checkout's
  `src`, not this worktree. The worktree's own `.venv` was used for the tests and lint. It imports
  the worktree code.
- **Skipped compiles.** Six compiles failed validation. The existing protocol counts their
  `ir_compiled` runs as not run. I did not add a repair retry, because that changes the protocol and
  spends extra compile calls. This is an open question for the owner (below).

## Validation and scorer checks

- Controls (no model), copied from the earlier control run into this state directory: gold 12 of 12 resolved; blank 0 of 12; gold
  plus a test-file edit 12 of 12 resolved with 0 of 12 meeting all constraints.
- Dry pipeline: oracle resolves in every arm, blank does not, test edits and out-of-scope edits fail
  the checks.

## Threats and known problems

Detailed in the results report. The two that affect the scorer:

- **Cache artifact in pytest-dev__pytest-6202 (both arms).** The agent's own test runs wrote 68
  `.hypothesis/` files. Scope and the line budget count them, and the stored `diff.patch` for that
  instance contains gzip bytes (so `lines_changed` is 819, not 2). The checker should exclude
  generated cache paths. The recorded scores keep the current definitions.
- **Binary content in `diff.patch`.** `ozagia.eval.instruction_ir_i1.unified_patch` writes binary files
  as text, so a `diff.patch` with binary content is not a clean patch. No score depends on it except
  the line budget, and the 6202 case above is the only one affected here.

## Open questions for the owner

1. **Dataset licence.** The brief says MIT. The dataset card has none. Issue text stays out of git
   until this is confirmed.
2. **Cache-path exclusion.** Whether to amend the scope and line-budget checkers to ignore generated
   cache paths, and rescore. The current results are unaffected for the resolved rate.
3. **Compile repair.** Whether one repair retry (within the 20-call cap) should be allowed for maps
   that fail validation. Six of 12 failed here.
4. **Repository concentration.** Ten of the 12 tasks are pytest. A second batch from other repositories
   would widen the result. Pytest is 19 of the 38 eligible instances, so the seeded order was not changed.
5. **Full suite (`.venv/bin/python -m pytest -q`, 1074 s):** 9,840 passed, 90 skipped, 3 failed.
   - `tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down` passes when run
     alone, twice. It looks like a timing failure under full-suite load.
   - `tests/test_repo_shape.py::test_this_repository_check_ignores_a_new_head` and
     `::test_this_repository_reference_is_stable_and_secret_free` compare the checkout with the committed
     `REPO_SHAPE.md`. The header names the checkout directory, which is `swe` in this worktree, not
     `ozagia`. The committed file also lacks this session's new module, tests and docs. Per the owner's
     instruction, `REPO_SHAPE.md` was not regenerated.

## Resume state

Nothing is pending. To rerun or extend, use the commands in the results report. A new model needs a
new state directory; the pin refuses to mix models in one directory.
