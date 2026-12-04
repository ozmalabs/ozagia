from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozagia.core.outcomes.capacity import (
    JournalCapacityPool,
    project_capacity,
    reconcile_ambiguous_create,
)
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore


def _store(root: Path) -> tuple[OutcomeStore, str]:
    root.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Run bounded local work", intent_id="intent-capacity")["intent_id"]
    return store, intent


def test_journaled_claim_work_drain_and_release_replay(tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    pool = JournalCapacityPool(store, intent, ["slot-a"], session_id="proc-one")
    claimed = pool.claim("slot-a", session_ref="run-1", claim_id="claim-one")
    assert claimed["state"] == "active"
    assert pool.add_work("slot-a", 2, operation_id="add-1")["state"] == "active"
    with pytest.raises(OutcomeTransitionError, match="work remains"):
        pool.drain("slot-a", operation_id="drain-too-early")
    with pytest.raises(OutcomeTransitionError, match="drain proof"):
        pool.release("slot-a", operation_id="release-too-early")

    pool.complete_work("slot-a", 2, operation_id="complete-1")
    assert pool.drain("slot-a", operation_id="drain-1")["state"] == "drained"
    released = pool.release("slot-a", operation_id="release-1")
    assert released["state"] == "released"

    reopened = OutcomeStore(tmp_path)
    state = project_capacity(reopened, intent, pool_id="local-pool")
    assert state["slots"]["slot-a"]["state"] == "released"
    assert state["slots"]["slot-a"]["work_count"] == 0
    assert state["slots"]["slot-a"]["claim_id"] == "claim-one"


def test_released_shared_slot_returns_to_pool_without_disturbing_enrolled_host(
        tmp_path: Path) -> None:
    """A logical shared slot is reusable; another enrolled host stays claimed."""
    store, intent = _store(tmp_path)
    pool = JournalCapacityPool(
        store, intent, ["slot-a", "enrolled-host-slot"],
        pool_id="shared-local", session_id="pool-manager")
    pool.claim("slot-a", session_ref="run-one", claim_id="claim-one")
    pool.claim("enrolled-host-slot", session_ref="enrolled-host",
               claim_id="host-claim")

    pool.drain("slot-a", operation_id="drain-one")
    assert pool.release("slot-a", operation_id="release-one")["state"] == "released"
    assert pool.claim("slot-a", session_ref="run-two",
                      claim_id="claim-two")["state"] == "active"

    slots = project_capacity(OutcomeStore(tmp_path), intent,
                             pool_id="shared-local")["slots"]
    assert slots["slot-a"]["claim_id"] == "claim-two"
    assert slots["slot-a"]["session_ref"] == "run-two"
    assert slots["enrolled-host-slot"]["state"] == "active"
    assert slots["enrolled-host-slot"]["claim_id"] == "host-claim"
    assert slots["enrolled-host-slot"]["session_ref"] == "enrolled-host"


def test_restart_requires_new_work_observation_and_drain_proof(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    first = JournalCapacityPool(store, intent, ["slot-a"], session_id="proc-one")
    first.claim("slot-a", session_ref="run-1", claim_id="claim-one")
    first.add_work("slot-a", 2, operation_id="add-1")

    recovered = JournalCapacityPool(
        OutcomeStore(tmp_path), intent, ["slot-a"], session_id="proc-two")
    assert recovered.claim("slot-a", session_ref="run-1",
                           claim_id="claim-one")["duplicate"] is True
    assert recovered.inspect("slot-a")["work_known"] is False
    with pytest.raises(OutcomeStaleError, match="explicitly observed"):
        recovered.complete_work("slot-a", 1, operation_id="complete-early")
    with pytest.raises(OutcomeStaleError, match="explicitly observed"):
        recovered.drain("slot-a", operation_id="drain-early")
    with pytest.raises(OutcomeTransitionError, match="current-session"):
        recovered.release("slot-a", operation_id="release-early")

    recovered.observe_work("slot-a", 2, operation_id="observe-1")
    recovered.complete_work("slot-a", 2, operation_id="complete-1")
    recovered.drain("slot-a", operation_id="drain-1")
    assert recovered.release("slot-a", operation_id="release-1")["state"] == "released"


def test_operations_are_idempotent_and_payload_changes_conflict(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    pool = JournalCapacityPool(store, intent, ["slot-a"], session_id="proc-one")
    assert pool.claim("slot-a", session_ref="run-1", claim_id="claim-one")["duplicate"] is False
    assert pool.claim("slot-a", session_ref="run-1", claim_id="claim-one")["duplicate"] is True
    assert pool.add_work("slot-a", 2, operation_id="add-1")["duplicate"] is False
    assert pool.add_work("slot-a", 2, operation_id="add-1")["duplicate"] is True
    with pytest.raises(OutcomeConflictError, match="different request"):
        pool.add_work("slot-a", 3, operation_id="add-1")
    assert pool.inspect("slot-a")["work_count"] == 2


def test_competing_claims_serialize_on_canonical_journal(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    pools = [JournalCapacityPool(store, intent, ["slot-a"], session_id=f"proc-{i}")
             for i in range(2)]

    def claim(args):
        index, pool = args
        try:
            return pool.claim("slot-a", session_ref=f"run-{index}",
                              claim_id=f"claim-{index}")
        except OutcomeConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, enumerate(pools)))
    assert sum(result is not None for result in results) == 1
    slot = project_capacity(OutcomeStore(tmp_path), intent,
                            pool_id="local-pool")["slots"]["slot-a"]
    assert slot["state"] == "active"


def test_ambiguous_create_reconciliation_never_duplicates_or_releases_early() -> None:
    unknown = reconcile_ambiguous_create(
        lookup_complete=False, matching_resource_ids=[])
    assert unknown == {
        "action": "retry_lookup", "resource_id": None,
        "reservation": "hold", "create_retry_allowed": False,
    }

    found = reconcile_ambiguous_create(
        lookup_complete=True, matching_resource_ids=["resource-1"])
    assert found["action"] == "adopt_existing"
    assert found["resource_id"] == "resource-1"
    assert found["create_retry_allowed"] is False
    assert found["reservation"] == "hold"

    absent = reconcile_ambiguous_create(
        lookup_complete=True, matching_resource_ids=[])
    assert absent["action"] == "retry_create"
    assert absent["create_retry_allowed"] is True
    assert absent["reservation"] == "hold"

    released = reconcile_ambiguous_create(
        lookup_complete=True, matching_resource_ids=[], release_receipt=True)
    assert released["action"] == "released"
    assert released["reservation"] == "release"
    assert released["create_retry_allowed"] is False


def test_ambiguous_create_conflicts_fail_closed() -> None:
    conflict = reconcile_ambiguous_create(
        lookup_complete=True,
        matching_resource_ids=["resource-1", "resource-2"])
    assert conflict["action"] == "manual_reconcile"
    assert conflict["reservation"] == "hold"
    assert conflict["create_retry_allowed"] is False

    with pytest.raises(OutcomeConflictError, match="release receipt conflicts"):
        reconcile_ambiguous_create(
            lookup_complete=True, matching_resource_ids=["resource-1"],
            release_receipt=True)
    with pytest.raises(OutcomeValidationError, match="unique"):
        reconcile_ambiguous_create(
            lookup_complete=True,
            matching_resource_ids=["resource-1", "resource-1"])
