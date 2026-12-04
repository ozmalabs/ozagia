# Stage 3 v4 proposal review — revision required

Date: 2026-12-04. Reviewer: independent `gpt-6.1-sol` collaboration agent.
Reviewed proposal SHA-256:
`d990aca28c11b904b603d0757dbc5770a8237c06b9af13de0ecc64eb51b4f36c`.

**Recommendation: revise before approval.** The two candidate MIT physics
tasks are viable and the stated arithmetic is correct, but the proposal did
not yet prove that Phase 2 requires supplied continuation, or that final
worker inputs avoid answer/condition leakage. No files, canonical events, or
model attempts were created by the reviewer.

## Required revisions

1. Freeze exact Phase 1 and Phase 2 prompts, return cards, continuation bytes,
   worker-facing procedure, controller input construction, and scorer rubric.
   Audit each Phase 2 prompt alone for missing derivation data and identify
   the exact continuation fields that supply it. In particular, do not repeat
   the car's braking law or the elevator's motion profile in Phase 2.
2. Restrict Phase 1 prompts to the derivation checkpoint. Have an independent
   reviewer reject any Phase 1 answer that already includes a withheld Phase 2
   result. Freeze accepted Phase 1 output bytes unchanged for both arms.
3. Define dispatch success as transport/completion/input-integrity success,
   separately from scored correctness. Score Phase 1 before registering its
   dependent arms; never inspect correctness of the first Phase 2 arm to decide
   whether to dispatch its matched successor. Record terminal failure and a
   durable skipped-successor reason without retrying.
4. The controller supports expertise-first or baseline-first order. Randomize
   condition order across the two cases to counterbalance; randomize case order
   separately. Do not describe baseline-first as a controller requirement.
5. Four Phase 2 attempts are an upper bound under stop rules. At 4,096
   completion tokens and 600 seconds per attempt, the maxima for that phase
   are 16,384 completion tokens and 2,400 seconds of configured request time;
   Phase 1, preflight and review are excluded. Freeze Phase 1 model settings
   separately.
6. MIT OCW explicitly permits AI training/development with restrictions, but
   does not name inference-only evaluation. Treat inference permission as an
   interpretation of the general noncommercial reuse/adaptation terms.
   Record the noncommercial purpose and attribution; any redistributed
   adapted prompt must carry the applicable attribution/license and
   ShareAlike terms.
7. Prepare neutral worker inputs by allowlist and byte comparison. The shared
   system text, task, card, continuation, settings and session setup must be
   identical between conditions; the expertise procedure is the only
   difference. Keep proposal, expected answers, provenance and rubric outside
   worker inputs. Prepare blind scoring packets with the condition mapping
   withheld until scores are frozen. Acknowledge that response text may still
   reveal treatment.

The reviewer independently derived the car stop time `3 s`, car position
`28 m`, bicycle speed `15 m/s`, and elevator result `h=5aT²`, hence
`a=h/(5T²)`. The held-out search was appropriately limited to local artifacts
and the primary journal; it cannot prove absence from external sessions or
model training. The no-retry rule and preservation of v3 evidence are sound.

Sources checked: [MIT 8.01SC Problem Set 1](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/pages/week-1-kinematics/problem-set-1/),
[assignment PDF](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/96231b21bccffc0c17c7d98629a52eb2_MIT8_01F16_pset1_new.pdf),
[MIT OCW terms](https://ocw.mit.edu/pages/privacy-and-terms-of-use/),
and [CC BY-NC-SA 4.0 legal code](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode).

This review applies only to the proposal digest above. Any revised protocol
and exact worker artifacts require a fresh independent review before canonical
registration, activation, or dispatch.
