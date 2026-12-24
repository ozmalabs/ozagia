from contextlib import ExitStack

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.project_work_changes import change_project_work, project_work_history
from ozagia.native_projects import demo_controller, local_controller, planning_view
from ozagia.project_work_owner import preview_project_work_change


@pytest.fixture
def board():
    with ExitStack() as stack:
        yield demo_controller(stack)


def preview(board, operation, value, work="review"):
    return preview_project_work_change(
        board._root,
        project_id="launch",
        principal=("https://example.invalid", "editor"),
        intent_id="publish",
        work_id=work,
        operation=operation,
        value=value,
    )


def test_validate_at_preview_and_write(board):
    store = OutcomeStore(board._root / "project")
    revision = store.materialize().intent("publish").revision_hash
    before = store.journal.read_bytes()
    for operation, values in (
        ("set_due_date", (None, True, "2027-02-29", "20270101", "2027-W01-5", "2027-01-01T00:00Z")),
        ("set_milestone", ([], "", " ", "x" * 129, "a\nb", "a\u202eb")),
        ("clear_blocker", (None, "", "  ", "\u200b", "x" * 2001)),
    ):
        for value in values:
            with pytest.raises(ValueError):
                preview(board, operation, value)
            with pytest.raises(ValueError):
                change_project_work(
                    board._root / "project",
                    intent_id="publish",
                    work_id="review",
                    expected_revision_hash=revision,
                    actor="editor",
                    operation=operation,
                    value=value,
                    idempotency_key="invalid",
                )
    assert preview(board, "set_due_date", "2028-02-29")["value"] == "2028-02-29"
    with pytest.raises(OutcomeStaleError, match="no active"):
        preview(board, "clear_blocker", "Reviewed", "release")
    assert store.journal.read_bytes() == before


def test_resolution_rechecks_cursor_and_preserves_dependencies(board):
    store = OutcomeStore(board._root / "project")
    board.open("review")
    assert "Awaiting accessibility" in str(board.open("clear_blocker"))
    revision = store.materialize().intent("publish").revision_hash
    change_project_work(
        board._root / "project",
        intent_id="publish",
        work_id="review",
        expected_revision_hash=revision,
        actor="editor",
        operation="record_blocker",
        value="New blocker",
        idempotency_key="new",
    )
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError, match="cursor"):
        board.open("approve")
    assert store.journal.read_bytes() == before
    board.open("clear_blocker")
    assert "resolution:" in str(board.open("approve"))
    with pytest.raises(OutcomeStaleError, match="no active"):
        preview(board, "clear_blocker", "Already resolved")
    board.back()
    board.open("release")
    for action in ("block", "clear_blocker"):
        board.open(action)
        board.open("approve")
    rows = planning_view(board._root, "launch", group_by="blocked", blocked=True)["rows"]
    assert [row["id"] for row in rows] == ["release"]
    assert "waiting for: review" in rows[0]["detail"]
    assert "Recorded blocker" not in str(board.open("done"))
    assert not store.materialize().attempts


def test_schedule_timeline_and_local_readback(board):
    store = OutcomeStore(board._root / "project")
    assert [r["id"] for r in board.view()["rows"][:2]] == ["release", "review"]
    board.open("review")
    for action in ("due:2027-02-01", "milestone:Draft", "due:2027-01-08"):
        before = store.journal.read_bytes()
        board.open(action)
        assert store.journal.read_bytes() == before
        board.open("approve")
    assert "due_date_set" in str(board.open("history"))
    history = project_work_history(board._root / "project", intent_id="publish")
    assert history[-1]["data"]["due_date"] == "2027-01-08"
    local = local_controller(board._root, "launch", group_by="milestone")
    before = store.journal.read_bytes()
    assert "Draft" in str(local.view())
    local.open("/group")
    timeline = local.open("timeline")
    assert "searchable" not in timeline
    assert [r["id"] for r in timeline["rows"]] == ["review", "release"]
    assert "2027-01-08 · Draft" in timeline["rows"][0]["label"]
    assert "Unscheduled" in timeline["rows"][1]["label"]
    local.open("review")
    for action in ("clear_blocker", "milestone:Launch", "due:2027-02-01"):
        with pytest.raises(ValueError):
            local.open(action)
    assert local.back()["focus"] == "review"
    assert local.back()["layout"] == "board"
    assert store.journal.read_bytes() == before
