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


def _ready_row(
    *,
    project_id: str = "alpha",
    intent_id: str = "intent-1",
    work_id: str = "work-1",
    priority: str | None = "normal",
    due_date: str | None = "2026-01-02",
    **overrides,
) -> dict:
    row = {
        "kind": "task",
        "state": "queued",
        "blocked": False,
        "dependencies_ready": True,
        "priority": priority,
        "due_date": due_date,
        "project_id": project_id,
        "intent_id": intent_id,
        "work_id": work_id,
    }
    row.update(overrides)
    return row


def _rank(rows, **kwargs):
    from ozagia.core.project_backlog import rank_ready_work

    return rank_ready_work(rows, **kwargs)


def _scoped(rows: list[dict]) -> list[tuple[str, str, str]]:
    return [(row["project_id"], row["intent_id"], row["work_id"]) for row in rows]


def test_rank_ready_work_orders_across_projects_and_returns_originals_without_mutation() -> None:
    import copy

    rows = [
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-low",
                   priority="low", due_date="2025-01-01"),
        _ready_row(project_id="beta", intent_id="intent-1", work_id="work-shared",
                   priority="urgent", due_date="2026-02-01"),
        _ready_row(project_id="alpha", intent_id="intent-2", work_id="work-high",
                   priority="high", due_date="2026-01-01"),
        _ready_row(project_id="beta", intent_id="intent-1", work_id="work-none",
                   priority=None, due_date="2026-01-10"),
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-shared",
                   priority="urgent", due_date="2026-02-01"),
        _ready_row(project_id="beta", intent_id="intent-1", work_id="work-early",
                   priority="urgent", due_date="2025-12-31"),
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-normal",
                   priority="normal", due_date="2026-01-15"),
    ]
    before = copy.deepcopy(rows)
    input_order = list(rows)

    result = _rank(rows)

    # Priority first, then due_date, then project_id. The same work_id in
    # two projects is distinct and both rows are retained.
    assert _scoped(result) == [
        ("beta", "intent-1", "work-early"),
        ("alpha", "intent-1", "work-shared"),
        ("beta", "intent-1", "work-shared"),
        ("alpha", "intent-2", "work-high"),
        ("beta", "intent-1", "work-none"),
        ("alpha", "intent-1", "work-normal"),
    ]
    assert result[0] is input_order[5]
    assert result[1] is input_order[4]
    assert result[2] is input_order[1]
    assert rows == before
    assert rows == input_order


def test_rank_ready_work_filters_only_literal_ready_queued_tasks() -> None:
    eligible = _ready_row(work_id="work-eligible")
    rows = [
        _ready_row(work_id="work-blocked-urgent", priority="urgent",
                   due_date="2025-01-01", blocked=True),
        _ready_row(work_id="work-blocked-zero", blocked=0),
        _ready_row(work_id="work-blocked-none", blocked=None),
        _ready_row(work_id="work-blocked-string", blocked="false"),
        _ready_row(work_id="work-deps-false", dependencies_ready=False),
        _ready_row(work_id="work-deps-one", dependencies_ready=1),
        _ready_row(work_id="work-deps-string", dependencies_ready="true"),
        _ready_row(work_id="work-deps-none", dependencies_ready=None),
        _ready_row(work_id="work-kind-note", kind="note"),
        _ready_row(work_id="work-kind-decision", kind="decision"),
        _ready_row(work_id="work-state-running", state="running"),
        _ready_row(work_id="work-state-done", state="done"),
        eligible,
    ]

    assert _rank(rows) == [eligible]


def test_rank_ready_work_none_priority_is_normal_and_none_due_date_is_last() -> None:
    rows = [
        _ready_row(work_id="work-normal-no-due", priority="normal", due_date=None),
        _ready_row(work_id="work-low", priority="low", due_date="2025-01-01"),
        _ready_row(work_id="work-none-priority", priority=None, due_date="2026-01-10"),
        _ready_row(work_id="work-normal-due", priority="normal", due_date="2026-01-05"),
        _ready_row(work_id="work-none-priority-no-due", priority=None, due_date=None),
    ]

    assert [row["work_id"] for row in _rank(rows)] == [
        "work-normal-due",
        "work-none-priority",
        "work-none-priority-no-due",
        "work-normal-no-due",
        "work-low",
    ]


def test_rank_ready_work_tie_breaks_lexically_by_project_intent_and_work() -> None:
    rows = [
        _ready_row(project_id="beta", intent_id="intent-a", work_id="work-a",
                   priority="high", due_date=None),
        _ready_row(project_id="alpha", intent_id="intent-b", work_id="work-a",
                   priority="high", due_date=None),
        _ready_row(project_id="alpha", intent_id="intent-a", work_id="work-z",
                   priority="high", due_date=None),
        _ready_row(project_id="alpha", intent_id="intent-a", work_id="work-a",
                   priority="high", due_date=None),
    ]

    assert _scoped(_rank(rows)) == [
        ("alpha", "intent-a", "work-a"),
        ("alpha", "intent-a", "work-z"),
        ("alpha", "intent-b", "work-a"),
        ("beta", "intent-a", "work-a"),
    ]


def test_rank_ready_work_limits_default_and_explicit() -> None:
    rows = [
        _ready_row(work_id=f"work-{index}", due_date=f"2026-01-{index:02d}")
        for index in range(1, 9)
    ]

    assert [row["work_id"] for row in _rank(rows)] == [
        f"work-{index}" for index in range(1, 7)
    ]
    assert [row["work_id"] for row in _rank(rows, limit=1)] == ["work-1"]
    assert [row["work_id"] for row in _rank(rows, limit=3)] == [
        "work-1", "work-2", "work-3"]
    assert len(_rank(rows, limit=6)) == 6
    assert _rank([]) == []


def test_rank_ready_work_rejects_duplicate_scoped_triples() -> None:
    rows = [
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-1",
                   due_date="2026-01-01"),
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-1",
                   due_date="2026-01-02"),
    ]
    with pytest.raises(ValueError):
        _rank(rows)

    # Same work_id under a different project or intent is not a duplicate.
    distinct = [
        _ready_row(project_id="alpha", intent_id="intent-1", work_id="work-1"),
        _ready_row(project_id="beta", intent_id="intent-1", work_id="work-1"),
        _ready_row(project_id="alpha", intent_id="intent-2", work_id="work-1"),
    ]
    assert len(_rank(distinct)) == 3


@pytest.mark.parametrize("priority", ["critical", "Urgent", "URGENT", "", "medium"])
def test_rank_ready_work_rejects_unknown_priorities(priority) -> None:
    with pytest.raises(ValueError):
        _rank([_ready_row(priority=priority)])


@pytest.mark.parametrize(
    "limit", [0, 7, -1, 100, 2.0, "2", None, True, False],
)
def test_rank_ready_work_rejects_invalid_limits(limit) -> None:
    with pytest.raises(ValueError):
        _rank([_ready_row()], limit=limit)


def test_rank_ready_work_limit_is_keyword_only() -> None:
    from ozagia.core.project_backlog import rank_ready_work

    with pytest.raises(TypeError):
        rank_ready_work([_ready_row()], 1)


def test_rank_ready_work_rejects_invalid_calendar_date():
    with pytest.raises(ValueError):
        _rank([_ready_row(due_date="2026-02-30")])


def _decompose(outcomes):
    from ozagia.core.project_backlog import decompose_roadmap

    return decompose_roadmap(outcomes)


def _roadmap_outcome(outcome_id, *, project="alpha", description=None,
                     depends_on=()):
    return {
        "id": outcome_id,
        "project": project,
        "description": (
            f"Outcome {outcome_id}" if description is None else description
        ),
        "depends_on": tuple(depends_on),
    }


def _task_ids(tasks):
    return [task["id"] for task in tasks]


def _tasks_by_id(tasks):
    return {task["id"]: task for task in tasks}


def _assert_task_shape(tasks, outcomes):
    by_outcome_id = {outcome["id"]: outcome for outcome in outcomes}
    assert isinstance(tasks, tuple)
    assert len(tasks) == 3 * len(outcomes)
    seen = set()
    for task in tasks:
        assert set(task) == {"id", "project", "description", "phase",
                             "depends_on"}
        assert task["phase"] in {"implement", "test", "review"}
        outcome_id, separator, phase = task["id"].rpartition(":")
        assert separator == ":"
        assert phase == task["phase"]
        assert outcome_id in by_outcome_id
        assert task["project"] == by_outcome_id[outcome_id]["project"]
        assert isinstance(task["description"], str)
        assert task["description"].strip()
        assert isinstance(task["depends_on"], tuple)
        assert len(set(task["depends_on"])) == len(task["depends_on"])
        assert task["id"] not in task["depends_on"]
        assert task["id"] not in seen
        seen.add(task["id"])
    assert seen == {
        f"{outcome['id']}:{phase}"
        for outcome in outcomes
        for phase in ("implement", "test", "review")
    }


def _assert_lexical_ready_waves(tasks):
    import graphlib

    sorter = graphlib.TopologicalSorter()
    for task in tasks:
        sorter.add(task["id"], *task["depends_on"])
    expected = []
    sorter.prepare()
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        expected.extend(ready)
        sorter.done(*ready)
    assert _task_ids(tasks) == expected


def test_decompose_single_outcome_generates_implement_test_then_review():
    outcomes = [_roadmap_outcome("a", project="alpha",
                                 description="Build thing")]

    result = _decompose(outcomes)

    assert _task_ids(result) == ["a:implement", "a:test", "a:review"]
    by_id = _tasks_by_id(result)
    assert by_id["a:implement"]["depends_on"] == ()
    assert by_id["a:test"]["depends_on"] == ()
    assert by_id["a:review"]["depends_on"] == ("a:implement", "a:test")
    assert all(task["project"] == "alpha" for task in result)
    _assert_task_shape(result, outcomes)
    _assert_lexical_ready_waves(result)


def test_decompose_independent_outcomes_use_lexical_ready_waves():
    import copy

    outcomes = [
        _roadmap_outcome("c", project="gamma"),
        _roadmap_outcome("a", project="alpha"),
        _roadmap_outcome("b", project="beta"),
    ]
    before = copy.deepcopy(outcomes)

    result = _decompose(outcomes)

    assert _task_ids(result) == [
        "a:implement", "a:test",
        "b:implement", "b:test",
        "c:implement", "c:test",
        "a:review", "b:review", "c:review",
    ]
    assert outcomes == before
    _assert_task_shape(result, outcomes)
    _assert_lexical_ready_waves(result)


def test_decompose_chain_waits_for_prerequisite_review():
    outcomes = [
        _roadmap_outcome("c", depends_on=("b",)),
        _roadmap_outcome("b", depends_on=("a",)),
        _roadmap_outcome("a"),
    ]

    result = _decompose(outcomes)

    assert _task_ids(result) == [
        "a:implement", "a:test", "a:review",
        "b:implement", "b:test", "b:review",
        "c:implement", "c:test", "c:review",
    ]
    by_id = _tasks_by_id(result)
    assert by_id["b:implement"]["depends_on"] == ("a:review",)
    assert by_id["b:test"]["depends_on"] == ("a:review",)
    assert by_id["c:implement"]["depends_on"] == ("b:review",)
    assert by_id["c:test"]["depends_on"] == ("b:review",)
    assert by_id["b:review"]["depends_on"] == ("b:implement", "b:test")
    assert by_id["c:review"]["depends_on"] == ("c:implement", "c:test")
    _assert_task_shape(result, outcomes)
    _assert_lexical_ready_waves(result)


def test_decompose_diamond_waits_for_both_prerequisites():
    outcomes = [
        _roadmap_outcome("d", depends_on=("b", "c")),
        _roadmap_outcome("c", depends_on=("a",)),
        _roadmap_outcome("a"),
        _roadmap_outcome("b", depends_on=("a",)),
    ]

    result = _decompose(outcomes)

    assert _task_ids(result) == [
        "a:implement", "a:test", "a:review",
        "b:implement", "b:test", "c:implement", "c:test",
        "b:review", "c:review",
        "d:implement", "d:test", "d:review",
    ]
    by_id = _tasks_by_id(result)
    assert by_id["b:implement"]["depends_on"] == ("a:review",)
    assert by_id["b:test"]["depends_on"] == ("a:review",)
    assert by_id["c:implement"]["depends_on"] == ("a:review",)
    assert by_id["c:test"]["depends_on"] == ("a:review",)
    assert by_id["d:implement"]["depends_on"] == ("b:review", "c:review")
    assert by_id["d:test"]["depends_on"] == ("b:review", "c:review")
    assert by_id["d:review"]["depends_on"] == ("d:implement", "d:test")
    _assert_task_shape(result, outcomes)
    _assert_lexical_ready_waves(result)


def test_decompose_lexical_waves_do_not_interleave_newly_ready_tasks():
    outcomes = [
        _roadmap_outcome("m", depends_on=("a",)),
        _roadmap_outcome("z"),
        _roadmap_outcome("a"),
    ]

    result = _decompose(outcomes)

    # a:review becomes ready after a:implement/a:test, but the whole
    # first wave (including z) must be emitted before it.
    assert _task_ids(result) == [
        "a:implement", "a:test", "z:implement", "z:test",
        "a:review", "z:review",
        "m:implement", "m:test", "m:review",
    ]
    _assert_lexical_ready_waves(result)


def test_decompose_accepts_64_outcomes():
    outcomes = [_roadmap_outcome(f"o{i:02d}") for i in range(64)]

    result = _decompose(outcomes)

    assert len(result) == 192
    _assert_task_shape(result, outcomes)
    _assert_lexical_ready_waves(result)


def test_decompose_rejects_cycles():
    cycles = [
        [_roadmap_outcome("a", depends_on=("a",))],
        [
            _roadmap_outcome("a", depends_on=("b",)),
            _roadmap_outcome("b", depends_on=("a",)),
        ],
        [
            _roadmap_outcome("a", depends_on=("c",)),
            _roadmap_outcome("b", depends_on=("a",)),
            _roadmap_outcome("c", depends_on=("b",)),
        ],
        [
            _roadmap_outcome("a", depends_on=("d",)),
            _roadmap_outcome("b", depends_on=("a",)),
            _roadmap_outcome("c", depends_on=("a",)),
            _roadmap_outcome("d", depends_on=("b", "c")),
        ],
    ]
    for bad in cycles:
        with pytest.raises(ValueError):
            _decompose(bad)


def test_decompose_rejects_malformed_inputs():
    def _raw(**overrides):
        outcome = _roadmap_outcome("a")
        outcome.update(overrides)
        return outcome

    cases = [
        None,
        "a",
        42,
        (_roadmap_outcome("a"),),
        [],
        [_roadmap_outcome(f"o{i}") for i in range(65)],
        ["not-a-dict"],
        [None],
        [[]],
        [{key: value for key, value in _roadmap_outcome("a").items()
          if key != "description"}],
        [{**_roadmap_outcome("a"), "extra": 1}],
        [_raw(id="")],
        [_raw(id=1)],
        [_raw(id=None)],
        [_raw(id=True)],
        [_raw(project="")],
        [_raw(project=1)],
        [_raw(project=None)],
        [_raw(description="")],
        [_raw(description="   ")],
        [_raw(description=123)],
        [_raw(description=None)],
        [{**_roadmap_outcome("b"), "depends_on": ["a"]}],
        [{**_roadmap_outcome("b"), "depends_on": "a"}],
        [{**_roadmap_outcome("b"), "depends_on": None}],
        [{**_roadmap_outcome("b"), "depends_on": {"a"}}],
        [_roadmap_outcome("a"), _roadmap_outcome("b", depends_on=("a", "a"))],
        [_roadmap_outcome("a"), _roadmap_outcome("b", depends_on=(1,))],
        [_roadmap_outcome("a"), _roadmap_outcome("b", depends_on=("",))],
        [_roadmap_outcome("b", depends_on=("missing",))],
        [_roadmap_outcome("a"), _roadmap_outcome("a")],
        [
            _roadmap_outcome("a"),
            _roadmap_outcome("b", depends_on=("a",)),
            _roadmap_outcome("b", depends_on=("a",)),
        ],
    ]
    for bad in cases:
        with pytest.raises(ValueError):
            _decompose(bad)
