# P0 · Human-only project operations inventory

**Scope:** offline source/contract trace plus tests using a disposable `tmp_path` project. No live services, model calls, worker dispatch, or edits outside this result, fixture and test.

## Existing operation map (observed)

| Need | Existing contract | Actual meaning / boundary |
|---|---|---|
| Create/select work | `POST /api/intent/create`, `POST /api/project-link`, `POST /api/work/add`; `GET /api/projects` and revision/history endpoints | Intent, active project link and work item are journal-backed. Work add is revision- and link-scoped, idempotent, and contributor-authorized on signed routes. |
| Assign to a person | **Missing** | No human assignee field/operation found. `POST /api/work/queue-attempt` records `worker_ref` and `assignment_ref`; it is not a human assignment substitute and may lead into execution. |
| Record blocker | **Missing as a distinct operation** | Dependency edges and work lifecycle/attempt outcomes exist, but do not encode the requested human blocker semantics. Do not synthesize blocker state from text or a model. |
| Reprioritize | **Missing** | Work-add schema has no priority; no priority mutation route was found. |
| Attach evidence | `POST /api/evidence/record` | Journal-backed claim with revision, refs, freshness and provenance; local-console write requires operator TTY confirmation. Validation evidence is recorded by the validator, not user-asserted through this endpoint. |
| Complete review | `POST /api/approval/request` then `POST /api/decision/record` | Gate approval concerns a specific action/effect, with evidence and revision binding. Decision route requires approver authority for signed users; local path requires exact TTY confirmation. This is not a generic task-review status. |
| Finish or stop work | `/api/work/start`, `/api/work/finish`, `/api/work/cancel`, `/api/work/interrupt` | Lifecycle transitions are journal operations with project-scope/revision checks. Start/queue are execution-adjacent; the tested human-only path must not invoke them. |

Project reads include `/api/projects`, `/api/intent/revision-detail`, `/api/project/intent-events`, and `/api/project/return-to-work`; these expose projections/history, not a separate board database. The fixture records actual paths and explicitly labels missing capabilities rather than inferring them.

## Disposable verification

`tests/test_intent_p0.py` builds an intent, project link and queued work record directly in a temporary project journal. It checks stable canonical identity, no attempts/dispatch, absence of assignee and priority fields, and read-only snapshot behavior. It does not claim to exercise each HTTP authorization/error path; focused existing coverage is in `tests/test_console_project_workflow.py` (auth/origin, idempotency, scoping, stale revisions, evidence confirmation and gate TTY confirmation).

## P1 backlog / gaps

1. Define a durable human assignee identity, authorization and assignment history; keep it distinct from worker assignment.
2. Define priority vocabulary, ownership, revision fencing and a mutation operation.
3. Define blocker records (who/what/when, resolution and evidence) separately from dependency edges and attempt outcomes.
4. Define generic human review requests/outcomes if desired; do not overload effect approval gates.
5. Add authorized, filtered read-only backlog projection from canonical journal state; verify identical IDs/revisions across board, conversation and terminal, including incomplete coverage and access filtering.
6. Add stale concurrent mutation/retry tests and ensure presentation-only navigation/sort/filter causes zero journal writes and zero inference calls.

Until these owner contracts exist, the requested acceptance workflow (assign person, record blocker, reprioritize, attach evidence, complete review across views) is only partially representable. P0 makes no production changes and does not claim acceptance.
