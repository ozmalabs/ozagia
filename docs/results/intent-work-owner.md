# Reviewed project-owner work changes

`ozagia.project_work_owner` provides an in-process owner integration:

- `preview_project_work_change(owner_root, project_id, principal=(issuer, subject), intent_id, work_id, operation, value, assignee=None)` returns a typed proposal plus a content-hash approval token. The actor needs contributor access. Assignments require `assignee=(issuer, subject)` with at least viewer access and `value` matching `oidc:subject@issuer` exactly.
- `approve_project_work_change(owner_root, project_id, principal, preview, approval_token, idempotency_key)` requires the same named OIDC principal, rechecks active project registration, actor and assignee access, and project/work/link scope, then appends the canonical human work event.

The operation set is assignment, priority, blocker and evidence reference. It does not expose review or lifecycle transitions. There is no HTTP route or new grant mechanism. Authorization uses the owner-local project registry and existing `core.access` principal grants.

The preview binds the observed journal cursor as well as the intent revision. The append accepts a precondition callback executed after acquiring its writer lock and replaying current state; the owner path checks that cursor, revision, and work identity atomically. Thus any intervening journal edit, including a project-work edit at the same revision, makes approval stale without appending the proposed event. Lower-level `change_project_work` remains available and uses revision/work fencing without requiring a preview cursor.

Limits: approval tokens are integrity bindings, not cryptographic signatures or durable capabilities; callers must preserve the preview and authenticated principal. An assignment's displayed value is still a human identity string, while membership is resolved from the separately bound structured issuer/subject tuple. No console/HTTP UI is added.
