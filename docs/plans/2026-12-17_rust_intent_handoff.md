# Rust acceptance cases from the two Ozagia sessions

December 17 · Handoff for `ozagia-ui-001` and `ozagia-bootstrap-01`. These
are parity obligations, not evidence that the Rust ports have passed. Source
commits are in the shared local Git repository, including unmerged branches.

| Source | Reproducible starting point |
|---|---|
| Intent learning in Ozagia | `archive/ozagia-intent-replay` at `efc6f56` on `aed0994`: `src/ozagia/eval/followup_scope.py:bind_native_test_exit`, `tests/test_followup_scope.py`, `tests/test_harness_native.py` and the December 12 shell interpretation plan/results. Offline research snapshot, not production authority. |
| Ozagia’s agent interface and integrations | `aed0994` reference builds and current-test checks; `feat/ozma-bootstrap-b4` at `5c1d6fc` (native recovery), `a280b02` (MR0), `c342d42` (request adapter). See `docs/results/2026-12-17_ozma_bootstrap_b4.md` there. Rust MR1 `757231c`, portfolio preview `ee135a2`. |

## B2 / D5–D6 / I4: record facts before interpreting them

- Model **process intent**, not a shell permission inferred from prose. Represent
  the intended result, inputs, pipeline, interpreter, output and side effects.
  Prefer an existing scoped operation (test, search, read) when equivalent;
  preserve unknowns for compound commands and inline code. Recognition cannot
  grant execution. Keep model-visible text separate from structured receipts.
- Persist a qualified task, attempt, step, original tool-call ID, workspace
  digest, suite, runner, exit, timeout and evidence link. A saved report and
  a fresh sandbox run can print identical summaries. Only a unique completed
  `run_tests` receipt matching the requested suite and exit can prove that run.
  An exit is not independent acceptance. Missing, reused or competing IDs,
  a timeout, stale workspace or unstarted tool must not prove completion.
- Retain decision/start/finish/verdict events, corrections and costs. After a
  lost edit reply reconcile the actual workspace and journal before resuming;
  replaying a checkpoint must not repeat a committed edit. Reject conflicting
  duplicate events and stale verdicts. Preserve cancellations and outages
  without converting them into skill failures. Distinguish owner from observer.

## B3 / B5 / I6: use evidence in context, verification and routing

- Put suite, test-to-source links, affected coverage, relevant imports and
  receipt freshness in scoped task briefs. Ask what evidence the model needs;
  offer a bounded alternative when a requested tool cannot deliver it. Do not
  treat repeated reads or a different context selector as verified progress.
  Direct-import anchoring found the validator in both Qwen4 runs but accepted
  only 1/2 vs 2/2 for word overlap. Keep it experimental.
- Test the **claim-to-receipt** step separately from producer correctness.
  Retaining call IDs linked all 23 Kiro count-matching occurrences, but did not
  identify which claims cited actual execution. The frozen Qwen fallback
  resolved 0/6 reviewed Claude collisions. No wrong selection is not useful
  coverage by itself. Next: blind held-out prose with saved reports, alternate
  suites, identical summaries, competing runs and external acceptance. Report
  correct, confidently wrong and unresolved separately. Keep raw histories local.
- Run the B4 `test_bootstrap_b4_mr1_cli` canary with `OZAGIA_MR1_MANIFEST`
  pointing at the Rust `rust/noncore/route-policy/Cargo.toml`. The four-attempt
  replay credits only `resumed:review-2`. Require scope, revision and execution
  profile isolation, withdrawal on reopen and no historical inference of current
  price/availability. Never infer unmeasured skills. Port these vectors before
  replacing the Python compatibility route or giving a Rust writer authority.
  **Joined candidate result:** pass on `feat/ozma-bootstrap` at the B4 branch
  fixture via `OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml`
  and `PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_mr1_cli`
  run from the preserved B4 checkout (`/tmp/opencode/ozagia-bootstrap-b4`).
  The joined Rust evaluator now consumes MR0's attempt/observation projection;
  only the matching accepted verdict receives credit, reopened verdicts withdraw
  credit, corrections supersede them, and historical evidence supplies no route
  price or delivery time. This is a local cross-branch fixture canary, not a
  second Rust implementation of MR0 replay or evidence of live qualification.
- Follow the [reference build plan](2026-12-11_reference_build.md): run a
  medium multi-step change and unseen confirmation case in the same sandbox,
  pin verifier and workspace digests, preserve deadlines and failures, and
  separate planner, harness, environment, product and independent verdict.
  Record the sibling Ocelot glibc 2.43 vs host 2.39 incompatibility as an
  environment gap on the original run; recheck it before broad parity claims.

The session owners reported 149 focused intent checks and 67 native harness
checks. Re-run the applicable fixtures on the joined candidate; the totals
belong to different checkouts. Keep G2/G3/G4 and live approval gates intact.
