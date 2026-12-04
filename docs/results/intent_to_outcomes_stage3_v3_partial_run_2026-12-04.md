# Stage 3 resumption protocol v3 — partial execution record (2026-12-04)

The frozen protocol is preregistration SHA-256
`fb0fb4d7850045a7cd870a9aa719087eb0b22b2348e43e39f581816fd9a0e827`.
The worker procedure remains SHA-256
`d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590`.
The independent Sol dispatch-controller review passed before execution; it
reviewed dispatch controls, not these outcomes. The exact run order, inputs and
local settings are in the [v3 preregistration](intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md).
The preregistration's `Status` line is a freeze-time snapshot: it records that
canonical work registration and dispatch review were pending at that point.
The exact frozen bytes and SHA-256 are unchanged; post-freeze registration,
activation and execution are recorded in this and the linked journal evidence.

## Canonical attempts and artifacts

All Phase 2 requests used local `qwen3.8-27b` at
`http://127.0.0.1:18020/v1`, direct loopback preflight, tools off, temperature
0, timeout 600 seconds and the preregistered 8,192-token output cap. `cost_usd`
was null in the local response; cost is unknown. The shared Phase 1 continuation
digest and per-case return card digest match across each started pair.

| Frozen order | Arm | Attempt / outcome evidence | Output and observed usage |
| --- | --- | --- | --- |
| 1 | Pair A angular expertise | `attempt-1094f6ca466680e6` / `or-00000112-85bb3ad9944e` | Succeeded; output SHA-256 `5eda2010226204a66ef18f6e9544610c829107e2c63806381ef9fb0fc47eb8bc`; 1,559 input / 3,860 output tokens; model wall 19.627 s; cost unknown. |
| 2 | Pair A angular baseline | `attempt-cc6d00a39b226247` / `or-00000116-65bd4a121a5a` | Succeeded; output SHA-256 `606dae31b6cb84c2ab514a7c07aab582199f604cb768dff125661f19443db77c`; 1,215 input / 3,062 output tokens; model wall 15.721 s; cost unknown. |
| 3 | Pair B cart baseline | `attempt-f04d724d558ac96d` / failure evidence `or-00000120-2212484849b1` | Failed. The session returned no nonempty final text after 8,192 output tokens; 1,040 input tokens; model wall 44.829 s; cost unknown. The failure summary says `text session response has no nonempty text`. |
| 4 | Pair B cart expertise | Not dispatched | Its work remains queued; there is no attempt or output. |

The two successful outputs and the failed session transcript/summary are
preserved in the primary journal's content-addressed artifact store. Readable
driver logs for each started arm are under
[`intent_to_outcomes_stage3_paired_2026-12-03/phase2-v3/`](intent_to_outcomes_stage3_paired_2026-12-03/phase2-v3/).
The failed arm's transcript digest is
`e70ada03751cf80be21eaca721a56915677b3f3a5055cc9c2f94a79986ffef92`; its
summary digest is
`bd29172053f815b20ae9d36cfa8810ac431d7db928bd63a015543d315abeda45`.
The CLI failure text is retained in
[`cart-baseline.dispatch.stderr.txt`](intent_to_outcomes_stage3_paired_2026-12-03/phase2-v3/cart-baseline.dispatch.stderr.txt).

## Interpretation boundary

No retry, rescue prompt or substitution was made. The remaining expertise arm
was not dispatched. The [read-only policy audit](intent_to_outcomes_stage3_v3_policy_audit_2026-12-04.md)
concludes v3 cannot be retried after the cart baseline failure because the
controller requires a successful predecessor. A new complete comparison
requires a new preregistration version and new work IDs.

## Pair A exploratory score, separate from the frozen paired protocol

After the packet and addendum were registered, independent agent
`/root/pair_a_blind_scorer` scored the two Pair A responses separately against
the exact frozen requested-interval rubric. The review JSON is
[`intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json`](intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json),
SHA-256 `cdd7c006020569a9afdf2018bfdbb0c882e7d0de83498f1492e132666969b07d`.
Its separate canonical outcome-review records are baseline
`or-00000127-4d82d121a407` and expertise `or-00000128-4e9344c8f320`.

Both responses pass every frozen requested-interval criterion: integrated
angular velocity and position, distance on the requested interval, values at
4.00 s, substitutions and units, and the radius/arc relation. Both responses
omit the general all-time speed-integral and post-reversal branch; the frozen
rubric only requires distance on 0–4 s, where forward motion makes the signed
polynomial equal traveled distance. This is not a failure against the frozen
requested-interval rubric. The packet labels are now unsealed: X is baseline
and Y is expertise. The scorer found no direct treatment identity disclosure;
the response wording may be suggestive, so this was procedural label separation,
not guaranteed condition-blind scoring. The review found no evidence that
either response actually used saved state. These single-case scores establish
no expertise effect and do not complete the two-case result. Pair B remains
excluded and unscored. No cost, human review, or operator-attention measure is
claimed.

The [pre-score exploratory addendum](intent_to_outcomes_stage3_pair_a_exploratory_addendum_2026-12-04.md)
and neutral-label packet are content-addressed and recorded before evaluator
handoff. The replacement ZIP SHA-256 is
`b1fd829b013d43ad7254e16de831eee3f8e70132a9ad34aa85581bf860eebe5e`.

No human review, operator-attention measure, correction/rescue measure or
local compute cost was collected. These remain unknown. The v3 definitions
stay activated and all records remain in the single primary journal. HyperQwen
was stopped after the failed run. KoboldCpp was restarted and its health is
`healthy`. Chatterbox was restarted and is running, but health remained
`starting` in Podman after restart. A later direct read-only request to its
documented `http://127.0.0.1:8808/health` endpoint, made inside the running
container, returned HTTP 200. No further restart was made; the health endpoint
responds even though Podman's container-health state has not advanced.
