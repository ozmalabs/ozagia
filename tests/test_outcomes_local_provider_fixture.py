"""Stage 6 provider contract simulation; no real provider is contacted."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest

from ozagia.core.outcomes.capacity import JournalCapacityPool, project_capacity
from ozagia.core.outcomes.errors import OutcomeConflictError, OutcomeTransitionError
from ozagia.core.outcomes.local_provider_fixture import LocalProviderFixture
from ozagia.core.outcomes.store import OutcomeStore


def _store(root: Path) -> tuple[OutcomeStore, str]:
    store = OutcomeStore(root)
    intent = store.submit_intent("Exercise provider lifecycle locally",
                                 intent_id="intent-provider-fixture")["intent_id"]
    return store, intent


def test_local_provider_lifecycle_is_idempotent_and_journal_backed(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    provider = LocalProviderFixture(store, intent)
    first = provider.provision("worker-a")
    assert first["state"] == "provisioned"
    assert provider.provision("worker-a") == first
    assert provider.inspect("worker-a") == first
    with pytest.raises(OutcomeTransitionError, match="drain"):
        provider.release("worker-a")

    drained = provider.drain("worker-a")
    assert provider.drain("worker-a") == drained
    released = provider.release("worker-a")
    assert released["state"] == "released"
    assert provider.release("worker-a") == released
    reopened = LocalProviderFixture(OutcomeStore(tmp_path), intent)
    assert reopened.inspect("worker-a") == released


def test_lost_create_response_recovers_existing_resource_without_second_create(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    first = LocalProviderFixture(store, intent)
    uncertain = first.provision("worker-b", lose_response=True)
    assert uncertain == {"resource_key": "worker-b", "state": "uncertain",
                         "resource_id": None, "receipt": None}

    recovered = LocalProviderFixture(OutcomeStore(tmp_path), intent)
    adopted = recovered.inspect("worker-b")
    retry = recovered.provision("worker-b")
    assert adopted["state"] == "provisioned"
    assert retry == adopted
    assert adopted["receipt"]["operation"] == "create"
    assert len([record for record in OutcomeStore(tmp_path).materialize().records
                if record.event == "event.appended"
                and record.payload.get("kind") == "provider_fixture.created"]) == 1


def test_competing_provision_calls_adopt_one_journaled_resource(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    providers = [LocalProviderFixture(OutcomeStore(tmp_path), intent)
                 for _ in range(2)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda provider: provider.provision("racing-worker"), providers))

    assert results[0] == results[1]
    assert results[0]["state"] == "provisioned"
    records = [record for record in OutcomeStore(tmp_path).materialize().records
               if record.event == "event.appended"
               and record.payload.get("kind") == "provider_fixture.created"]
    assert len(records) == 1


def test_fixture_release_preserves_enrolled_host_claim_and_session(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    pool = JournalCapacityPool(
        store, intent, ["enrolled-host"], pool_id="existing-capacity",
        session_id="host-manager")
    pool.claim("enrolled-host", session_ref="host-session",
               claim_id="enrolled-claim")
    before = project_capacity(OutcomeStore(tmp_path), intent,
                              pool_id="existing-capacity")["slots"]["enrolled-host"]

    provider = LocalProviderFixture(store, intent, fixture_id="ephemeral-pool")
    provider.provision("ephemeral-worker")
    provider.drain("ephemeral-worker")
    provider.release("ephemeral-worker")

    after = project_capacity(OutcomeStore(tmp_path), intent,
                             pool_id="existing-capacity")["slots"]["enrolled-host"]
    assert after == before
    assert after["claim_id"] == "enrolled-claim"
    assert after["session_ref"] == "host-session"


def test_fixture_replay_rejects_release_without_matching_drain_receipt(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    fixture_id = "forged-lifecycle"
    resource_key = "worker-x"
    resource_id = "fixture-resource-x"
    store.append_event(
        intent, "provider_fixture.created",
        {"fixture_id": fixture_id, "resource_key": resource_key,
         "resource_id": resource_id,
         "receipt": {"receipt_id": "create-x", "resource_id": resource_id,
                     "operation": "create"}},
        idempotency_key="forged:create")
    store.append_event(
        intent, "provider_fixture.released",
        {"fixture_id": fixture_id, "resource_key": resource_key,
         "resource_id": resource_id,
         "receipt": {"receipt_id": "release-x", "resource_id": resource_id,
                     "operation": "release"}},
        idempotency_key="forged:release")

    with pytest.raises(OutcomeConflictError, match="release lacks a drain"):
        LocalProviderFixture(OutcomeStore(tmp_path), intent,
                             fixture_id=fixture_id).inspect(resource_key)


def test_fixture_replay_rejects_lifecycle_receipt_for_another_resource(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    provider = LocalProviderFixture(store, intent, fixture_id="changed-resource")
    provider.provision("worker-y")
    store.append_event(
        intent, "provider_fixture.drained",
        {"fixture_id": "changed-resource", "resource_key": "worker-y",
         "resource_id": "other-resource",
         "receipt": {"receipt_id": "drain-other", "resource_id": "other-resource",
                     "operation": "drained"}},
        idempotency_key="forged:changed-resource")

    with pytest.raises(OutcomeConflictError, match="changed resource ID"):
        provider.inspect("worker-y")
