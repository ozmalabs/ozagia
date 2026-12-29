"""Read-only human backlog projection from canonical outcome journals.

This module deliberately adds no board-owned state: absent domain fields stay
absent, and presentation filters operate only on projected records.
"""
from __future__ import annotations

from typing import Any, Iterable

from .outcomes.project_workspace import ProjectRegistration, project_workspace
from .outcomes import OutcomeStore
from .project_work_changes import current_project_work_fields, validate_planning_value

SCHEMA = "ozagia.project_backlog.v1"
_GROUPS = {"state", "kind", "assignee", "priority", "blocked", "due_date", "milestone"}


def project_backlog(
    projects: Iterable[ProjectRegistration], *, project_id: str | None = None,
    group_by: str = "state", state: str | None = None,
    kind: str | None = None, query: str | None = None,
    assignee: str | None = None, priority: str | None = None,
    blocked: bool | None = None,
) -> dict[str, Any]:
    """Project registered canonical work as a filtered, read-only backlog.

    Filters are presentation-only. No sorting or grouping mutates work or
    persists a view. Project visibility is inherited from project_workspace.
    """
    if group_by not in _GROUPS:
        raise ValueError(f"group_by must be one of {sorted(_GROUPS)}")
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
        if (state_snapshot is None or project.get("stale_snapshot")
                or state_snapshot.cursor != project["source"]["cursor"]):
            output_projects.append({"project": project["project"], "groups": {},
                                    "item_count": 0, "stale_snapshot": True,
                                    "error": "Work changed while reading. Refresh the backlog."})
            continue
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
                    "due_date": None, "milestone": None, "resolution": None,
                    "evidence_refs": []}))
                row["blocked"] = bool(row["blocker"] or row["blocked_by"])
                if blocked is not None and row["blocked"] != blocked:
                    continue
                if assignee is not None and row["assignee"] != assignee:
                    continue
                if priority is not None and row["priority"] != priority:
                    continue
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
            key = item[group_by]
            if group_by == "blocked":
                key = "blocked" if key else "no recorded blocker"
            elif group_by in {"assignee", "milestone"}:
                # Empty identities and milestone names are reserved for unset fields.
                groups.setdefault(key or "", []).append(item)
                continue
            groups.setdefault(key or "unspecified", []).append(item)
        total += len(items)
        omitted = sum(i["current_revision_work_omitted"] for i in project["linked_intents"])
        output_projects.append({**project, "groups": groups, "item_count": len(items),
                                "work_omitted": omitted, "group_by": group_by})
    return {"schema": SCHEMA, "read_only": True, "project_count": len(output_projects),
            "item_count": total, "projects": output_projects,
            "presentation_only": True}


def rank_ready_work(rows, *, limit=6) -> list[dict[str, Any]]:
    """Rank ready backlog rows as a read-only recommendation.

    Only ``task`` rows in ``queued`` state with ``blocked`` literally
    ``False`` and ``dependencies_ready`` literally ``True`` are eligible.
    Ordering is by priority (``urgent``, ``high``, ``normal``/``None``,
    ``low``), then ``due_date`` ascending with ``None`` last, then
    ``project_id``, ``intent_id`` and ``work_id`` lexically. The returned
    list contains the original row dicts; neither ``rows`` nor its rows
    are mutated. This is a presentation recommendation only and grants
    no authority over the underlying work.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 6:
        raise ValueError("limit must be an int between 1 and 6")
    if not isinstance(rows, (list, tuple)):
        raise ValueError("rows must be a list of row dicts")
    priority_rank = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
    seen: set[tuple[Any, Any, Any]] = set()
    ready: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("rows must contain only dicts")
        priority = row.get("priority")
        if priority is not None and (not isinstance(priority, str)
                                     or priority not in priority_rank):
            raise ValueError(f"unknown priority: {priority!r}")
        triple = (row.get("project_id"), row.get("intent_id"), row.get("work_id"))
        if not all(isinstance(value, str) and value.strip() for value in triple):
            raise ValueError("Expected a project, intent and work identity")
        if triple in seen:
            raise ValueError(f"duplicate row identity: {triple!r}")
        seen.add(triple)
        if (row.get("kind") != "task" or row.get("state") != "queued"
                or row.get("blocked") is not False
                or row.get("dependencies_ready") is not True):
            continue
        if row.get("due_date") is not None:
            validate_planning_value("set_due_date", row["due_date"])
        ready.append(row)
    ready.sort(key=lambda row: (
        priority_rank.get(row.get("priority"), 2),
        row.get("due_date") is None,
        row.get("due_date") or "",
        row["project_id"],
        row["intent_id"],
        row["work_id"],
    ))
    return ready[:limit]


def decompose_roadmap(outcomes) -> tuple[dict[str, Any], ...]:
    """Decompose approved roadmap outcomes into proposed tasks.

    Each outcome yields ``implement`` and ``test`` tasks in parallel,
    both depending on the ``review`` tasks of prerequisite outcomes, and
    a ``review`` task depending on both of its own ``implement`` and
    ``test`` tasks. Tasks are returned as a tuple in deterministic
    topological order, using lexical ready waves. This is a pure
    projection: it performs no writes and grants no authority.
    """
    from graphlib import CycleError, TopologicalSorter

    if not isinstance(outcomes, list):
        raise ValueError("outcomes must be a list")
    if not 1 <= len(outcomes) <= 64:
        raise ValueError("outcomes must contain between 1 and 64 outcomes")
    normalized: list[tuple[str, str, str, tuple[str, ...]]] = []
    seen_ids: set[str] = set()
    for outcome in outcomes:
        if not isinstance(outcome, dict):
            raise ValueError("each outcome must be a dict")
        if set(outcome) != {"id", "project", "description", "depends_on"}:
            raise ValueError(
                "each outcome must have exactly id, project, description "
                "and depends_on")
        outcome_id = outcome["id"]
        project = outcome["project"]
        description = outcome["description"]
        depends_on = outcome["depends_on"]
        if not isinstance(outcome_id, str) or not outcome_id.strip():
            raise ValueError("outcome id must be a nonempty string")
        if not isinstance(project, str) or not project.strip():
            raise ValueError("outcome project must be a nonempty string")
        if not isinstance(description, str) or not description.strip():
            raise ValueError("outcome description must be a nonblank string")
        if not isinstance(depends_on, tuple):
            raise ValueError("outcome depends_on must be a tuple")
        for dependency in depends_on:
            if not isinstance(dependency, str) or not dependency.strip():
                raise ValueError("outcome depends_on must contain only "
                                 "nonempty outcome id strings")
        if len(set(depends_on)) != len(depends_on):
            raise ValueError("outcome depends_on must contain distinct ids")
        if outcome_id in seen_ids:
            raise ValueError(f"duplicate outcome id: {outcome_id!r}")
        seen_ids.add(outcome_id)
        normalized.append((outcome_id, project, description, depends_on))
    for _outcome_id, _project, _description, depends_on in normalized:
        for dependency in depends_on:
            if dependency not in seen_ids:
                raise ValueError(f"missing outcome reference: {dependency!r}")

    tasks: dict[str, dict[str, Any]] = {}
    for outcome_id, project, description, depends_on in normalized:
        prerequisite_reviews = tuple(
            sorted(f"{dependency}:review" for dependency in depends_on))
        for phase in ("implement", "test"):
            task_id = f"{outcome_id}:{phase}"
            tasks[task_id] = {
                "id": task_id,
                "project": project,
                "description": description,
                "phase": phase,
                "depends_on": prerequisite_reviews,
            }
        review_id = f"{outcome_id}:review"
        tasks[review_id] = {
            "id": review_id,
            "project": project,
            "description": description,
            "phase": "review",
            "depends_on": (f"{outcome_id}:implement", f"{outcome_id}:test"),
        }

    sorter = TopologicalSorter()
    for task_id, task in tasks.items():
        sorter.add(task_id, *task["depends_on"])
    try:
        sorter.prepare()
    except CycleError as exc:
        raise ValueError("outcomes contain a dependency cycle") from exc
    ordered: list[dict[str, Any]] = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        if not ready:
            raise ValueError("outcomes contain a dependency cycle")
        for task_id in ready:
            ordered.append(tasks[task_id])
        for task_id in ready:
            sorter.done(task_id)
    return tuple(ordered)


__all__ = ["SCHEMA", "project_backlog", "rank_ready_work", "decompose_roadmap"]
