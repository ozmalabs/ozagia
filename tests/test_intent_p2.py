"""P2 human-only journal changes and shared-view consistency."""
from __future__ import annotations

from pathlib import Path

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.project_backlog import project_backlog
from ozagia.core.project_work_changes import change_project_work, project_work_history


def _work(root: Path) -> tuple[OutcomeStore, str, str, str]:
    store = OutcomeStore(root)
    submitted = store.submit_intent("Release prep", intent_id="intent-p2")
    linked = store.link_project(submitted["intent_id"], "local")
    intent = store.materialize().intent(submitted["intent_id"])
    item = store.add_work(intent.intent_id, "Prepare release", revision_hash=intent.revision_hash,
                          project_ref="local", project_link_id=linked["link_id"], kind="task")
    return store, intent.intent_id, item["work_id"], intent.revision_hash


def test_changes_are_canonical_and_views_keep_shared_identity(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store, intent, work, revision = _work(root)
    registration = [ProjectRegistration("local", "Local", root)]
    initial = project_backlog(registration, project_id="local")
    row = initial["projects"][0]["groups"]["queued"][0]
    assert (row["intent_id"], row["work_id"], row["revision_hash"]) == (intent, work, revision)
    for operation, value in (("assign_person", "person:alice"), ("set_priority", "high"),
                             ("record_blocker", "Waiting for sign-off"),
                             ("attach_evidence", "evidence:build-1")):
        change_project_work(root, intent_id=intent, work_id=work,
                            expected_revision_hash=revision, actor="owner:alice",
                            operation=operation, value=value,
                            idempotency_key=f"p2-{operation}")
    history = project_work_history(root, intent_id=intent)
    assert len(history) == 4
    assert [item["kind"] for item in history] == [
        "project_work.person_assigned", "project_work.priority_set",
        "project_work.blocker_recorded", "project_work.evidence_attached"]
    assert all(event["data"]["revision_hash"] == revision for event in history)
    # All UI projections continue to read the same canonical work identity;
    # presentation filters do not alter journal state or create duplicate work.
    board = project_backlog(registration, project_id="local", group_by="kind")
    conversation = project_backlog(registration, project_id="local", group_by="state")
    assert board["projects"][0]["groups"]["task"][0]["work_id"] == work
    assert conversation["projects"][0]["groups"]["queued"][0]["work_id"] == work
    assert board["item_count"] == conversation["item_count"] == 1
    row = board["projects"][0]["groups"]["task"][0]
    assert (row["assignee"], row["priority"], row["blocker"], row["evidence_refs"]) == (
        "person:alice", "high", "Waiting for sign-off", ["evidence:build-1"])
    assert len(store.materialize().work) == 1


def test_stale_or_wrong_work_change_fails_without_write(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store, intent, work, revision = _work(root)
    journal = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError):
        change_project_work(root, intent_id=intent, work_id=work,
                            expected_revision_hash="0" * 64, actor="owner:alice",
                            operation="set_priority", value="high", idempotency_key="stale")
    with pytest.raises(ValueError):
        change_project_work(root, intent_id=intent, work_id="other",
                            expected_revision_hash=revision, actor="owner:alice",
                            operation="set_priority", value="high", idempotency_key="wrong")
    assert store.journal.read_bytes() == journal


def test_review_and_lifecycle_operations_are_not_invented(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    _, intent, work, revision = _work(root)
    with pytest.raises(ValueError, match="unsupported"):
        change_project_work(root, intent_id=intent, work_id=work,
                            expected_revision_hash=revision, actor="owner:alice",
                            operation="complete_review", value="approved",
                            idempotency_key="review")


def test_old_revision_events_do_not_bleed_into_current_backlog(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store, intent, work, old_revision = _work(root)
    change_project_work(root, intent_id=intent, work_id=work,
                        expected_revision_hash=old_revision, actor="owner:alice",
                        operation="set_priority", value="urgent", idempotency_key="old-priority")
    # A new intent revision makes the previous work and its events historical.
    store.revise_intent(intent, "Revised release prep", reason="scope update",
                        expected_revision=1)
    current_revision = store.materialize().intent(intent).revision_hash
    linked = store.materialize().project_links
    link_id = next(record.payload["link_id"] for record in linked.values()
                   if record.intent_id == intent)
    item = store.add_work(intent, "Current release prep", revision_hash=current_revision,
                          project_ref="local", project_link_id=link_id, kind="task")
    # Project history and backlog both exclude the old-revision field event.
    history = project_work_history(root, intent_id=intent)
    assert history == []
    view = project_backlog([ProjectRegistration("local", "Local", root)], project_id="local")
    rows = [row for group in view["projects"][0]["groups"].values() for row in group]
    assert len(rows) == 1 and rows[0]["work_id"] == item["work_id"]
    assert rows[0]["priority"] is None
