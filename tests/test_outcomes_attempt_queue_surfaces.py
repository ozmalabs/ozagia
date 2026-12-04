from __future__ import annotations

import json

import pytest

from ozagia.core.outcomes.errors import OutcomeStaleError, OutcomeTransitionError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia.outcomes_cli import main as outcomes_main


def _tools(store):
    return {spec["name"]: handler for spec, handler in outcomes_tools(store)}


def test_queued_attempt_claim_is_exposed_on_all_local_surfaces(
        tmp_path, capsys):
    root = tmp_path / "queue-attempt"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Assign eligible work before starting it",
        intent_id="queue-attempt-intent")["intent_id"]
    revision_hash = store.materialize().intent(
        intent_id).current_revision.revision_hash
    work_ids = ["direct", "manual", "cli", "mcp"]
    for work_id in work_ids:
        store.add_work(intent_id, "Implement", work_id=work_id)

    direct = store.queue_attempt(
        intent_id, "direct", attempt_id="attempt-direct",
        worker_ref="worker-a", assignment_ref="assignment-a",
        baseline_ref="baseline-a", lease_generation=3,
        lease_ref="lease-a", expected_revision_hash=revision_hash,
        idempotency_key="queue-direct")
    manual = ManualOutcomesAdapter(store).queue_attempt(
        intent_id, "manual", attempt_id="attempt-manual",
        worker_ref="worker-b", assignment_ref="assignment-b",
        baseline_ref="baseline-b", lease_generation=4,
        lease_ref="lease-b", expected_revision_hash=revision_hash,
        idempotency_key="queue-manual")
    cli_code = outcomes_main([
        "attempt", "queue", "--intent", intent_id, "--work-id", "cli",
        "--attempt-id", "attempt-cli", "--worker-ref", "worker-c",
        "--assignment-ref", "assignment-c", "--baseline-ref", "baseline-c",
        "--lease-generation", "5", "--lease-ref", "lease-c",
        "--revision-hash", revision_hash,
        "--idempotency-key", "queue-cli", "--root", str(root),
        "--state-dir", str(state_dir), "--json",
    ])
    cli = json.loads(capsys.readouterr().out)
    mcp = _tools(store)["outcomes_attempt_queue"]({
        "intent_id": intent_id, "work_id": "mcp",
        "attempt_id": "attempt-mcp", "worker_ref": "worker-d",
        "assignment_ref": "assignment-d", "baseline_ref": "baseline-d",
        "lease_generation": 6, "lease_ref": "lease-d",
        "expected_revision_hash": revision_hash,
        "idempotency_key": "queue-mcp",
    })

    assert direct["state"] == manual["state"] == "queued"
    assert cli_code == 0 and cli["state"] == "queued"
    assert mcp["ok"] is True and mcp["state"] == "queued"
    state = OutcomeStore(root, state_dir=state_dir).materialize()
    expected = {
        "direct": ("attempt-direct", "worker-a", "assignment-a", 3),
        "manual": ("attempt-manual", "worker-b", "assignment-b", 4),
        "cli": ("attempt-cli", "worker-c", "assignment-c", 5),
        "mcp": ("attempt-mcp", "worker-d", "assignment-d", 6),
    }
    for work_id, (attempt_id, worker, assignment, generation) in expected.items():
        attempt = state.attempts[attempt_id]
        assert attempt.work_id == work_id
        assert attempt.state == "queued"
        assert attempt.worker_ref == worker
        assert attempt.assignment_ref == assignment
        assert attempt.lease_generation == generation
    frontier = OutcomeStore(root, state_dir=state_dir).ready_work(intent_id)
    assert frontier["items"] == []


def test_queued_attempt_claim_refuses_blocked_work_without_mutation(
        tmp_path, capsys):
    root = tmp_path / "queue-attempt-blocked"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Do not assign a dependent item early",
        intent_id="queue-attempt-blocked-intent")["intent_id"]
    store.add_work(intent_id, "Prepare", work_id="prepare")
    store.add_work(intent_id, "Deliver", work_id="deliver",
                   depends_on=["prepare"])
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeTransitionError) as direct:
        store.queue_attempt(
            intent_id, "deliver", attempt_id="attempt-direct",
            idempotency_key="queue-blocked-direct")
    with pytest.raises(OutcomeTransitionError) as manual:
        ManualOutcomesAdapter(store).queue_attempt(
            intent_id, "deliver", attempt_id="attempt-manual",
            idempotency_key="queue-blocked-manual")
    cli_code = outcomes_main([
        "attempt", "queue", "--intent", intent_id,
        "--work-id", "deliver", "--attempt-id", "attempt-cli",
        "--idempotency-key", "queue-blocked-cli", "--root", str(root),
        "--state-dir", str(state_dir), "--json",
    ])
    cli_error = capsys.readouterr().err
    mcp = _tools(store)["outcomes_attempt_queue"]({
        "intent_id": intent_id, "work_id": "deliver",
        "attempt_id": "attempt-mcp", "idempotency_key": "queue-blocked-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.invalid_state"
    assert cli_code == 2 and "outcomes.invalid_state" in cli_error
    assert mcp["ok"] is False and mcp["code"] == direct.value.code
    state = store.materialize()
    assert state.cursor == cursor
    assert state.attempts == {}
    assert state.work["deliver"].state == "queued"


def test_queued_attempt_stale_revision_refuses_without_append_on_all_surfaces(
        tmp_path, capsys):
    root = tmp_path / "queue-attempt-stale"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Queue only the revision inspected by the caller",
        intent_id="queue-attempt-stale-intent")["intent_id"]
    store.add_work(intent_id, "Inspect", work_id="work")
    stale_revision = store.materialize().intent(
        intent_id).current_revision.revision_hash
    store.revise_intent(intent_id, "A changed request")
    cursor = store.materialize().cursor

    calls = [
        lambda: store.queue_attempt(
            intent_id, "work", attempt_id="attempt-direct",
            expected_revision_hash=stale_revision,
            idempotency_key="queue-stale-direct"),
        lambda: ManualOutcomesAdapter(store).queue_attempt(
            intent_id, "work", attempt_id="attempt-manual",
            expected_revision_hash=stale_revision,
            idempotency_key="queue-stale-manual"),
    ]
    for call in calls:
        with pytest.raises(OutcomeStaleError) as stale:
            call()
        assert stale.value.code == "outcomes.stale"

    cli_code = outcomes_main([
        "attempt", "queue", "--intent", intent_id, "--work-id", "work",
        "--attempt-id", "attempt-cli", "--revision-hash", stale_revision,
        "--idempotency-key", "queue-stale-cli", "--root", str(root),
        "--state-dir", str(state_dir), "--json",
    ])
    cli_error = capsys.readouterr().err
    mcp = _tools(store)["outcomes_attempt_queue"]({
        "intent_id": intent_id, "work_id": "work",
        "attempt_id": "attempt-mcp",
        "expected_revision_hash": stale_revision,
        "idempotency_key": "queue-stale-mcp",
    })

    assert cli_code == 2 and "outcomes.stale" in cli_error
    assert mcp["ok"] is False and mcp["code"] == "outcomes.stale"
    reopened = OutcomeStore(root, state_dir=state_dir).materialize()
    assert reopened.cursor == cursor
    assert reopened.attempts == {}
