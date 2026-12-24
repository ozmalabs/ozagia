"""Revision-fenced, human-only project work journal changes.

Callers must obtain a project registration through the existing owner and
authorize the principal as a project contributor before calling this module.
This module is not an authorization or presentation-specific layer.
"""
from __future__ import annotations

import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from .outcomes import OutcomeStore
from .outcomes.errors import OutcomeStaleError

_PRIORITIES = {"low", "normal", "high", "urgent"}
PLANNING_CHANGES = {
    "clear_blocker": ("project_work.blocker_cleared", "resolution"),
    "set_due_date": ("project_work.due_date_set", "due_date"),
    "set_milestone": ("project_work.milestone_set", "milestone"),
}


def validate_planning_value(operation: str, value: Any) -> None:
    """Require canonical, displayable scalar values at preview, append and replay."""
    if operation == "set_due_date":
        if not isinstance(value, str) or len(value) != 10 or date.fromisoformat(value).isoformat() != value:
            raise ValueError("due date must be a calendar date in YYYY-MM-DD form")
        return
    field = PLANNING_CHANGES[operation][1]
    limit = 2000 if operation == "clear_blocker" else 128
    if (not isinstance(value, str) or not value or value != value.strip() or len(value) > limit
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value)):
        raise ValueError(f"{field} requires non-empty single-line text up to {limit} characters")


def require_blocker(state: Any, intent_id: str, work_id: str, revision_hash: str) -> None:
    fields = current_project_work_fields(state.records, intent_id=intent_id,
                                         revision_hash=revision_hash, work_ids={work_id})
    if not fields.get(work_id, {}).get("blocker"):
        raise OutcomeStaleError("no active recorded blocker to resolve")


def change_project_work(
    root: str | Path, *, intent_id: str, work_id: str,
    expected_revision_hash: str, actor: str, operation: str,
    value: Any, idempotency_key: str, state_dir: str | Path | None = None,
    expected_cursor: int | None = None,
) -> dict[str, Any]:
    """Append a typed human work change to the canonical outcome journal.

    The owner must authorize ``actor`` for the selected project before calling
    this function.  Every change is fenced against the current intent revision.
    Supported operations intentionally exclude generic review and lifecycle
    completion, which have no suitable human-only domain contract yet.
    """
    store = OutcomeStore(root, state_dir=state_dir, actor=actor)
    state = store.materialize()
    intent = state.intent(intent_id)
    if intent.revision_hash != expected_revision_hash:
        raise OutcomeStaleError("work change is based on a stale intent revision")
    work = state.work.get(work_id)
    if work is None or work.intent_id != intent_id or work.revision_hash != intent.revision_hash:
        raise OutcomeStaleError("work item is not current in the selected intent")
    if operation in PLANNING_CHANGES:
        validate_planning_value(operation, value)
        if operation == "clear_blocker" and expected_cursor is None:
            expected_cursor = state.cursor
        event_type, field = PLANNING_CHANGES[operation]
        payload = {"work_id": work_id, field: value}
    elif operation == "assign_person":
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise ValueError("assignee must be a non-empty human identity")
        event_type, payload = "project_work.person_assigned", {
            "work_id": work_id, "person_ref": value.strip(),
        }
    elif operation == "set_priority":
        if value not in _PRIORITIES:
            raise ValueError("priority must be low, normal, high, or urgent")
        event_type, payload = "project_work.priority_set", {
            "work_id": work_id, "priority": value,
        }
    elif operation == "record_blocker":
        if not isinstance(value, str) or not value.strip() or len(value) > 2000:
            raise ValueError("blocker reason must be non-empty text")
        event_type, payload = "project_work.blocker_recorded", {
            "work_id": work_id, "reason": value.strip(),
        }
    elif operation == "attach_evidence":
        if not isinstance(value, str) or not value.strip() or len(value) > 512:
            raise ValueError("evidence reference must be non-empty")
        event_type, payload = "project_work.evidence_attached", {
            "work_id": work_id, "evidence_ref": value.strip(),
        }
    else:
        raise ValueError("unsupported human project work operation")
    payload["revision_hash"] = expected_revision_hash
    def current_guard(current: Any) -> None:
        if expected_cursor is not None and current.cursor != expected_cursor:
            raise OutcomeStaleError("project work preview is based on a stale journal cursor")
        current_intent = current.intent(intent_id)
        current_work = current.work.get(work_id)
        if current_intent.revision_hash != expected_revision_hash:
            raise OutcomeStaleError("work change is based on a stale intent revision")
        if current_work is None or current_work.intent_id != intent_id or current_work.revision_hash != expected_revision_hash:
            raise OutcomeStaleError("work item is not current in the selected intent")
        if operation == "clear_blocker":
            require_blocker(current, intent_id, work_id, expected_revision_hash)
    return store.append_event(
        intent_id, event_type, payload, actor=actor,
        expected_revision_hash=expected_revision_hash,
        idempotency_key=idempotency_key,
        precondition=current_guard,
    )


def project_work_history(root: str | Path, *, intent_id: str,
                         state_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Return canonical human-work events for the owner-filtered intent."""
    store = OutcomeStore(root, state_dir=state_dir)
    state = store.materialize()
    state.intent(intent_id)
    events = []
    current = state.intent(intent_id)
    for record in state.records:
        if (record.event == "event.appended" and record.intent_id == intent_id
                and record.payload.get("kind", "").startswith("project_work.")
                and isinstance(record.payload.get('data'), dict)
                and record.payload.get("data", {}).get("revision_hash") == current.revision_hash):
            events.append({"event_ref": record.record_id, "seq": record.seq,
                           "actor": record.actor,
                           "kind": record.payload["kind"],
                           "data": record.payload["data"]})
    return events


def current_project_work_fields(records: list[Any], *, intent_id: str,
                                revision_hash: str,
                                work_ids: set[str]) -> dict[str, dict[str, Any]]:
    """Fold current-revision human-work events for requested work IDs."""
    result: dict[str, dict[str, Any]] = {}
    for record in records:
        if record.event != "event.appended" or record.intent_id != intent_id:
            continue
        kind = record.payload.get("kind", "")
        data = record.payload.get("data", {})
        if (not kind.startswith("project_work.")
                or not isinstance(data, dict)
                or not isinstance(data.get('work_id'), str)
                or data.get("revision_hash") != revision_hash
                or data.get("work_id") not in work_ids):
            continue
        work_id = data["work_id"]
        fields = result.setdefault(work_id, {"assignee": None, "priority": None,
                                             "due_date": None, "milestone": None, "resolution": None,
                                             "blocker": None, "evidence_refs": []})
        if kind == "project_work.person_assigned":
            fields["assignee"] = data["person_ref"]
        elif kind == "project_work.priority_set":
            fields["priority"] = data["priority"]
        elif kind == "project_work.blocker_recorded":
            fields["blocker"] = data["reason"]
            fields["resolution"] = None
        elif kind == "project_work.blocker_cleared":
            validate_planning_value("clear_blocker", data.get("resolution"))
            if not fields["blocker"]:
                raise ValueError("blocker resolution without a recorded blocker")
            fields["blocker"] = None
            fields["resolution"] = data["resolution"]
        elif kind in {"project_work.due_date_set", "project_work.milestone_set"}:
            field = "due_date" if kind == "project_work.due_date_set" else "milestone"
            validate_planning_value(f"set_{field}", data.get(field))
            fields[field] = data[field]
        elif kind == "project_work.evidence_attached":
            ref = data["evidence_ref"]
            if ref not in fields["evidence_refs"]:
                fields["evidence_refs"].append(ref)
    return result


__all__ = ["change_project_work", "project_work_history",
           "current_project_work_fields"]
