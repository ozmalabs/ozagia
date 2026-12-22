"""P1 read-only backlog projection over actual shared project work."""
from __future__ import annotations

import json
from pathlib import Path

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.project_backlog import project_backlog

FIXTURE = Path(__file__).parent / "fixtures" / "intent_p0.json"


def test_backlog_projects_canonical_work_without_inventing_human_fields(tmp_path: Path) -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    submitted = store.submit_intent(fixture["scenario"]["request"],
                                    criteria=fixture["scenario"]["criteria"],
                                    intent_id=fixture["scenario"]["intent_id"])
    linked = store.link_project(submitted["intent_id"], "local")
    intent = store.materialize().intent(submitted["intent_id"])
    work = store.add_work(intent.intent_id, "Prepare release checklist",
                          revision_hash=intent.revision_hash, project_ref="local",
                          project_link_id=linked["link_id"], kind="task")
    before = store.journal.read_bytes()
    view = project_backlog([ProjectRegistration("local", "Local", root)],
                           project_id="local")
    assert view["read_only"] and view["presentation_only"]
    assert view["item_count"] == 1
    item = view["projects"][0]["groups"]["queued"][0]
    assert item["work_id"] == work["work_id"]
    assert item["intent_id"] == intent.intent_id
    assert item["revision_hash"] == intent.revision_hash
    assert item["assignee"] is None and item["priority"] is None
    assert item["blocker"] is None and item["evidence_refs"] == []
    assert store.journal.read_bytes() == before


def test_backlog_filters_are_local_and_preserve_shared_identity(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    created = store.submit_intent("Checklist", intent_id="intent-filter")
    linked = store.link_project(created["intent_id"], "local")
    intent = store.materialize().intent(created["intent_id"])
    store.add_work(intent.intent_id, "Checklist evidence", revision_hash=intent.revision_hash,
                   project_ref="local", project_link_id=linked["link_id"], kind="task")
    registration = [ProjectRegistration("local", "Local", root)]
    all_items = project_backlog(registration, project_id="local")
    filtered = project_backlog(registration, project_id="local", query="evidence", kind="task")
    assert filtered["item_count"] == 1
    assert (filtered["projects"][0]["groups"]["queued"][0]["work_id"] ==
            all_items["projects"][0]["groups"]["queued"][0]["work_id"])
    assert project_backlog(registration, project_id="local", query="absent")["item_count"] == 0
