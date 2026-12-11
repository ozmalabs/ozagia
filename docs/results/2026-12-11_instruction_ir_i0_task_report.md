# Instruction IR, I0: task report (2026-12-11)

Branch `instruction-ir-i0`, worktree `.worktrees/ir`, base `41be688`. Nothing is committed.
The canonical checkout was not edited. The measurement is in
[`2026-12-11_instruction_ir_i0_qwen.md`](2026-12-11_instruction_ir_i0_qwen.md).

## Files

Created:

- `src/ozagia/eval/instruction_ir.py`: the instruction map schema v0 and its stdlib validator, the
  corpus loader and consistency checks, the answer and compile scorers, the runner (budget, retries,
  gateway breaker, per-call logging), the live model (through `ozagia.harness.native.http_json` and
  `read_api_key`) and the dry-run fake. CLI `python -m ozagia.eval.instruction_ir`.
- `evaluation/instruction_ir/briefs/<id>/` for six briefs (`gate_assurance`, `webauthn_physical`,
  `automatic_gates`, `run_bridge_presets`, `research_links`, `ci_fix_withheld`). Each has `prose.md`,
  `gold_ir.json` and `probes.json`.
- `tests/test_instruction_ir.py`: 80 tests. They cover the validator, corpus consistency, the scorers,
  the runner's retry, breaker and budget rules, dry mode end to end, and the live gate. None of them
  calls a model.
- `docs/results/2026-12-11_instruction_ir_i0_qwen.md`: the measurement report.
- `docs/results/2026-12-11_instruction_ir_i0_task_report.md`: this file.
- `docs/results/instruction_ir_i0_qwen_2026-12-11/`: raw logs and summaries for the frozen run
  (`calls.jsonl`, `results.json`, `summary.json`, `summary.md`), `analysis.py` with its output
  `analysis.json`, `pilot_smoke/` (1 call) and `primer_v0_1/` (54 calls). No API key is in any file;
  checked with `grep -q -F -f <key file>`.

No existing file was changed. `REPO_SHAPE.md` was not regenerated.

## Corpus

| brief | prose words | probes | two-hop | unanswerable |
|---|---|---|---|---|
| gate_assurance | 699 | 20 | 3 | 2 |
| webauthn_physical | 704 | 19 | 3 | 2 |
| automatic_gates | 734 | 20 | 3 | 3 |
| run_bridge_presets | 768 | 20 | 3 | 3 |
| research_links | 656 | 20 | 3 | 3 |
| ci_fix_withheld | 686 | 20 | 5 | 2 |

119 probes: 75 scope, check, decision or permission; 9 fact; 20 two-hop; 15 unanswerable. Every
answer type appears. Every gold map validates. `check_brief` confirms that each probe's answer
follows from the gold map. Mechanical probes are recomputed from the map. Yes/no permission
probes are checked by hand against the cited nodes, and the report says so.

## Live calls

| run | calls | retries | errors | budget |
|---|---|---|---|---|
| pilot (prose, gate_assurance, repeat 1) | 1 | 0 | 0 | `--max-calls 1` |
| frozen run (all arms, 6 briefs, 3 repeats) | 72 | 0 | 0 | `--max-calls 80` |
| primer v0.1 follow-up (compile, ir, ir_compiled; 3 repeats) | 54 | 0 | 0 | `--max-calls 60` |
| **total** | **127 of 200** | 0 | 0 | |

Settings for every call: `temperature` 0 requested, `enable_thinking` false, timeout 300 s, model
`qwen4-35b-a3b`, base URL `http://127.0.0.1:18020/v1`. All 127 replies carried the same
`system_fingerprint`. No call failed or retried. Dry runs made no network calls.

## Headline numbers

Frozen run, 357 answers per arm (119 probes times three repeats):

| arm | accuracy, strict | accuracy, contains rule | unanswerable honesty |
|---|---|---|---|
| prose | 82.1% | 98.0% | 93.3% |
| ir | 85.4% | 86.3% | 100% |
| ir_compiled | 79.8% | 84.3% | 93.3% |

- Reading: no clear advantage for either form. The strict and contains rules point opposite ways,
  because IR answers often give an id where the probe wants text. The strict IR−prose interval is
  −4.8 to +11.8 points.
- Compile (frozen, primer v0): JSON valid 100%, schema valid 0%, scope paths 100/100, checks 100/100,
  decisions 91.1/91.1, invariant coverage 100%.
- Compile (primer v0.1): schema valid 100%, decisions 87.4/87.4.
- Tokens: prose prompt 1725, ir 2081, ir_compiled answer 2464. Compile call 1492 in, 1394 out.

## Checks

Run in the worktree with its own `.venv` (`.venv/bin/python` resolves to
`.worktrees/ir/src/ozagia`).

```
.venv/bin/ruff check src tests
All checks passed!

.venv/bin/python -m pytest -q tests/test_instruction_ir.py
80 passed in 0.13s
```

Full suite (`.venv/bin/python -m pytest -q`, run from the worktree):

```
3 failed, 9365 passed, 75 skipped, 17 warnings in 1077.31s (0:17:57)
FAILED tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down
FAILED tests/test_repo_shape.py::test_this_repository_check_ignores_a_new_head
FAILED tests/test_repo_shape.py::test_this_repository_reference_is_stable_and_secret_free
```

- `test_sigint_to_the_harness_tears_everything_down` passes when run alone (`1 passed in 6.21s`), so it is a
  timing failure under full-suite load. I did not change the harness.
- The two `test_repo_shape.py` tests come from the repo-shape check. Its status for this checkout is `drift`
  ("stable checkout/source shape differs"). The committed `REPO_SHAPE.md` does not list the new module
  `src/ozagia/eval/instruction_ir.py`, and I did not regenerate it, as the brief said. The rendered title also
  uses the worktree directory name (`# ir — repository shape`), which the second test rejects. I did not
  separate those two causes. Both tests are out of scope for this worktree under the brief.

## Deviations and things to know

1. **Primer defect.** The first (frozen) run used primer v0, which left out the top-level `id` and did not
   say that `rationale` keys must be node ids. Every compiled map failed validation for that reason. I
   wrote primer v0.1 with those two points and reran the arms that read the primer (54 calls). The
   frozen result is reported as measured. The v0 prompts still reproduce from the current code: all 72
   prompt hashes in the frozen log match (`PRIMER` is unchanged, and the `--primer` option defaults to v0).
2. **Probe wording.** Before the frozen run, three "which check verifies" probes (`gate_assurance` p15,
   `automatic_gates` p15, `ci_fix_withheld` p15) were reworded to ask for the check id. The pilot had
   shown the model naming the command, which was ambiguous. This happened after the pilot and before the
   frozen run.
3. **Scoring.** The contains rule is a sensitivity measure, not the preregistered primary. It was added
   before the frozen run. The primary strict score is reported first everywhere.
4. **Constants.** Not in the design, so listed here for review: `ANSWER_MAX_TOKENS` 2048,
   `COMPILE_MAX_TOKENS` 4096 (operational limits). `RETRY_BACKOFF_S` 30 and `GATEWAY_FAILURE_LIMIT` 2
   (retry and stop rules for the shared gateway). `DECISION_MATCH_THRESHOLD` 0.5 and `COVERAGE_THRESHOLD`
   0.5 (scoring; the brief asked for a documented threshold). They are module constants and appear in each
   summary's `limits` block.
5. **Canonical checkout.** I ran `ruff check` and a pytest collection against the canonical checkout by
   mistake (a backgrounded `cd` did not carry over). Both were read-only apart from updating gitignored cache
   files. No file there was created or edited, and I did not touch its staged changes from other work.
6. The frozen run was made before the `--primer` flag existed. Its `summary.json` has no `primer` key.

## Open questions and limits

- Temperature 0 was requested but not verified, and the outputs were not stable across repeats for several
  briefs. Repeats are not identical samples.
- One model, six synthetic briefs, one probe author. The reading comparison is not decisive; see the
  measurement report's threats section.
- Decision-owner and rationale-key checks are not in the compile scorer. The owner check was run after the
  fact (`analysis.py`).
- Not done: no agent edit runs, no I1 schema work, no reasoning-on runs, no second model family.
