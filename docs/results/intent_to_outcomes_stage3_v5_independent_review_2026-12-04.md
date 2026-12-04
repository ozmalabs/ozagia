# Stage 3 v5 independent readiness review

**2026-12-04 · Revision required before preregistration.** The CASE_B correction preserves the task and rubric criteria. The current tree contains a proposal and working completion diagnostics. The v5 package and executable preregistration path are still missing. [v5 proposal](intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md)

## Findings

1. **Align the output requirements.** The v4 worker prompt requested plateau velocity and interval. The reply gave `aT` over `[T,5T]`, which entails a duration of `5T−T=4T`. The independent review applied the frozen rubric's separate duration field. Preserve its canonical rejection and skips. The prompt and rubric mismatch makes CASE_B inconclusive as evidence of a model error. In v5, ask for `PLATEAU (state its velocity, time interval, and duration as three explicit fields)`. Retain the rubric values `aT`, `[T,5T]`, and `4T`. Require all three fields to appear explicitly in `PLATEAU`. Equivalent notation is allowed. Refresh the rubric's prompt digest and every dependent package pin. [v4 run](intent_to_outcomes_stage3_v4_local_run_2026-12-04.md) · [v4 prompt](intent_to_outcomes_stage3_v4/case-b-phase1-prompt.txt) · [v4 rubric](intent_to_outcomes_stage3_v4/case-b-phase1-rubric.json)
2. **Freeze and enforce the proposed output allowance.** A uniform 8,192 completion-token cap gives the six-call study a 49,152-token maximum. It keeps the two Phase 2 conditions comparable and covers the 3,062–3,860 output tokens observed in two successful v3 calls. A separate v3 call returned no text at 8,192, so the additional allowance cannot guarantee a returned answer. CASE_A's v4 failure reported 2,048 output tokens and no text. Its finish reason remains unknown. Keep cost marked unmetered unless the new run records a defensible cost estimate. [v3 run](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md) · [v4 run](intent_to_outcomes_stage3_v4_local_run_2026-12-04.md)
3. **The native diagnostic increment passed review.** The transport reduces the provider's finish reason to the allowed values before logging it, including when answer extraction fails. The driver passes the value through, and the resumption controller includes it in attempt evidence. The new field contains a finite status or null. The focused transport tests cover length termination and unexpected provider values. The controller tests cover the existing lifecycle with simulated transport.
4. **The controller supports v4 only.** The current CLI exposes v4 preparation, commit, and dispatch. Store and replay validation require protocol 4 and the pinned v4 package, while request construction and dispatch use the v4 2,048-token cap. Start v5 through a versioned, hash-pinned configuration that preserves v4 replay. Verify the exact outgoing v5 body and total allowance, and exercise registration, review, runtime binding, both arm orders, terminal skips, no retry, scoring embargo, and rejection of generic attempts that bypass the study claim. Review the exact v5 package and current task fit before committing fresh work IDs and randomization in the canonical store. Any later live run remains subject to the existing approval and dispatch gates. [controller](../../src/ozagia/eval/resumption.py) · [journal store](../../src/ozagia/core/outcomes/store.py) · [v4 pins and replay](../../src/ozagia/core/outcomes/study_protocol_v4.py)

## Verified snapshot

All 29 v4 manifest entries passed checksum verification. Native text tests passed 11 of 11 against local fixtures, and the v4 resumption suite passed 60 of 60. Scoped Ruff and `git diff --check` passed. This review did not request a HyperQwen completion or change the canonical journal.

| Artifact | SHA-256 |
|---|---|
| v5 revision proposal | `450cd9699df67b2091ee40c34c4360350a77994e13cfa4741b579c9ca11a842f` |
| v4 package manifest | `7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80` |
| v4 CASE_B Phase 1 prompt | `cfee27f0e13c9eac1b88f5b2bbc592626509b4c250b5a8eb5a1d326c4e929291` |
| v4 CASE_B Phase 1 rubric | `5742efed5f9ffbad3e7dda8a3dce6c9e99ff5ecd2ef88ef6bfa47f5a6e28a452` |
| `src/ozagia/harness/native.py` | `4dd87a3a5c2a4a8721b7f7e8b49ef9f5637485c9efd1fb80c89c19795066d261` |
| `src/ozagia/eval/agent.py` | `465aa88a58f2bb81bc7d5f74fdf5fc99ed93e50e53309e88031f100bbdc1ace0` |
| `src/ozagia/eval/resumption.py` | `d2979e0d53b2984fe807604f2fdb92bdf31425a270bcecb7a7f81de002c4f3a6` |
| `src/ozagia/core/outcomes/study_protocol_v4.py` | `5a2d58ec51feadc16b143c46fb1aa6d20638cf33852efd34e1f1cf13ad663db2` |
| `tests/test_eval_agent.py` | `9f74e6d61e2cf0636fe1d98997ed5695da2f638b754e72e98e0fb8514cf7fad4` |
| `tests/test_eval_resumption.py` | `d62f0c07493aa629c005a38ae4838346c091c3e382fdf102f10ac226048156e5` |
