from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.native_projects import demo_controller, local_controller


@pytest.fixture
def board():
    with ExitStack() as stack:
        controller = demo_controller(stack)
        controller.open("review")
        yield controller


def commit(board, *steps):
    for step in steps:
        store = board._acceptance.store
        before = store.materialize().cursor
        preview = board.open(step)
        assert [r["id"] for r in preview["rows"]] == ["cancel", "approve"]
        assert store.materialize().cursor == before
        board.open("approve")
        assert store.materialize().cursor == before + 1


STEPS = ("human:start", "human:verify", "human:review", "human:complete")


def test_explicit_human_delivery_and_dependency(board):
    store = board._acceptance.store
    commit(board, "assign:editor", "clear_blocker")
    board.open("human:start")
    board.open("cancel")
    assert store.materialize().work["review"].state == "queued"
    commit(board, *STEPS[:3])
    state = store.materialize()
    assert state.work["review"].state == "running"
    start, evidence, review = state.records[-3:]
    assert start.payload["from_state"] == "queued" and start.payload["to_state"] == "running"
    assert evidence.record_id in state.evidence and evidence.payload["refs"] == [start.record_id]
    assert start.actor == evidence.actor != review.actor
    assert review.payload["kind"] == "project_work.artifact_approved"
    assert review.payload["data"]["refs"] == [start.record_id, evidence.record_id]
    assert evidence.payload["artifact_digest"] == board._acceptance.artifacts["review"][1]
    assert "Review recorded" in str(board.open("done"))
    board.back()
    assert evidence.payload["artifact_digest"] in str(board.open(STEPS[-1]))
    board.open("approve")
    state = store.materialize()
    last = state.records[-1]
    assert last.actor == review.actor and review.record_id in last.payload["reason"]
    assert last.payload["from_state"] == "running" and last.payload["to_state"] == "completed"
    assert "artifact_approved" in str(board.open("history"))
    board.back()
    board.back()
    assert "waiting for" not in str(board.open("release"))
    commit(board, "assign:editor", *STEPS)
    replay = OutcomeStore(board._root / "project").materialize()
    assert all(work.state == "completed" for work in replay.work.values())
    assert len(replay.evidence) == 2 and not replay.attempts and not replay.inference_requests


def test_manual_and_dependency_blockers_and_no_shortcuts(board):
    owner = board._acceptance
    with pytest.raises(PermissionError, match="Assign"):
        board.open("human:start")
    commit(board, "assign:editor")
    with pytest.raises(ValueError, match="blocker"):
        board.open("human:start")
    board.back()
    board.open("release")
    commit(board, "assign:editor")
    before = owner.store.journal.read_bytes()
    with pytest.raises(ValueError, match="dependencies"):
        board.open("human:start")
    with pytest.raises(ValueError, match="state"):
        owner.preview(owner.reviewer, "review", "complete")
    assert owner.store.journal.read_bytes() == before


def test_untrusted_start_evidence_and_review_have_no_authority(board):
    owner = board._acceptance
    store = owner.store
    commit(board, "assign:editor", "clear_blocker", "human:start")
    start = store.materialize().records[-1]
    fake = store.record_evidence(
        "publish",
        source="human_task_artifact",
        coverage="review",
        actor=start.actor,
        method="pinned_sha256",
        refs=[start.record_id],
        artifact_digest=owner.artifacts["review"][1],
    )
    with pytest.raises(ValueError, match="receipt"):
        board.open("human:review")
    commit(board, "human:verify")
    store.append_event(
        "publish",
        "project_work.artifact_approved",
        {
            "work_id": "review",
            "revision_hash": owner.revision,
            "refs": [start.record_id, fake["evidence_ref"]],
            "artifact_digest": owner.artifacts["review"][1],
        },
        actor="oidc:auditor@https://example.invalid",
    )
    with pytest.raises(ValueError, match="receipt"):
        board.open("human:complete")
    assert store.materialize().work["review"].state == "running"


def test_raw_running_transition_cannot_substitute_for_approved_start(board):
    commit(board, "assign:editor", "clear_blocker")
    board._acceptance.store.transition_work("publish", "review", "running")
    with pytest.raises(ValueError, match="receipt"):
        board.open("human:verify")


def test_review_actor_exact_preview_and_role_rechecked(board):
    owner = board._acceptance
    commit(board, "assign:editor", "clear_blocker", *STEPS[:2])
    before = owner.store.journal.read_bytes()
    with pytest.raises(PermissionError):
        owner.preview(owner.worker, "review", "review")
    proposal = owner.preview(owner.reviewer, "review", "review")
    token = proposal["approval_token"]
    with pytest.raises(PermissionError):
        owner.approve(owner.worker, proposal, token)
    with pytest.raises(PermissionError):
        owner.approve(owner.reviewer, {**proposal, "value": "edited"}, token)
    access.revoke(board._root, *owner.reviewer, "launch", actor="local-operator")
    with pytest.raises(PermissionError):
        owner.approve(owner.reviewer, proposal, token)
    assert owner.store.journal.read_bytes() == before


@pytest.mark.parametrize("index", [1, 2, 3])
def test_rehash_at_each_approval(board, index):
    owner = board._acceptance
    commit(board, "assign:editor", "clear_blocker", *STEPS[:index])
    board.open(STEPS[index])
    before = owner.store.journal.read_bytes()
    path, _ = owner.artifacts["review"]
    path.write_bytes(b"replacement")
    with pytest.raises(ValueError, match="pinned"):
        board.open("approve")
    path.unlink()
    with pytest.raises(ValueError, match="unavailable"):
        board.open(STEPS[index])
    assert owner.store.journal.read_bytes() == before


@pytest.mark.parametrize("index", range(4))
def test_race_before_lock_rejects_every_operation(board, index, monkeypatch):
    store = board._acceptance.store
    commit(board, "assign:editor", "clear_blocker", *STEPS[:index])
    board.open(STEPS[index])
    original = store._execute
    before = store.materialize().cursor

    def race(*args, **kwargs):
        OutcomeStore(board._root / "project").submit_intent("Competing append", intent_id="race")
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_execute", race)
    with pytest.raises(OutcomeStaleError, match="cursor"):
        board.open("approve")
    state = store.materialize()
    assert state.cursor == before + 1 and state.records[-1].intent_id == "race"
    assert state.work["review"].state == ("running" if index else "queued")


def test_review_invalidated_even_after_blocker_resolution(board):
    commit(board, "assign:editor", "clear_blocker", *STEPS[:3], "block")
    with pytest.raises(ValueError, match="blocker"):
        board.open("human:complete")
    commit(board, "clear_blocker")
    with pytest.raises(ValueError, match="receipt"):
        board.open("human:complete")
    commit(board, *STEPS[1:])


def test_demo_input_only_and_guarded_commit(board):
    store = board._acceptance.store
    local = local_controller(board._root, "launch")
    local.open("review")
    before = store.journal.read_bytes()
    for key in ("due:custom", "milestone:custom", "block:custom", "clear:custom", *STEPS):
        with pytest.raises(ValueError):
            local.open(key)
    with pytest.raises(ValueError):
        local.submit("text")
    assert board.open("due:custom")["input"] == {"label": "Due date (YYYY-MM-DD)", "value": ""}
    for value in ("", "a\nb", "x" * 1025, "2027-02-29"):
        with pytest.raises(ValueError):
            board.submit(value)
    board.submit("2028-02-29")
    board.open("cancel")
    assert store.journal.read_bytes() == before
    for key, value in (
        ("due:custom", "2028-02-29"),
        ("milestone:custom", "Final review"),
        ("block:custom", "Wait for comments"),
        ("clear:custom", "Comments resolved"),
    ):
        assert "input" in board.open(key)
        assert value in str(board.submit(value))
        assert value in str(board.open("approve"))
    assert board.open("milestone:custom")["input"]["value"] == "Final review"
    store.submit_intent("Concurrent edit", intent_id="other")
    with pytest.raises(ValueError, match="reopen"):
        board.submit("Another milestone")
