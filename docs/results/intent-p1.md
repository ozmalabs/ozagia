# P1 · Read-only human backlog projection

**Scope:** an offline presentation projection over the existing project workspace and canonical outcome journal. Verified using the P0 synthetic fixture shape and disposable `tmp_path` journals. No model calls, dispatch, writes to target projects, new endpoint, or board-owned state.

## Integration API

Use `ozagia.core.project_backlog.project_backlog(projects, *, project_id=None, group_by="state", state=None, kind=None, query=None)`. `projects` contains the same `ProjectRegistration` values accepted by `core.outcomes.project_workspace.project_workspace`. The return value has schema `ozagia.project_backlog.v1`, `read_only: true`, per-project groups, and counts. `group_by` accepts `state` or `kind`; filters and query matching are presentation-only. Work identity, intent revision and revision hash come directly from the shared projection. Journal/project visibility continues to be governed by `project_workspace`; callers must supply only registrations authorized for their principal (this API itself does not add principal authorization).

## What is represented

Only current-revision work linked to the selected project is projected. Existing canonical fields include work and intent IDs, revision hash, title, kind, state, description, dependencies and dependency readiness. No assignee, human blocker, priority or generic review status is synthesized. Worker attempts are intentionally not treated as human assignment. Empty groups/filtered results are valid; this is a work-item backlog, not a claim that all project work has been enumerated.

Filtering does not write to the journal or alter identity. The projection derives from the same `project_workspace` shared-work source used for project status; this implementation does not add a separate conversational or terminal endpoint, so cross-surface parity still requires integration-level verification.

## Verification and gaps

- `tests/test_intent_p1.py`: **2 passed** using `.venv/bin/python -m pytest -q tests/test_intent_p1.py`.
- Ruff: `.venv/bin/ruff check src/ozagia/core/project_backlog.py tests/test_intent_p1.py` passed.
- Tests verify journal bytes unchanged, stable canonical IDs/revision, filtering, and absence of invented human fields.
- Not implemented: human assignment, priority, blocker records, generic human review, writer operations, authorization logic beyond consuming the existing authorized project registration boundary, or cross-view parity. P0 acceptance workflow remains incomplete. Snapshot consistency and truncation details are available from the underlying project workspace projection, but callers must surface those warnings in a full UI.
