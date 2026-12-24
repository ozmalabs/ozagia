"""Owner-side API for reviewed human project-work changes.

This deliberately has no HTTP surface. The caller supplies a signed-in OIDC
principal and the owner-local access registry is authoritative.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import active_registrations
from ozagia.core.project_work_changes import (
    PLANNING_CHANGES, change_project_work, require_blocker, validate_planning_value,
)
from ozagia.core import contracts


def _project(owner_root: str | Path, project_id: str):
    matches = [row for row in active_registrations(owner_root)
               if row.project_id == project_id]
    if len(matches) != 1:
        raise ValueError("project is not actively registered with this owner")
    return matches[0]


def _authorize(owner_root: str | Path, project_id: str,
               principal: tuple[str, str], *, role: str = "contributor") -> str:
    if (not isinstance(principal, tuple) or len(principal) != 2
            or any(not isinstance(part, str) or not part for part in principal)):
        raise ValueError("a named OIDC principal is required")
    grants = access.grants_for(owner_root, *principal)
    if not grants.allows(project_id, role):
        raise PermissionError(f"principal needs {role} role on this project")
    return f"oidc:{principal[1]}@{principal[0]}"


def preview_project_work_change(owner_root: str | Path, *, project_id: str,
                                principal: tuple[str, str], intent_id: str,
                                work_id: str, operation: str,
                                value: Any,
                                assignee: tuple[str, str] | None = None) -> dict[str, Any]:
    """Return a typed immutable proposal bound to owner/project/revision."""
    registration = _project(owner_root, project_id)
    actor = _authorize(owner_root, project_id, principal)
    state = OutcomeStore(registration.root, state_dir=registration.state_dir).materialize()
    intent = state.intent(intent_id)
    work = state.work.get(work_id)
    if work is None or work.intent_id != intent_id or work.revision_hash != intent.revision_hash:
        raise ValueError("work item is not current in this project intent")
    if work.project_ref != project_id:
        raise PermissionError("work item is outside the selected project scope")
    links = [link for link in state.project_links_for(intent_id)
             if link.payload.get("project_id") == project_id]
    if not any(link.payload["link_id"] == work.project_link_id for link in links):
        raise ValueError("intent has no active link to this project")
    if operation == "assign_person":
        if assignee is None:
            raise ValueError("assignment requires a structured assignee principal")
        identity = _authorize(owner_root, project_id, assignee, role="viewer")
        if value != identity:
            raise ValueError("assignment value must match the verified assignee identity")
    elif assignee is not None:
        raise ValueError("assignee is only valid for assignment")
    _validate(operation, value)
    if operation == "clear_blocker":
        require_blocker(state, intent_id, work_id, intent.revision_hash)
    proposal = {"schema": "ozagia.project_work_change_preview.v1",
                "project_id": project_id, "intent_id": intent_id,
                "work_id": work_id, "revision_hash": intent.revision_hash,
                "operation": operation, "value": value, "actor": actor,
                "assignee": list(assignee) if assignee else None,
                "journal_cursor": state.records[-1].seq if state.records else 0}
    return {**proposal, "approval_token": contracts.content_hash(proposal)}


def approve_project_work_change(owner_root: str | Path, *, project_id: str,
                                principal: tuple[str, str], preview: dict[str, Any],
                                approval_token: str,
                                idempotency_key: str) -> dict[str, Any]:
    """Append only the exact preview approved by this same principal."""
    registration = _project(owner_root, project_id)
    actor = _authorize(owner_root, project_id, principal)
    if not isinstance(preview, dict) or preview.get("schema") != "ozagia.project_work_change_preview.v1":
        raise ValueError("malformed work-change preview")
    proposal = {key: preview.get(key) for key in
                ("schema", "project_id", "intent_id", "work_id", "revision_hash",
                 "operation", "value", "actor", "assignee", "journal_cursor")}
    if (preview.get("project_id") != project_id or preview.get("actor") != actor
            or approval_token != contracts.content_hash(proposal)
            or preview.get("approval_token") != approval_token):
        raise PermissionError("approval does not exactly match this principal's preview")
    if type(preview.get("journal_cursor")) is not int or preview["journal_cursor"] < 1:
        raise ValueError("approval requires the preview journal cursor")
    _validate(preview["operation"], preview["value"])
    if preview.get("operation") == "assign_person":
        assignee = preview.get("assignee")
        if (not isinstance(assignee, list) or len(assignee) != 2
                or any(not isinstance(part, str) for part in assignee)):
            raise ValueError("assignment preview lacks a structured assignee principal")
        identity = _authorize(owner_root, project_id, (assignee[0], assignee[1]), role="viewer")
        if preview["value"] != identity:
            raise ValueError("assignment value must match the verified assignee identity")
    elif preview.get("assignee") is not None:
        raise ValueError("preview has an unexpected assignee")
    state = OutcomeStore(registration.root, state_dir=registration.state_dir).materialize()
    work = state.work.get(preview["work_id"])
    if (state.intent(preview["intent_id"]).revision_hash != preview["revision_hash"]
            or work is None or work.intent_id != preview["intent_id"]
            or work.revision_hash != preview["revision_hash"]
            or work.project_ref != project_id
            or not any(link.payload["project_id"] == project_id
                       and link.payload["link_id"] == work.project_link_id
                       for link in state.project_links_for(work.intent_id))):
        raise ValueError("preview is stale or outside project scope")
    return change_project_work(
        registration.root, intent_id=preview["intent_id"], work_id=preview["work_id"],
        expected_revision_hash=preview["revision_hash"], actor=actor,
        operation=preview["operation"], value=preview["value"],
        idempotency_key=idempotency_key, state_dir=registration.state_dir,
        expected_cursor=preview["journal_cursor"])


def _validate(operation: str, value: Any) -> None:
    if operation in PLANNING_CHANGES:
        validate_planning_value(operation, value)
    elif operation == "assign_person":
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise ValueError("assignee must be a non-empty identity")
    elif operation == "set_priority":
        if value not in {"low", "normal", "high", "urgent"}:
            raise ValueError("invalid priority")
    elif operation in {"record_blocker", "attach_evidence"}:
        limit = 2000 if operation == "record_blocker" else 512
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError("value must be non-empty text")
    else:
        raise ValueError("unsupported human project work operation")


__all__ = ["preview_project_work_change", "approve_project_work_change"]
