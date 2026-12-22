"""Read-only human backlog projection from canonical outcome journals.

This module deliberately adds no board-owned state: absent domain fields stay
absent, and presentation filters operate only on projected records.
"""
from __future__ import annotations

from typing import Any, Iterable

from .outcomes.project_workspace import ProjectRegistration, project_workspace
from .outcomes import OutcomeStore
from .project_work_changes import current_project_work_fields

SCHEMA = "ozagia.project_backlog.v1"
_GROUPS = {"state", "kind"}


def project_backlog(
    projects: Iterable[ProjectRegistration], *, project_id: str | None = None,
    group_by: str = "state", state: str | None = None,
    kind: str | None = None, query: str | None = None,
) -> dict[str, Any]:
    """Project registered canonical work as a filtered, read-only backlog.

    Filters are presentation-only. No sorting or grouping mutates work or
    persists a view. Project visibility is inherited from project_workspace.
    """
    if group_by not in _GROUPS:
        raise ValueError("group_by must be 'state' or 'kind'")
    if query is not None and (not isinstance(query, str) or len(query) > 256):
        raise ValueError("query must be a string of at most 256 characters")
    registrations = list(projects)
    registrations_by_id = {value.project_id: value for value in registrations}
    snapshot = project_workspace(registrations, project_id=project_id)
    output_projects = []
    total = 0
    for project in snapshot["projects"]:
        if "error" in project:
            output_projects.append({**project, "groups": {}, "item_count": 0})
            continue
        items = []
        registration = registrations_by_id.get(project["project"]["project_id"])
        journal = (OutcomeStore(registration.root, state_dir=registration.state_dir)
                   if registration is not None else None)
        state_snapshot = journal.materialize() if journal is not None else None
        for intent in project.get("linked_intents", []):
            intent_id = intent["intent_id"]
            current_items = intent.get("current_revision_work", [])
            human_fields = {}
            if state_snapshot is not None and current_items:
                current = state_snapshot.intents.get(intent_id)
                if current is not None and current.revision_hash == current_items[0]["revision_hash"]:
                    human_fields = current_project_work_fields(
                        state_snapshot.records, intent_id=intent_id,
                        revision_hash=current.revision_hash,
                        work_ids={value["work_id"] for value in current_items})
            for item in current_items:
                row = {"project_id": project["project"]["project_id"],
                       "intent_id": intent["intent_id"],
                       "intent_revision": intent.get("revision"),
                       "work_id": item["work_id"], "title": item["title"],
                       "kind": item["kind"], "state": item["state"],
                       "revision_hash": item["revision_hash"],
                       "depends_on": list(item["depends_on"]),
                       "dependencies_ready": item["dependencies_ready"],
                        "blocked_by": list(item["blocked_by"]),
                        "description": item["description"]}
                row.update(human_fields.get(item["work_id"], {
                    "assignee": None, "priority": None, "blocker": None,
                    "evidence_refs": []}))
                if state is not None and row["state"] != state:
                    continue
                if kind is not None and row["kind"] != kind:
                    continue
                if query and query.casefold() not in (row["title"] + " " + row["description"]).casefold():
                    continue
                items.append(row)
        items.sort(key=lambda row: (row["work_id"], row["intent_id"]))
        groups: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            groups.setdefault(str(item[group_by]), []).append(item)
        total += len(items)
        output_projects.append({**project, "groups": groups, "item_count": len(items),
                                "group_by": group_by})
    return {"schema": SCHEMA, "read_only": True, "project_count": len(output_projects),
            "item_count": total, "projects": output_projects,
            "presentation_only": True}


__all__ = ["SCHEMA", "project_backlog"]
