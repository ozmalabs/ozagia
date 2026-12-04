# Stage 3 paired resumption pilot — common Phase 1 calls

Date: 2026-12-03. Model: local HyperQwen 3.8 27B over the loopback OpenAI API,
reported alias `qwen3.8-27b`. All three requests used the guarded NativeDriver
`run_text` factory path with `OZAGIA_EVAL_LIVE=1`; every request was stateless
and had no tool schemas. API credentials were read from the
local private key file and are not included in argv or artifacts.

The two Phase 1 tasks were selected from frozen MIT OCW paraphrases with
independent Sol model-agent review of prompts and expected-result rubrics.
The primary outcomes journal is the only workflow store. Attempts, failure or
output evidence, and content-addressed continuation bytes are in the primary
`.ozagia/outcomes` journal/artifact directory. Dollar cost is unknown; the
local endpoint returned no cost field. Wall time and token counts are model
reported/session measured values, not operator attention.

| Case | Attempt | Outcome | Tokens in/out | Model wall | Output digest |
| --- | --- | --- | --- | --- | --- |
| Angular, first call | `attempt-c9c1746818cf011f` | Failed: empty final text after reaching 4,096 output tokens; retained failure transcript and summary in canonical evidence | 220 / 4,096 | 26.731 s | no task answer |
| Angular, retry | `attempt-25b7e605f2dcf218` | Session complete; output contains integrated angular-velocity and position formulas, signed arc expression, true-distance integral, and parameter/unit table | 220 / 8,190 | 49.487 s | `de1153497ffce27d358ffbdc2ca6fb0bcc4c317d7e1028dc08a0870ea6c9a5c7` |
| Cart and pendulum | `attempt-32f290993a724c4f` | Session complete; output derives center-of-mass kinematics, rod/cart kinetic energy, coupling sign, and spring/gravitational potential | 168 / 6,504 | 43.012 s | `e704c0a135ff28ae4380202cfd5daa57506e83d4efd6cd48624eb48436f76b8f` |

The candidate output paths and journal evidence refs are registered in
[`paired preregistration`](../intent_to_outcomes_stage3_paired_preregistration_2026-12-03.md).
Independent review agents pass both successful outputs against their frozen
rubrics. Human inspection and local TTY digest confirmation are still required
before Phase 2 can run; these agent reviews do not record operator acceptance.
No expertise is active. No Phase 2 arm, expertise effect, verified task
outcome, operator-attention observation, or productivity claim is recorded.

Per-session tool logs and summaries in this directory have SHA-256 digests in
`SHA256SUMS.txt`. They contain the frozen task prompts and model responses and
should remain internal under the MIT OCW attribution, noncommercial and
share-alike terms described by the candidate cards.
