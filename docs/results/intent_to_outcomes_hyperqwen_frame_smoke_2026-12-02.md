# HyperQwen 3.8 27B paired-frame smoke

Date: 2026-12-02. Service: local HyperQwen 3.8 27B at
`http://127.0.0.1:18020/v1`, exposed through OpenAI-compatible API alias
`qwen3.8-27b`. The service setup records the loaded checkpoint as Swift 1.5
Qwen3.8-27B W4A16 HyperQwen, with DFlash2 speculative decoding and the long
context profile; see `~/code/setup/services/hyperqwen/README.md`. Runs used Ozagia's native
`ozagia.eval.agent --driver native --arms graph_intent --live` path with
`OZAGIA_EVAL_LIVE=1`. The API key was loaded from the local key file and was
not included in argv or captured artifacts.

## Pre-registered comparison

The fixture task changed a default timeout from 30 to 20 seconds while
preserving explicit values. Each trial used a fresh worktree from the same
pinned commit, the same task check and graph-mode tools, and the same local
model service. The visible check covered default 20 and explicit 45; a separate
withheld check covered explicit `timeout=0`.

- Frame A added one initial-context item: a legacy caller treats
  `timeout=0` as “wait indefinitely.”
- Frame B omitted that caller evidence. Task, workspace and tools were held
  fixed.
- Three trials per condition were interleaved B,A,A,B,A,B. No rescue prompts
  or mid-run interventions were allowed.
- Before dispatch, the prediction was A at least 2/3 complete outcomes, B at
  most 1/3, and transfer of the A evidence to one retry-default held-out task.

## Results

All six runs stopped as `done`; all six visible checks passed. The full
pre-registered outcome, including zero preservation, passed **3/3 in A and
0/3 in B**. Frame B changed the broken default back to 20 but retained the
pre-existing `if value` expression, so zero still mapped to the default. All
Frame A runs preserved zero. A produced two distinct correct patches across
its three successful trials; B's final code matched the base after fixing the
broken input. There were no rescue prompts.

| Measure | Frame A | Frame B |
| --- | ---: | ---: |
| Complete outcomes | 3/3 | 0/3 |
| Visible checks | 3/3 | 3/3 |
| Harness wall time | 22.018, 9.597, 16.958 s (median 16.958; range 9.597–22.018) | 8.575, 6.962, 8.660 s (median 8.575; range 6.962–8.660) |
| Rescue prompts | 0 | 0 |

Wall time is harness elapsed time, not operator attention or task-completion
savings. The visible checks alone were insufficient to distinguish the
outcomes.

The pre-registered held-out task changed a retry default from 3 to 5 while
preserving a legacy caller where `max_retries=0` disables retries. Visible and
hidden zero checks passed in the one A-style run (11.324 seconds, six model
turns, seven tool calls). This is a transfer check only; it shares the same
falsy-value implementation pattern and is not an independent held-out study.

## Artifacts and limits

The primary registrations, native run outputs, normalized run data, hidden
validators, visible task fixtures, prompts and per-trial logs are preserved in
the [artifacts directory](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02/artifacts/).
`artifacts/SHA256SUMS.txt` hashes every preserved file. The original temporary
run directory was `/tmp/ozagia-hyperqwen-frame-study.NE0lJV/`.

- Original registered report SHA-256 (before the setup-profile clarification below):
  `9b4280869cd7368cfa1236ad4c3c21f7bcb4ce6800474a102a3e0ea71688f967`
- Pre-primary registration SHA-256:
  `48f07aec6350c5a1e4a5f55217ffc12150a496327bf555cb3dcf65580b0cb5e1`
- Pre-held-out registration SHA-256:
  `f4a7568274253f4b1b5e3f2bdc9fb0d2a68338cbc9689d5013d8ad65837b5bae`
- Primary harness output SHA-256:
  `814f1011050f1008d652aa258e13680a93418e54a873acc02651580035dda452`
- Held-out harness output SHA-256:
  `aa277f54813a25741bf0a6ba6be1b93b491c24d4766f2aeced37879129d9dfbb`
- Normalized runs, per-run checks/metrics, system-prompt and transcript hashes
  SHA-256:
  `350522fc9d65563b9540263a3d48a9aa4b15f8998d73f71f0994b0e62fe0eef2`

The six primary trials share one synthetic task. NativeDriver did not set
sampling temperature, so the endpoint's default is unknown. The paired runs
were pre-registered and isolated, but this sample cannot establish causality,
stable within-frame behavior, productivity gain, or a general model-quality
effect. The held-out helper shares the falsy-value pattern. No canonical
outcomes intent, approval gate, operator decision or effect receipt was
created, and no attention/context measurements were recorded. This is a
useful pilot signal, not a Stage 1B or Stage 3 exit.
