# Stage 3 v3 dispatch controller review

**PASS.** Independent Sol review by `/root/sol_review_v3`, recorded on
2026-12-04. The controller and canonical registrations match the frozen
protocol for the two Phase 2 pairs. This finding covers dispatch readiness
under the existing live model approval gate. [Preregistration](intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md)

## Paired inputs and run order

Both conditions receive the same case token, return card, frozen Phase 2
prompt, exact reviewed Phase 1 continuation, neutral system instruction and
model settings. The expertise condition appends the exact reviewed procedure
resolved from the running attempt's journal pin. The controller verifies its
version, scope, definition and content digest. The text session receives no
canonical record identifiers, reviewer details, rubric, source solution or tool
schema. [Worker procedure](intent_to_outcomes_resume_expertise_v3.txt) · [Task fit review](intent_to_outcomes_resume_expertise_v3_sol_review.json)

The controller rejects stale work, a changed card or mismatched source review
and continuation. The second arm requires the first arm's single successful
attempt on its current revision and verifies that attempt's input and output
evidence against the frozen protocol. An existing attempt or a duplicate
canonical start prevents another completion request.

## Transport and activation

Phase 2 pins the `qwen3.8-27b` alias and the exact loopback base URL
`http://127.0.0.1:18020/v1` with a 600 second timeout, 8,192 output tokens and
temperature zero. The controller uses `NativeDriver.preflight(local_only=True)`
for the model list request and disables proxies on the single text completion.
Both study requests refuse redirects and bypass ambient proxies. The general
native driver keeps its default preflight behavior. Dispatch requires `--live`
and `OZAGIA_EVAL_LIVE=1`.

Activation validates the exact Sol review and rejects the reviewer as
activator. It reuses the Sol evidence and appends a distinct activation event.
At journal cursor 104, each expertise definition had one task fit review by
`agent-reviewer:/root/sol_review_v3` and a separate activation by
`agent-activator:/root/stage3_treatment`.

| Pair | Frozen run order | Accepted Phase 1 review | v3 definition | Sol task fit review | Activation |
| --- | --- | --- | --- | --- | --- |
| A, angular kinematics | Expertise then baseline | `or-00000077-f5659072eec4` | `or-00000090-b1e497680c11` | `or-00000091-8f03346943d0` | `or-00000103-0766188bc7dd` |
| B, cart and pendulum | Baseline then expertise | `or-00000078-b65bb5854ab7` | `or-00000100-5ca5d0b290fe` | `or-00000101-e9edd1b5f16d` | `or-00000104-f022ef77f803` |

The four v3 work items were current and queued at cursor 104. The four prior
v2 work items were stale. No Phase 2 attempt existed at that cursor. The
preregistration SHA-256 is
`fb0fb4d7850045a7cd870a9aa719087eb0b22b2348e43e39f581816fd9a0e827`.

## Verification and scope

The initial combined offline suites passed 116 tests. After the final
transport change, 18 focused tests passed across `tests/test_eval_resumption.py`
and `tests/test_eval_agent.py` with `-k 'resumption or paired or native'`. Scoped
Ruff and `git diff --check` passed. The tests use fake drivers or loopback test
servers. The reviewer inspected the primary journal read only, recorded no
activation or other journal change, and dispatched no model request. Any study
outcomes, timings, or costs must come from separate approved live runs.
