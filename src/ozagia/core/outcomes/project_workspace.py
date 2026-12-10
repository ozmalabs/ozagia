"""Read-only project workspace projections over canonical outcome journals.

Project metadata is supplied by the local website operator. Workflow state is
always read from each registered project's existing ``OutcomeStore``; this
module keeps no second copy and never creates or mutates a journal.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .errors import OutcomeError
from .store import MAX_ACTIVE, OutcomeStore
from .view import list_view

PROJECT_LIST_SCHEMA = "ozagia.project_workspace.list.v1"
PROJECT_DETAIL_SCHEMA = "ozagia.project_workspace.detail.v1"
MAX_PROJECTS = 32
MAX_INTENTS_PER_PROJECT = 100
MAX_DEPENDENCY_CANDIDATES = 64
MAX_ATTEMPTS_PER_WORK = 5


@dataclass(frozen=True)
class ProjectRegistration:
    project_id: str
    name: str
    root: Path
    state_dir: Path | None = None


def _clean_registration(value: ProjectRegistration) -> ProjectRegistration:
    if not isinstance(value, ProjectRegistration):
        raise ValueError("projects must be ProjectRegistration values")
    project_id = value.project_id
    if (not isinstance(project_id, str) or len(project_id) > 128
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", project_id)):
        raise ValueError("project_id must match [A-Za-z0-9][A-Za-z0-9_.:-]*")
    name = value.name.strip() if isinstance(value.name, str) else ""
    if not name or len(name) > 128 or any(ord(char) < 32 for char in name):
        raise ValueError("project name must contain 1-128 printable characters")
    root = Path(value.root).expanduser().resolve()
    state_dir = value.state_dir
    if state_dir is not None:
        state_dir = Path(state_dir).expanduser()
        if not state_dir.is_absolute():
            state_dir = root / state_dir
        state_dir = state_dir.resolve()
    return ProjectRegistration(project_id, name, root, state_dir)


def _source_state(store: OutcomeStore, cursor: int) -> dict[str, Any]:
    # The first record after ``cursor`` is not the journal head. The caller
    # supplies a tail cursor from a full replay; follow supplies torn-tail
    # metadata for the source status.
    page = store.follow(after_seq=0, limit=1)
    return {
        "journal_state": page.get("journal_state", "unknown"),
        "cursor": cursor,
        "torn_bytes": page.get("torn_bytes", 0),
        "tail_truncated": bool(page.get("tail_truncated")),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _project_snapshot(project: ProjectRegistration,
                      limit: int) -> dict[str, Any]:
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    before = int(store.list_active(limit=1).get("cursor") or 0)
    listing = list_view(store, limit=limit)
    state = store.materialize()
    current_work: dict[str, list[dict[str, Any]]] = {}
    current_work_count: dict[str, int] = {}
    for item in state.work.values():
        intent = state.intents.get(item.intent_id)
        if intent is None or item.revision_hash != intent.revision_hash:
            continue
        blocked_by = [dependency for dependency in item.depends_on
                      if (dependency not in state.work
                          or state.work[dependency].state != "completed")]
        count = current_work_count.get(item.intent_id, 0)
        current_work_count[item.intent_id] = count + 1
        if count < MAX_DEPENDENCY_CANDIDATES:
            current_work.setdefault(item.intent_id, []).append({
                "work_id": item.work_id, "title": item.title,
                "kind": item.kind,
                "description": (item.details.get("description", "")[:4000]
                                if isinstance(item.details.get("description"), str) else ""),
                "state": item.state, "revision_hash": item.revision_hash,
                "depends_on": list(item.depends_on),
                "dependencies_ready": not blocked_by, "blocked_by": blocked_by,
            })
    candidates_by_id = {
        item["work_id"]: item
        for items in current_work.values() for item in items
    }
    attempt_counts: dict[str, int] = {}
    for attempt in state.attempts.values():
        item = candidates_by_id.get(attempt.work_id)
        if item is None:
            continue
        work_id = attempt.work_id
        attempt_counts[work_id] = attempt_counts.get(work_id, 0) + 1
        rows = item.setdefault("attempts", [])
        rows.append({
            "attempt_id": attempt.attempt_id, "state": attempt.state,
            "outcome": attempt.outcome, "worker_ref": attempt.worker_ref,
            "assignment_ref": attempt.assignment_ref,
            "started_at": attempt.started_at, "finished_at": attempt.finished_at,
            "evidence_refs": list(attempt.evidence_refs),
            "finish_record_id": attempt.finish_record_id,
            "revision_current": attempt.revision_hash == item["revision_hash"],
            "last_seq": attempt.last_seq,
        })
        if len(rows) > MAX_ATTEMPTS_PER_WORK:
            rows.pop(0)
    for work_id, item in candidates_by_id.items():
        item["attempt_count"] = attempt_counts.get(work_id, 0)
        item["attempts_truncated"] = (
            attempt_counts.get(work_id, 0) > MAX_ATTEMPTS_PER_WORK)
    source = _source_state(store, int(listing.get("cursor") or 0))
    linked: list[dict[str, Any]] = []
    standalone: list[dict[str, Any]] = []
    other_project_linked = 0
    observed_cursors = {listing.get("cursor"), state.cursor}
    for summary in listing.get("intents", []):
        intent_id = summary.get("intent_id")
        if not isinstance(intent_id, str) or not intent_id:
            continue
        observed_cursors.add(summary.get("cursor"))
        active_links = [row for row in summary.get("project_links", [])
                        if isinstance(row, dict)]
        matches = [row for row in active_links
                   if row.get("project_id") == project.project_id]
        work_items = current_work.get(intent_id, [])
        if matches:
            linked.append(_intent_row(summary, source, str(store.journal),
                                      work_items,
                                      current_work_count.get(intent_id, 0)))
        elif not active_links:
            standalone.append(_intent_row(summary, source, str(store.journal),
                                          work_items,
                                          current_work_count.get(intent_id, 0)))
        else:
            other_project_linked += 1
    after = int(store.list_active(limit=1).get("cursor") or 0)
    observed_cursors.update((before, after))
    consistent = before == after and observed_cursors == {before}
    source["cursor"] = after
    source["stale_snapshot"] = not consistent
    return {
        "project": {
            "project_id": project.project_id,
            "name": project.name,
            "repository": str(project.root),
        },
        "source": source,
        "snapshot_consistent": consistent,
        "stale_snapshot": not consistent,
        "linked_intents": linked,
        "standalone_intents": standalone,
        "omitted": {
            **dict(listing.get("omitted") or {}),
            "other_project_linked_intents": other_project_linked,
        },
    }


def _intent_row(summary: dict[str, Any], source: dict[str, Any],
                journal_path: str,
                work_items: list[dict[str, Any]],
                work_item_count: int) -> dict[str, Any]:
    evidence_refs = [row for row in summary.get("evidence_refs", [])
                     if isinstance(row, dict)]
    return {
        **summary,
        "evidence": {
            "verified": [row for row in evidence_refs
                         if row.get("verified") is True],
            "pending": [row for row in evidence_refs
                        if row.get("verified") is not True],
        },
        "source_cursor": summary.get("cursor"),
        "source_journal": journal_path,
        "source_state": source.get("journal_state"),
        "events_truncated": summary.get("events_truncated", False),
        "current_revision_work": work_items,
        "current_revision_work_total": work_item_count,
        "current_revision_work_omitted": max(
            0, work_item_count - len(work_items)),
        "dependency_candidates_truncated": (
            work_item_count > MAX_DEPENDENCY_CANDIDATES),
    }


def project_workspace(
    projects: Iterable[ProjectRegistration], *,
    project_id: str | None = None,
    limit: int = MAX_INTENTS_PER_PROJECT,
) -> dict[str, Any]:
    """Return bounded journal-backed project workspace data.

    A project failing to load is reported in place so one unavailable
    repository cannot hide the others. Project paths are supplied by the
    local operator and are not treated as authorization grants.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_ACTIVE:
        raise ValueError(f"limit must be between 1 and {MAX_ACTIVE}")
    values = [_clean_registration(row) for row in projects]
    if len(values) > MAX_PROJECTS:
        raise ValueError(f"at most {MAX_PROJECTS} projects may be registered")
    ids = [row.project_id for row in values]
    if len(set(ids)) != len(ids):
        raise ValueError("project IDs must be unique")
    if project_id is not None and project_id not in ids:
        raise KeyError(f"unknown project_id: {project_id}")
    selected = [row for row in values
                if project_id is None or row.project_id == project_id]
    rows: list[dict[str, Any]] = []
    for project in selected:
        try:
            rows.append(_project_snapshot(project, limit))
        except (OutcomeError, OSError, ValueError) as exc:
            rows.append({
                "project": {"project_id": project.project_id,
                            "name": project.name,
                            "repository": str(project.root)},
                "source": {"journal_state": "unavailable",
                           "checked_at": datetime.now(timezone.utc).isoformat()},
                "linked_intents": [],
                "standalone_intents": [],
                "error": str(exc)[:500],
            })
    schema = PROJECT_DETAIL_SCHEMA if project_id is not None else PROJECT_LIST_SCHEMA
    return {
        "schema": schema,
        "read_only": True,
        "project_count": len(rows),
        "projects": rows,
    }


__all__ = [
    "MAX_ATTEMPTS_PER_WORK", "MAX_DEPENDENCY_CANDIDATES",
    "MAX_INTENTS_PER_PROJECT", "MAX_PROJECTS", "PROJECT_DETAIL_SCHEMA",
    "PROJECT_LIST_SCHEMA", "ProjectRegistration", "project_workspace",
]
