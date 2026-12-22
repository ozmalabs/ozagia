"""P0: exercise existing human-only project records on disposable state."""
from __future__ import annotations

import json
from pathlib import Path

from ozagia import console
from ozagia.core.outcomes import OutcomeStore


FIXTURE = Path(__file__).parent / "fixtures" / "intent_p0.json"


def test_p0_fixture_maps_only_operations_that_exist(tmp_path: Path) -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["schema"] == "ozagia.intent.p0.fixture.v1"
    assert fixture["safety"]["model_calls"] is False
    assert fixture["safety"]["worker_dispatch"] is False

    root = tmp_path / "disposable-project"
    root.mkdir()
    server = console.create_server(root, port=0)
    store = OutcomeStore(root)
    submitted = store.submit_intent(
        fixture["scenario"]["request"], criteria=fixture["scenario"]["criteria"],
        intent_id=fixture["scenario"]["intent_id"], idempotency_key="p0-submit")
    linked = store.link_project(
        submitted["intent_id"], fixture["scenario"]["project_id"],
        idempotency_key="p0-link")
    current = store.materialize().intent(submitted["intent_id"])
    work = store.add_work(
        current.intent_id, "Prepare release checklist",
        revision_hash=current.revision_hash, project_ref="local",
        project_link_id=linked["link_id"], kind="task",
        idempotency_key="p0-work")

    # Human-only workflow remains unassigned/queued: none of the worker APIs are called.
    state = store.materialize()
    assert state.work[work["work_id"]].state == "queued"
    assert not state.attempts
    assert state.work[work["work_id"]].details == {}
    assert state.work[work["work_id"]].to_dict().get("assignee") is None
    assert "priority" not in state.work[work["work_id"]].to_dict()
    assert server.state.root == root

    # Read projections are derived from the same canonical journal and do not mutate it.
    before = store.journal.read_bytes()
    snapshot = store.read_snapshot()
    assert snapshot.intent(current.intent_id).intent_id == fixture["scenario"]["intent_id"]
    assert store.journal.read_bytes() == before


def test_p0_fixture_does_not_claim_human_board_fields_exist() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    missing = fixture["unsupported_or_not_equivalent"]
    assert all(key in missing for key in (
        "human_assignment", "priority", "blocker", "review"))
    assert "queue-attempt" in missing["human_assignment"]
