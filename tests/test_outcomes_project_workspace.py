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


def test_multiple_project_workspace_keeps_work_decisions_and_evidence_scoped(
        tmp_path: Path) -> None:
    alpha_root, beta_root = tmp_path / "alpha", tmp_path / "beta"
    alpha, beta = _repo(alpha_root), _repo(beta_root)

    alpha_intent = _intent(alpha, "alpha-linked")
    alpha_link = alpha.link_project(
        alpha_intent, "alpha", link_id="link-alpha")
    alpha_revision = alpha.materialize().intent(alpha_intent).revision_hash
    base_work = alpha.add_work(
        alpha_intent, "Implement Alpha base", revision_hash=alpha_revision,
        project_ref="alpha", project_link_id=alpha_link["link_id"],
        work_id="work-alpha-base")
    dependent_work = alpha.add_work(
        alpha_intent, "Verify Alpha change", revision_hash=alpha_revision,
        project_ref="alpha", project_link_id=alpha_link["link_id"],
        depends_on=[base_work["work_id"]], work_id="work-alpha-verify")
    alpha.start_attempt(
        alpha_intent, base_work["work_id"], revision_hash=alpha_revision)
    alpha_standalone = _intent(alpha, "alpha-standalone")

    beta_intent = _intent(beta, "beta-linked")
    beta.link_project(beta_intent, "beta", link_id="link-beta")
    beta_revision = beta.materialize().intent(beta_intent).revision_hash
    beta_evidence = beta.record_evidence(
        beta_intent, source="operator-review", freshness="current",
        refs=["note:beta-review"], revision_hash=beta_revision,
        require_current_revision=True)
    beta_gate = beta.record_gate(
        beta_intent, "gate-beta", required=True,
        revision_hash=beta_revision, action_digest="sha256-beta-plan",
        target="deploy", expected_base="main", policy_version="test.v1",
        evidence_refs=[beta_evidence["evidence_ref"]])
    beta.transition_intent(
        beta_intent, "waiting_decision", reason="operator review required")

    alpha_before = _tree_snapshot(alpha_root)
    beta_before = _tree_snapshot(beta_root)
    result = project_workspace((
        ProjectRegistration("alpha", "Alpha", alpha_root),
        ProjectRegistration("beta", "Beta", beta_root),
    ))
    projects = {row["project"]["project_id"]: row
                for row in result["projects"]}
    alpha_row, beta_row = projects["alpha"], projects["beta"]

    assert _by_id(alpha_row["linked_intents"]) == {alpha_intent}
    assert _by_id(alpha_row["standalone_intents"]) == {alpha_standalone}
    assert _by_id(beta_row["linked_intents"]) == {beta_intent}
    assert _by_id(beta_row["standalone_intents"]) == set()
    assert alpha_row["project"]["repository"] != beta_row["project"]["repository"]
    assert alpha_row["source"]["cursor"] == alpha.materialize().cursor
    assert beta_row["source"]["cursor"] == beta.materialize().cursor
    assert alpha_row["source"]["cursor"] != beta_row["source"]["cursor"]

    alpha_view = alpha_row["linked_intents"][0]
    assert alpha_view["state"] == "running"
    assert alpha_view["current_work"]["work_id"] == base_work["work_id"]
    assert alpha_view["blocker"] is None
    assert alpha_view["work_summary"] == {
        "by_state": {"running": 1, "queued": 1}, "queued_ready": 0, "queued_blocked": 1,
    }
    assert alpha_view["events_truncated"] is True
    assert alpha_view["current_revision_work_total"] == 2
    assert alpha_view["current_revision_work_omitted"] == 0
    work_by_id = {row["work_id"]: row
                  for row in alpha_view["current_revision_work"]}
    assert work_by_id[base_work["work_id"]]["state"] == "running"
    assert work_by_id[dependent_work["work_id"]]["dependencies_ready"] is False
    assert work_by_id[dependent_work["work_id"]]["blocked_by"] == [
        base_work["work_id"]]

    beta_view = beta_row["linked_intents"][0]
    assert beta_view["state"] == "waiting_decision"
    assert beta_view["current_revision_work_total"] == 0
    assert beta_view["current_revision_work_omitted"] == 0
    assert beta_view["pending_decision"]["gate_id"] == "gate-beta"
    assert beta_view["pending_decision"]["record_id"] == beta_gate["record_id"]
    assert beta_view["evidence"]["verified"][0]["record_id"] == (
        beta_evidence["evidence_ref"])
    assert beta_view["source_journal"] != alpha_view["source_journal"]
    assert alpha_before == _tree_snapshot(alpha_root)
    assert beta_before == _tree_snapshot(beta_root)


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
