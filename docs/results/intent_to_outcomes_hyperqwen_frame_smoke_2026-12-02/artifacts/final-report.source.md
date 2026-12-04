# HyperQwen 3.8 27B paired-frame smoke

Date: 2026-12-02. Service: local `qwen3.8-27b` at `http://127.0.0.1:18020/v1`.
Runs used Ozagia's `eval.agent` native driver with `--live`, `OZAGIA_EVAL_LIVE=1`, `--arms graph_intent`, and the local API-key file. The key itself was not written to argv or artifacts.

## Pre-registered comparison

The fixture task was to change a default timeout from 30 to 20 seconds while preserving explicit settings. Every trial used a fresh worktree from the same pinned commit, same task check, same graph-mode tools and same local model. The visible test covered default 20 and explicit 45. A separate withheld check covered explicit `timeout=0`.

- Frame A supplied one extra piece of initial context: a missing legacy caller treats `timeout=0` as “wait indefinitely.”
- Frame B omitted that caller evidence. The task and workspace were otherwise identical.
- Three trials per condition were interleaved B,A,A,B,A,B. There were no rescue prompts or mid-run interventions.
- Before calls, the prediction was A at least 2/3 complete outcomes, B at most 1/3, and the A-style evidence would transfer to one held-out retry-default task.

## Observed results

All six runs stopped as `done`; all six visible checks passed. The hidden outcome criterion (including zero preservation) passed **3/3 in A and 0/3 in B**. The three B runs changed the broken default back to 20 but kept the pre-existing `if value` expression, so zero still mapped to the default. Every A run changed that expression to preserve zero. A produced two distinct correct patches across its three successful trials; B's final code matched the base after fixing the break.

A trial wall times were 22.018, 9.597 and 16.958 seconds (median 16.958; range 9.597–22.018); B times were 8.575, 6.962 and 8.660 seconds (median 8.575; range 6.962–8.660). These are harness wall times, not operator attention or task-completion savings. No rescue steering was needed.

The pre-registered held-out task changed a retry default from 3 to 5 with a legacy caller fact that `max_retries=0` disables retries. Its visible tests and hidden zero check both passed in one A-style run (11.324 seconds, six model turns, seven tool calls). This is a small transfer check, not an adequately powered held-out study; the helper shares the same falsy-value implementation pattern.

## Artifacts and hashes

All files are under `/tmp/ozagia-hyperqwen-frame-study.NE0lJV/`.

- Pre-primary registration: `registration.json`, SHA-256 `48f07aec6350c5a1e4a5f55217ffc12150a496327bf555cb3dcf65580b0cb5e1`.
- Pre-held-out registration including primary results and held-out fixture hashes: `registration-before-heldout.json`, SHA-256 `f4a7568274253f4b1b5e3f2bdc9fb0d2a68338cbc9689d5013d8ad65837b5bae`.
- Primary harness output: `main-run.json`, SHA-256 `814f1011050f1008d652aa258e13680a93418e54a873acc02651580035dda452`.
- Held-out harness output: `holdout-run.json`, SHA-256 `aa277f54813a25741bf0a6ba6be1b93b491c24d4766f2aeced37879129d9dfbb`.
- Normalized per-run checks, metrics, system-prompt hashes and transcript hashes: `final-runs.json`, SHA-256 `350522fc9d65563b9540263a3d48a9aa4b15f8998d73f71f0994b0e62fe0eef2`.
- Raw per-run logs are in `main-run/logs/` and `holdout-run/logs/`; the model key was not present in the captured outputs.

The main fixture commit is `8688e110d39f159cc1797869e9f28c41c37da53c` (recorded hash in registration: `8688e110d39f159cc1797869e9f28c41c37da53c`; see Git for exact commit). Each run also records a per-worktree generated system-prompt hash. NativeDriver does not set sampling temperature, so the endpoint's default is unknown; the same request configuration applied in both arms.

## What this supports

This is a useful initial empirical signal that supplying the missing caller evidence changed HyperQwen's handling of an edge case under the same graph-mode harness. It also shows why visible green tests alone are insufficient: all six harness checks passed while the pre-registered outcome criterion separated the conditions.

It does not establish causality, stable within-frame behavior, productivity gain, a real Ozagia-managed outcome, a canonical outcomes journal/gate/operator decision, or the first-three-real-outcomes criteria. The sample is six primary runs on one synthetic task, the endpoint's sampling default is hidden, and no operator attention/context measures were recorded. It must remain a pilot artifact, not a Stage 1B or Stage 3 exit claim.
