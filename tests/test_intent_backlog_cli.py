from __future__ import annotations

import json

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.core.project_work_changes import change_project_work
from ozagia.project_backlog import main, render_text


def test_module_command_reads_active_registered_projects_and_filters(tmp_path, monkeypatch, capsys):
    owner = tmp_path / "owner"
    root = tmp_path / "project"
    owner.mkdir()
    root.mkdir()
    store = OutcomeStore(root)
    created = store.submit_intent("Release", intent_id="intent-release")
    link = store.link_project(created["intent_id"], "local")
    intent = store.materialize().intent(created["intent_id"])
    work = store.add_work(intent.intent_id, "Prepare checklist", revision_hash=intent.revision_hash,
                          project_ref="local", project_link_id=link["link_id"], kind="task")
    add_project(owner, "local", "Local", root)
    monkeypatch.chdir(owner)
    assert main(["--json", "--project", "local", "--query", "checklist"]) == 0
    payload = json.loads(capsys.readouterr().out)
    row = payload["projects"][0]["groups"]["queued"][0]
    assert row["work_id"] == work["work_id"]
    assert row["assignee"] is None and row["priority"] is None and row["blocker"] is None
    for operation, value in (("assign_person", "person:ava"), ("set_priority", "urgent"),
                             ("record_blocker", "Awaiting signoff")):
        change_project_work(root, intent_id=intent.intent_id, work_id=work["work_id"],
                            expected_revision_hash=intent.revision_hash, actor="owner:ava",
                            operation=operation, value=value, idempotency_key=operation)
    before = store.journal.read_bytes()
    assert main(["--assignee", "person:ava", "--priority", "urgent", "--blocked",
                 "--group-by", "assignee", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["projects"][0]["groups"]["person:ava"][0]["blocked"] is True
    assert main(["--no-blocked", "--json"]) == 0
    filtered = capsys.readouterr().out
    assert json.loads(filtered)["item_count"] == 0
    assert "Prepare checklist" not in filtered
    assert store.journal.read_bytes() == before
    assert main(["--project", "unregistered", "--json"]) == 2
    assert "unknown project_id" in capsys.readouterr().err


def test_text_render_escapes_terminal_controls():
    result = render_text({"item_count": 1, "projects": [{"project": {"name": "A\x1b[31m"},
        "groups": {"queued": [{"kind": "task", "title": "Bad\nTitle", "description": ""}]},
        "group_by": "state"}]})
    assert "\x1b" not in result and "Bad\\u000aTitle" in result


def test_partial_work_is_never_reported_as_an_empty_project():
    text = render_text({"item_count": 0, "projects": [{"stale_snapshot": True,
        "work_omitted": 3, "groups": {}}]})
    assert "Refresh" in text and "3 work item(s) omitted" in text


def test_mixed_journal_snapshots_are_withheld(tmp_path, monkeypatch):
    from ozagia.core import project_backlog as backlog
    from ozagia.core.outcomes.project_workspace import ProjectRegistration

    store = OutcomeStore(tmp_path)
    original = backlog.project_workspace

    def raced(*args, **kwargs):
        snapshot = original(*args, **kwargs)
        store.submit_intent("Concurrent update", intent_id="concurrent")
        return snapshot

    monkeypatch.setattr(backlog, "project_workspace", raced)
    result = backlog.project_backlog([ProjectRegistration("local", "Local", tmp_path)])
    project = result["projects"][0]
    assert project["stale_snapshot"] and not project["groups"]
    assert "Refresh" in render_text(result)
