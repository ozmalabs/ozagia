from __future__ import annotations

import pytest
from concurrent.futures import ThreadPoolExecutor

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.measurements import SCHEMA as MEASUREMENT_SCHEMA
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.telemetry_queue import (
    LocalTelemetryQueue,
    MIN_COHORT_SIZE,
    PAYLOAD_FIELDS,
    PAYLOAD_SCHEMA,
    prepare_batch,
)


def _observations(count: int = MIN_COHORT_SIZE) -> list[dict[str, object]]:
    return [{
        "intent_id": "intent-local",
        "run_id": f"run-{index}",
        "workflow_category": "coding",
        "status": "verified" if index % 2 == 0 else "failed",
        "elapsed_ms": 120_000 + index * 1000,
        "active_ms": 90_000 + index * 1000,
        "input_tokens": 1200 + index,
        "output_tokens": 800 + index,
        "retries": index % 3,
        "provider_family": "openai",
        "model_family": "gpt",
        "model_version": "4.1",
    } for index in range(count)]


def test_sparse_cohort_is_suppressed_without_any_payload() -> None:
    result = prepare_batch(
        _observations(MIN_COHORT_SIZE - 1),
        source_schema=MEASUREMENT_SCHEMA,
    )

    assert result == {
        "suppressed": True,
        "reason": "below_minimum_cohort",
        "minimum": MIN_COHORT_SIZE,
    }


def test_batch_contains_only_allowlisted_bucketed_aggregate_fields() -> None:
    result = prepare_batch(_observations(), source_schema=MEASUREMENT_SCHEMA)
    payload = result["payload"]

    assert result["suppressed"] is False
    assert payload["schema"] == PAYLOAD_SCHEMA
    assert set(payload) == PAYLOAD_FIELDS
    assert payload["cohort_size"] == "20-49"
    assert payload["verified_rate"] == "50-74%"
    assert payload["model_version"] == "4.x"
    assert payload["median_elapsed"] == "1m_to_5m"
    assert payload["median_tokens"] == "1k_to_10k"
    encoded = repr(payload)
    assert "intent-local" not in encoded
    assert "run-0" not in encoded


def test_model_major_is_canonical_and_legacy_alias_cooldown_is_preserved(tmp_path):
    payload = prepare_batch(
        [{**row, "model_version": "04.1"} for row in _observations()],
        source_schema=MEASUREMENT_SCHEMA,
    )["payload"]
    assert payload["model_version"] == "4.x"

    now = 1_800_000_000_000
    store = OutcomeStore(tmp_path, clock=lambda: now)
    intent_id = store.submit_intent(
        "Telemetry release control", intent_id="telemetry-control")["intent_id"]
    revision = store.materialize().intent(intent_id).revision_hash
    expiry = now + 60_000
    legacy = store.append_event(intent_id, "telemetry.release_cooldown", {
        "schema": "ozagia.outcomes.telemetry_release_cooldown.v1",
        "revision_hash": revision,
        "bucket": {
            "source_schema": payload["source_schema"],
            "workflow_category": payload["workflow_category"],
            "provider_family": payload["provider_family"],
            "model_family": payload["model_family"],
            "model_version": "04.x",
        },
        "cooldown_until_ms": expiry,
    })
    store = OutcomeStore(tmp_path, clock=lambda: now + 1)
    cursor = store.materialize().cursor
    queue = LocalTelemetryQueue(store=store, journal_intent_id=intent_id)
    queue.set_opt_in(True, organization_allowed=True)
    result = queue.enqueue("batch-alias", payload, created_at_ms=now + 1)
    assert result["suppressed"] is True
    assert result["retry_after_ms"] == expiry
    assert result["event_ref"] == legacy["event_ref"]
    assert store.materialize().cursor == cursor


def test_unknown_fields_and_mixed_cohorts_are_rejected() -> None:
    rows = _observations()
    rows[0]["prompt"] = "secret prompt"
    with pytest.raises(OutcomeValidationError, match="unsupported field"):
        prepare_batch(rows, source_schema=MEASUREMENT_SCHEMA)

    rows = _observations()
    rows[-1]["workflow_category"] = "research"
    with pytest.raises(OutcomeValidationError, match="homogeneous cohort"):
        prepare_batch(rows, source_schema=MEASUREMENT_SCHEMA)


def test_local_queue_is_off_by_default_and_requires_organization_policy() -> None:
    queue = LocalTelemetryQueue()
    result = prepare_batch(_observations(), source_schema=MEASUREMENT_SCHEMA)

    with pytest.raises(OutcomeValidationError, match="not enabled"):
        queue.enqueue("batch-one", result["payload"], created_at_ms=100)
    with pytest.raises(OutcomeValidationError, match="organization policy"):
        queue.set_opt_in(True, organization_allowed=False)
    assert queue.opted_in is False
    assert queue.pending_payloads(now_ms=101) == []


def test_opt_in_queue_deduplicates_expires_and_never_returns_batch_ids() -> None:
    queue = LocalTelemetryQueue(retention_ms=1000)
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    queue.set_opt_in(True, organization_allowed=True)

    queued = queue.enqueue("internal-batch-id", payload, created_at_ms=100)
    duplicate = queue.enqueue("internal-batch-id", payload, created_at_ms=101)
    assert queued["queued"] is True
    assert duplicate["duplicate"] is True
    pending = queue.pending_payloads(now_ms=500)
    assert pending == [payload]
    assert "internal-batch-id" not in repr(pending)
    assert queue.expire(now_ms=1100) == 1
    assert queue.pending_payloads(now_ms=1100) == []


def test_queue_suppresses_repeated_bucket_releases_through_cooldown_and_opt_out() -> None:
    queue = LocalTelemetryQueue(retention_ms=1000)
    first_payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    all_verified = _observations()
    for row in all_verified:
        row["status"] = "verified"
    second_payload = prepare_batch(
        all_verified, source_schema=MEASUREMENT_SCHEMA)["payload"]
    assert second_payload["verified_rate"] != first_payload["verified_rate"]
    queue.set_opt_in(True, organization_allowed=True)

    assert queue.enqueue("batch-first", first_payload, created_at_ms=100)[
        "queued"] is True
    blocked = queue.enqueue("batch-second", second_payload, created_at_ms=101)
    assert blocked == {
        "queued": False, "duplicate": False, "suppressed": True,
        "reason": "release_cooldown",
        "retry_after_ms": 100 + 30 * 24 * 60 * 60 * 1000,
    }

    # Payload expiry and opt-out clear queued data, but do not erase the
    # non-identifying cooldown key and permit an immediate second release.
    queue.expire(now_ms=1100)
    queue.opt_out()
    queue.set_opt_in(True, organization_allowed=True)
    after_reenable = queue.enqueue(
        "batch-third", second_payload, created_at_ms=1200)
    assert after_reenable["suppressed"] is True

    after_cooldown = queue.enqueue(
        "batch-fourth", second_payload,
        created_at_ms=100 + 30 * 24 * 60 * 60 * 1000)
    assert after_cooldown["queued"] is True


def test_concurrent_release_attempts_are_serialized_per_bucket() -> None:
    queue = LocalTelemetryQueue()
    queue.set_opt_in(True, organization_allowed=True)
    rows_a = _observations()
    rows_b = _observations()
    for row in rows_a:
        row["status"] = "verified"
    for row in rows_b:
        row["status"] = "failed"
    payloads = [
        prepare_batch(rows_a, source_schema=MEASUREMENT_SCHEMA)["payload"],
        prepare_batch(rows_b, source_schema=MEASUREMENT_SCHEMA)["payload"],
    ]

    def enqueue(item):
        batch_id, payload = item
        return queue.enqueue(batch_id, payload, created_at_ms=100)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(enqueue, [
            ("concurrent-a", payloads[0]), ("concurrent-b", payloads[1])]))
    assert sum(result["queued"] for result in results) == 1
    assert sum(result.get("suppressed", False) for result in results) == 1


def test_journal_cooldown_survives_reopen_without_persisting_payload_or_ids(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    now = 1_800_000_000_000
    store = OutcomeStore(root, clock=lambda: now)
    intent_id = store.submit_intent(
        "Telemetry release-control metadata", intent_id="telemetry-control")[
            "intent_id"]
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    queue = LocalTelemetryQueue(
        store=store, journal_intent_id=intent_id, retention_ms=1000)
    queue.set_opt_in(True, organization_allowed=True)

    queued = queue.enqueue("batch-one", payload, created_at_ms=now)
    assert queued["queued"] is True
    cooldown_records = [
        record for record in store.materialize().records
        if record.payload.get("kind") == "telemetry.release_cooldown"]
    assert len(cooldown_records) == 1
    data = cooldown_records[0].payload["data"]
    assert set(data) == {
        "schema", "revision_hash", "bucket", "cooldown_until_ms",
    }
    assert set(data["bucket"]) == {
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version",
    }
    assert data["cooldown_until_ms"] == now + 30 * 24 * 60 * 60 * 1000
    encoded = repr(cooldown_records[0].to_dict())
    assert "run-0" not in encoded
    assert "intent-local" not in encoded
    assert "verified_rate" not in encoded

    # A changed aggregate in a new process sees the journal reservation and
    # cannot make a second comparable release.
    changed_rows = _observations()
    for row in changed_rows:
        row["status"] = "verified"
    changed_payload = prepare_batch(
        changed_rows, source_schema=MEASUREMENT_SCHEMA)["payload"]
    reopened = OutcomeStore(root, clock=lambda: now + 1)
    reopened_queue = LocalTelemetryQueue(
        store=reopened, journal_intent_id=intent_id, retention_ms=1000)
    reopened_queue.set_opt_in(True, organization_allowed=True)
    suppressed = reopened_queue.enqueue(
        "batch-two", changed_payload, created_at_ms=now + 1)
    assert suppressed["suppressed"] is True
    assert suppressed["event_ref"] == cooldown_records[0].record_id
    assert len([record for record in reopened.materialize().records
                if record.payload.get("kind")
                == "telemetry.release_cooldown"]) == 1

    # Opt-out clears local payloads while durable anti-differencing metadata
    # remains in the one canonical journal.
    assert reopened_queue.opt_out()["cleared"] == 0
    reopened_queue.set_opt_in(True, organization_allowed=True)
    assert reopened_queue.enqueue(
        "batch-three", changed_payload, created_at_ms=now + 2)[
            "suppressed"] is True
    assert len(reopened_queue.pending_payloads(now_ms=now + 2)) == 0

    after_window = now + 30 * 24 * 60 * 60 * 1000
    expired_queue = LocalTelemetryQueue(
        store=OutcomeStore(root, clock=lambda: after_window),
        journal_intent_id=intent_id, retention_ms=1000)
    expired_queue.set_opt_in(True, organization_allowed=True)
    assert expired_queue.enqueue(
        "batch-after-window", changed_payload,
        created_at_ms=after_window)["queued"] is True


def test_expiry_overflow_refuses_enqueue_before_journal_reservation(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, clock=lambda: 1000)
    intent_id = store.submit_intent(
        "Telemetry release-control metadata", intent_id="telemetry-control")[
            "intent_id"]
    queue = LocalTelemetryQueue(
        store=store, journal_intent_id=intent_id, retention_ms=1000)
    queue.set_opt_in(True, organization_allowed=True)
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]

    with pytest.raises(OutcomeValidationError, match="expiry exceeds"):
        queue.enqueue("overflow-batch", payload, created_at_ms=(1 << 63) - 1)

    assert queue.pending_payloads(now_ms=1000) == []
    assert not [record for record in store.materialize().records
                if record.payload.get("kind") == "telemetry.release_cooldown"]


def test_journal_cooldown_serializes_competing_queue_instances(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    now = 1_800_000_000_000
    owner = OutcomeStore(root, clock=lambda: now)
    intent_id = owner.submit_intent(
        "Telemetry release-control metadata", intent_id="telemetry-control")[
            "intent_id"]
    queues = [
        LocalTelemetryQueue(
            store=OutcomeStore(root, clock=lambda: now),
            journal_intent_id=intent_id)
        for _ in range(2)
    ]
    for queue in queues:
        queue.set_opt_in(True, organization_allowed=True)
    rows = [_observations(), _observations()]
    for row in rows[0]:
        row["status"] = "verified"
    for row in rows[1]:
        row["status"] = "failed"
    payloads = [prepare_batch(row, source_schema=MEASUREMENT_SCHEMA)["payload"]
                for row in rows]

    def enqueue(index):
        return queues[index].enqueue(
            f"concurrent-{index}", payloads[index], created_at_ms=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(enqueue, (0, 1)))
    assert sum(result["queued"] for result in results) == 1
    assert sum(result.get("suppressed", False) for result in results) == 1
    cooldown_records = [
        record for record in OutcomeStore(root, clock=lambda: now).materialize().records
        if record.payload.get("kind") == "telemetry.release_cooldown"]
    assert len(cooldown_records) == 1


def test_opt_out_clears_queue_and_is_idempotent() -> None:
    queue = LocalTelemetryQueue()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    queue.set_opt_in(True, organization_allowed=True)
    queue.enqueue("internal-batch-id", payload, created_at_ms=100)

    first = queue.opt_out()
    second = queue.opt_out()
    assert first == {"opted_in": False, "cleared": 1, "changed": True}
    assert second == {"opted_in": False, "cleared": 0, "changed": False}
    assert queue.pending_payloads(now_ms=101) == []
    with pytest.raises(OutcomeValidationError, match="not enabled"):
        queue.enqueue("another-batch", payload, created_at_ms=101)


def test_organization_policy_denial_revokes_prior_opt_in_and_clears_queue() -> None:
    queue = LocalTelemetryQueue()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    queue.set_opt_in(True, organization_allowed=True)
    queue.enqueue("internal-batch-id", payload, created_at_ms=100)

    with pytest.raises(OutcomeValidationError, match="organization policy"):
        queue.set_opt_in(True, organization_allowed=False)

    assert queue.opted_in is False
    assert queue.pending_payloads(now_ms=101) == []
    with pytest.raises(OutcomeValidationError, match="not enabled"):
        queue.enqueue("new-batch", payload, created_at_ms=101)


def test_payload_tampering_and_invalid_provenance_are_rejected() -> None:
    with pytest.raises(OutcomeValidationError, match="source_schema"):
        prepare_batch(_observations(), source_schema="custom.source.v1")
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    queue = LocalTelemetryQueue()
    queue.set_opt_in(True, organization_allowed=True)
    with pytest.raises(OutcomeValidationError, match="prepare_batch result"):
        queue.enqueue("internal-batch-id", {
            **payload, "project_id": "private-project",
        }, created_at_ms=100)


def test_queue_rejects_hand_built_or_modified_payloads_that_bypass_k_gate() -> None:
    result = prepare_batch(_observations(), source_schema=MEASUREMENT_SCHEMA)
    payload = result["payload"]
    queue = LocalTelemetryQueue()
    queue.set_opt_in(True, organization_allowed=True)

    with pytest.raises(OutcomeValidationError, match="prepare_batch result"):
        queue.enqueue("forged-batch", dict(payload), created_at_ms=100)

    payload["cohort_size"] = "100+"
    with pytest.raises(OutcomeValidationError, match="prepare_batch result"):
        queue.enqueue("modified-batch", payload, created_at_ms=100)

    assert queue.pending_payloads(now_ms=100) == []
