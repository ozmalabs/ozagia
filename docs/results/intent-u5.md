# U5 · Offline workflow expansion

**Status: offline projections and refusal tests only. U4 release is blocked; this does not qualify or promote a workflow.** No production route, writer, deployment, model call, network access, or settings change was added.

## Delivered

`src/ozagia/intent_workflows.py` composes actual contracts rather than synthesizing parallel state:

- `project_status` wraps P1 `core.project_backlog.project_backlog`, retaining current linked canonical work, P2 human fields, and the existing caller-supplied authorized-registration boundary.
- `question_route` calls A2 `resolve_shadow` with an effective policy, frozen catalog, and optional evidence. Evidence reuse predicts zero calls; a route candidate is only a recommendation, not dispatch permission.
- `project_history` exposes P2's current-revision canonical human work history.
- `refuse_effect` explicitly refuses unsupported effects and reports zero effects. P2 change kinds are also refused at this generic projection layer because it does not supply owner authorization or reviewed confirmation.

U3 shared host view adapters remain static/read-only. This module does not connect their Leptos presentation to project operations or claim cross-host application-contract parity.

## Tests and boundaries

`tests/test_intent_u5.py` covers canonical project status identity and absent fields, unchanged journal bytes, empty shared event history, fresh evidence reuse, verified local candidate selection, zero-call evidence reuse, and refusal of complete/approve/dispatch/cancel/withdraw/assignment and unknown workflow requests. Assertions distinguish route recommendation from an effect.

Not delivered: needs-you queue, report/graph/research projections, conversation/goal/new-run/follow-up, live run streams or cancellation, setup/settings/inference/mesh management, human review completion, lifecycle completion, authorization, browser confirmation, recovery, or packaged-host parity. These remain inventory items for later workflow qualification; refusal is not coverage.

## Verification

`.venv/bin/python -m pytest -q tests/test_intent_u5.py` — **9 passed**. `.venv/bin/ruff check src/ozagia/intent_workflows.py tests/test_intent_u5.py` — passed. These are local offline evidence only. U4's independent qualification, packaging and rollback gate remains blocked, so U5 cannot establish release readiness, production parity, safe promotion, or A5 ranking evidence. A5 must remain blocked on U4/U5 release gates and needs frozen ranking baselines plus preregistered quality/cost tolerances before any adaptive evaluation.
