# Stage 3 resumption protocol v3 — current execution status (2026-12-04)

The v3 protocol remains frozen at preregistration SHA-256
`fb0fb4d7850045a7cd870a9aa719087eb0b22b2348e43e39f581816fd9a0e827`.
The exact worker procedure is SHA-256
`d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590`.
The preregistration's `Status` line is a freeze-time snapshot: it records that
canonical work registration and dispatch review were pending when the protocol
was frozen. Its bytes and hash remain unchanged. This report and the
[partial execution record](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md)
record post-freeze registration, activation, and live execution.

The independent Sol task-fit and dispatch-controller reviews passed before
live execution. The durable dispatch review is
[`intent_to_outcomes_stage3_v3_dispatch_review_2026-12-04.md`](intent_to_outcomes_stage3_v3_dispatch_review_2026-12-04.md),
SHA-256 `d0bf1490285e1427186ac1385bdbcf5a728a824eb6a4d3731c04774647536fa0`.
It reviews dispatch safety, not Phase 2 outcome quality or human approval.

## Canonical execution state

The previous v2 Phase 2 work is stale. Four v3 work items are registered on
the current arm revisions. Agent `stage3_treatment` activated the exact v3
definitions after verifying the recorded Sol review:

| Case | Activation event | Current expertise revision |
| --- | --- | --- |
| Angular | `or-00000103-0766188bc7dd` | `80d099385ae30bc2c3c6924b9892d0149e86da776ccb7fd0f709c7e158957038` |
| Cart and pendulum | `or-00000104-f022ef77f803` | `894124dfecc552841d5f62427a07eb180d96dcc5bd7a23e978c3ade96899459a` |

In frozen order, pair A angular expertise and baseline both succeeded; their
outputs are recorded as `or-00000112-85bb3ad9944e` and
`or-00000116-65bd4a121a5a`. Pair B cart baseline failed with no final text at
the 8,192-token cap; failure evidence is `or-00000120-2212484849b1`. Pair B
cart expertise remains queued with no attempt. The first endpoint preflight
failure before the model service was made available is preserved as
`or-00000105-ba1cd10b3cba`. An earlier partial-run snapshot is recorded as
`or-00000122-cd73fce2a99f`; this report updates its service-health status.

The preregistered paired analysis remains incomplete: Pair B failed before its
expertise arm, so no matched two-case result exists. A separately labeled,
one-case exploratory review later scored Pair A against the frozen
requested-interval rubric. Both responses pass all criteria for the requested
0–4 s interval. Both omit the general all-time speed-integral/post-reversal
branch, which the frozen rubric did not require for this interval. Pair A
labels are unsealed as X=baseline and Y=expertise. The scorer found no direct
treatment identity disclosure, but treatment may be inferable from wording;
condition-blindness is not claimed. The review found no evidence of actual
saved-state use. These scores do not establish an expertise effect or complete
the two-case result. Pair B remains excluded and unscored; v3 is non-retryable
after the failed baseline. No human review, operator-attention measurement,
correction-effort measurement, or local cost claim is included. See the
[exploratory score JSON](intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json),
SHA-256 `cdd7c006020569a9afdf2018bfdbb0c882e7d0de83498f1492e132666969b07d`,
and canonical outcome-review events `or-00000127-4d82d121a407` and
`or-00000128-4e9344c8f320`.

## Endpoint and service state

The first direct local preflight found HyperQwen restarting because only
20.36/23.56 GiB was available against the documented 21.91-GiB requirement.
After authorization, only the two conflicting SillyTavern GPU services were
stopped. The documented HyperQwen configuration started without overrides,
and the guarded direct, no-proxy `GET /v1/models` preflight passed for the
`qwen3.8-27b` alias before the three attempts above. HyperQwen was stopped
after the cart baseline failure.

KoboldCpp was restarted and Podman reports it healthy. Chatterbox was restarted
and is running; Podman's health state remains `starting`, but a later
read-only request from inside the container to its documented
`http://127.0.0.1:8808/health` endpoint returned HTTP 200. No further restart
was made. No other service was stopped.

The original preflight-only status artifact remains available by its recorded
hash in the canonical artifact store. This file is the current status and does
not erase that earlier event or its failure context.

The post-run [read-only policy audit](intent_to_outcomes_stage3_v3_policy_audit_2026-12-04.md)
records why v3 cannot continue after the cart baseline failure. Pair A's
separate exploratory scores do not alter that preregistered stopping boundary.
