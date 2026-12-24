from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeTransitionError
from ozagia.native_projects import demo_controller, local_controller
from ozagia.project_work_owner import preview_project_work_change


def test_reference_and_assignment_do_not_establish_acceptance():
    with ExitStack() as stack:
        board = demo_controller(stack)
        store = OutcomeStore(board._root / "project")
        assert board.view()["searchable"] is True
        assert "searchable" not in board.open("review")
        assert "searchable" not in board.open("evidence")
        board.open("approve")
        assert not store.materialize().evidence
        before = store.journal.read_bytes()
        drill = board.open("done")
        assert "searchable" not in drill
        rows = {row["id"]: row for row in drill["rows"]}
        assert "Recorded blocker" in rows["return"]["detail"]
        assert "2 attached references" in rows["corroboration"]["detail"]
        for operation in ("review_work", "complete_work"):
            assert f"Owner refused {operation}" in rows[operation]["detail"]
        with pytest.raises(ValueError, match="unavailable"):
            board.open("approve")
        board.back()
        assert board.back()["searchable"] is True
        assert "searchable" not in board.open("/group")
        board.open("blocked")
        board.open("release")
        assert "Unfinished dependencies" in str(board.open("done"))
        state = store.materialize()
        assert not state.attempts
        assert all(item.state == "queued" for item in state.work.values())
        assert store.journal.read_bytes() == before


def test_distinct_contributor_cannot_clear_without_reason_review_or_accept():
    with ExitStack() as stack:
        board = demo_controller(stack)
        owner = board._root
        store = OutcomeStore(owner / "project")
        auditor = ("https://example.invalid", "auditor")
        access.grant(owner, *auditor, "launch", "contributor", actor="local-operator")
        before = store.journal.read_bytes()
        for operation, value, refusal in (
            ("record_blocker", "", "non-empty"),
            ("clear_blocker", "  ", "resolution"),
            ("review_work", "Checked checklist-1", "unsupported"),
            ("complete_work", "Accepted", "unsupported"),
        ):
            with pytest.raises(ValueError, match=refusal):
                preview_project_work_change(
                    owner,
                    project_id="launch",
                    principal=auditor,
                    intent_id="publish",
                    work_id="review",
                    operation=operation,
                    value=value,
                )
        with pytest.raises(OutcomeTransitionError, match="queued to completed"):
            store.transition_work(
                "publish",
                "review",
                "completed",
                expected_state="queued",
                expected_revision_hash=store.materialize().intent("publish").revision_hash,
            )
        local = local_controller(owner, "launch")
        assert local.view()["searchable"] is True
        local.open("review")
        assert [row["id"] for row in local.open("done")["rows"]] == ["return"]
        assert store.journal.read_bytes() == before
