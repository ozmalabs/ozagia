from __future__ import annotations

import json

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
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
    assert main(["--project", "unregistered", "--json"]) == 2
    assert "unknown project_id" in capsys.readouterr().err


def test_text_render_escapes_terminal_controls():
    result = render_text({"item_count": 1, "projects": [{"project": {"name": "A\x1b[31m"},
        "groups": {"queued": [{"kind": "task", "title": "Bad\nTitle", "description": ""}]},
        "group_by": "state"}]})
    assert "\x1b" not in result and "Bad\\u000aTitle" in result
