"""Focused tests for the read-only multi-project journal projection."""

from __future__ import annotations

from pathlib import Path

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import project_workspace as workspace_module
from ozagia.core.outcomes.project_workspace import (
    MAX_PROJECTS,
    ProjectRegistration,
    project_workspace,
)


def _repo(path: Path, *, state_dir: Path | None = None) -> OutcomeStore:
    path.mkdir(parents=True, exist_ok=True)
    return OutcomeStore(path, state_dir=state_dir)


def _intent(store: OutcomeStore, intent_id: str) -> str:
    return store.submit_intent(
        f"Do {intent_id}", criteria=["complete"],
        context_refs=["workspace:test"], project_ref="project:test",
        interpretation="test intent", principal="local-user:1",
        conversation_ref="conversation:test", intent_id=intent_id,
    )["intent_id"]


def _by_id(rows: list[dict], key: str = "intent_id") -> set[str]:
    return {row[key] for row in rows}


def test_projects_are_isolated_and_links_are_classified(tmp_path: Path) -> None:
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    a, b = _repo(root_a), _repo(root_b)
    linked_a = _intent(a, "a-linked")
    standalone_a = _intent(a, "a-alone")
    cross_linked = _intent(a, "a-other-project")
    _intent(b, "b-alone")
    a.link_project(linked_a, "project-a", link_id="link-a")
    a.link_project(cross_linked, "project-b", link_id="link-b")
    registrations = (
        ProjectRegistration("project-a", "A", root_a),
        ProjectRegistration("project-b", "B", root_b),
    )

    result = project_workspace(registrations)
    rows = {entry["project"]["project_id"]: entry
            for entry in result["projects"]}
    assert _by_id(rows["project-a"]["linked_intents"]) == {linked_a}
    assert _by_id(rows["project-a"]["standalone_intents"]) == {standalone_a}
    assert rows["project-a"]["omitted"]["other_project_linked_intents"] == 1
    assert _by_id(rows["project-b"]["linked_intents"]) == set()
    assert _by_id(rows["project-b"]["standalone_intents"]) == {"b-alone"}
    assert rows["project-a"]["snapshot_consistent"] is True
    assert rows["project-b"]["snapshot_consistent"] is True


def test_state_directory_override_is_used_without_creating_default_state(
        tmp_path: Path) -> None:
    root, external_state = tmp_path / "repo", tmp_path / "journal-state"
    store = _repo(root, state_dir=external_state)
    intent_id = _intent(store, "external-state-intent")
    result = project_workspace((ProjectRegistration(
        "external", "External", root, external_state),))
    project = result["projects"][0]
    assert _by_id(project["standalone_intents"]) == {intent_id}
    assert project["source"]["cursor"] == store.list_active()["cursor"]
    assert not (root / ".ozagia").exists()


def test_unknown_ids_duplicate_ids_and_project_cap_are_rejected(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _repo(root)
    registration = ProjectRegistration("p", "Project", root)
    with pytest.raises(KeyError, match="unknown project_id"):
        project_workspace((registration,), project_id="missing")
    with pytest.raises(ValueError, match="unique"):
        project_workspace((registration, registration))
    too_many = tuple(ProjectRegistration(f"p{i}", f"Project {i}", root)
                     for i in range(MAX_PROJECTS + 1))
    with pytest.raises(ValueError, match="at most"):
        project_workspace(too_many)


def test_missing_and_torn_journals_are_reported_without_filesystem_writes(
        tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"
    missing_root.mkdir()
    missing = project_workspace((ProjectRegistration(
        "missing", "Missing", missing_root),))["projects"][0]
    assert missing["source"]["journal_state"] == "absent"
    assert not (missing_root / ".ozagia").exists()

    torn_root = tmp_path / "torn"
    state = torn_root / "state"
    # OutcomeStore's state_dir parameter names the journal directory itself.
    journal = state / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_bytes(b'{"incomplete":')
    before = _tree_snapshot(torn_root)
    torn = project_workspace((ProjectRegistration(
        "torn", "Torn", torn_root, state),))["projects"][0]
    after = _tree_snapshot(torn_root)
    assert torn["source"]["journal_state"] == "partial"
    assert torn["source"]["torn_bytes"] == len(b'{"incomplete":')
    assert before == after
    assert before == after


def _tree_snapshot(root: Path) -> dict[str, tuple[str, bytes | int]]:
    result: dict[str, tuple[str, bytes | int]] = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            result[relative] = ("directory", path.stat().st_mtime_ns)
        else:
            result[relative] = ("file", path.read_bytes())
    return result


def test_append_during_projection_marks_snapshot_stale(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    store = _repo(root)
    _intent(store, "before")
    original = workspace_module.list_view
    appended = False

    def append_after_list(*args, **kwargs):
        nonlocal appended
        result = original(*args, **kwargs)
        if not appended:
            appended = True
            _intent(store, "during")
        return result

    monkeypatch.setattr(workspace_module, "list_view", append_after_list)
    project = project_workspace((ProjectRegistration("p", "P", root),))["projects"][0]
    assert project["snapshot_consistent"] is False
    assert project["stale_snapshot"] is True
    assert project["source"]["stale_snapshot"] is True
    assert project["source"]["cursor"] == store.list_active()["cursor"]
