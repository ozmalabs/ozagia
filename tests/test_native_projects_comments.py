from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.native_projects import _EDITOR, demo_controller, local_controller


@pytest.fixture
def demo():
    with ExitStack() as stack:
        board = demo_controller(stack)
        board.open("review")
        yield board, OutcomeStore(board._root / "project")


def test_exact_comment_and_scoped_history(demo):
    board, store = demo
    before = store.journal.read_bytes()
    assert board.open("comment:custom")["input"]["value"] == ""
    for invalid in (None, True, "", " outer", "tail ", "a\nb", "\u202e", "a" * 1025):
        with pytest.raises(ValueError):
            board.submit(invalid)
    text = "Review café • 2  spaces"
    review = board.submit(text)
    assert [r["id"] for r in review["rows"]] == ["cancel", "approve"]
    assert text in review["rows"][1]["label"]
    assert "launch/publish/review" in review["rows"][1]["detail"]
    board.open("cancel")
    board.open("comment:custom")
    board.submit(text)
    board.back()
    assert store.journal.read_bytes() == before
    cursor = store.materialize().cursor
    for body in (text, "Second note"):
        board.open("comment:custom")
        board.submit(body)
        board.open("approve")
        with pytest.raises(ValueError):
            board.open("approve")
    state = store.materialize()
    assert state.cursor == cursor + 2 and not state.attempts and not state.evidence
    assert state.records[-1].payload["kind"] == "project_work.comment_added"
    assert state.records[-1].payload["data"]["comment"] == "Second note"
    board.open("reopen")
    board.back()
    rows = board.open("history")["rows"]
    assert rows[0]["detail"].endswith("Second note")
    assert rows[1]["detail"].endswith(text)
    assert "oidc:editor" in rows[1]["detail"] and "UTC" in rows[1]["detail"]
    board.back()
    assert text not in str(board.back())
    board.open("release")
    assert text not in str(board.open("history"))


def test_local_comments_inaccessible_and_malformed_history_hidden(demo):
    board, store = demo
    board.open("comment:custom")
    board.submit("Private note")
    board.open("approve")
    data = store.materialize().records[-1].payload["data"]
    for changes in (
        {"project_id": "foreign"},
        {"project_link_id": "other"},
        {"extra": "payload"},
        {"comment": "hidden\nunsafe"},
        {"schema": None},
    ):
        store.append_event(
            "publish", "project_work.comment_added", {**data, "comment": "hidden", **changes}
        )
    assert "hidden" not in str(board.open("history"))
    before = store.journal.read_bytes()
    local = local_controller(board._root, "launch")
    assert "comment:custom" not in str(local.open("review"))
    for action in ("comment:custom", "approve"):
        with pytest.raises(ValueError):
            local.open(action)
    with pytest.raises(ValueError):
        local.submit("no")
    assert "Private note" not in str(local.open("history"))
    access.revoke(board._root, *_EDITOR, "launch", actor="operator")
    assert "Private note" not in str(board.view())
    assert store.journal.read_bytes() == before


def test_edit_cursor_and_permission(demo):
    board, store = demo
    board.open("comment:custom")
    store.append_event("publish", "demo.changed")
    before = store.journal.read_bytes()
    with pytest.raises(ValueError, match="changed"):
        board.submit("old")
    board.back()
    board.open("comment:custom")
    access.revoke(board._root, *_EDITOR, "launch", actor="operator")
    with pytest.raises(PermissionError):
        board.submit("no")
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize("change", ["append", "revoke", "regrant", "tamper"])
def test_guard_at_append(demo, monkeypatch, change):
    board, store = demo
    board.open("comment:custom")
    board.submit("Exact text")
    original = OutcomeStore.append_event
    before = store.materialize().cursor

    def race(self, *args, **kwargs):
        if change == "append":
            original(store, "publish", "demo.changed")
        elif change in ("revoke", "regrant"):
            access.revoke(board._root, *_EDITOR, "launch", actor="operator")
            if change == "regrant":
                access.grant(board._root, *_EDITOR, "launch", "contributor", actor="operator")
        else:
            args[2]["comment"] = "Changed"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(OutcomeStore, "append_event", race)
    with pytest.raises(OutcomeStaleError if change == "append" else PermissionError):
        board.open("approve")
    assert store.materialize().cursor == before + (change == "append")
