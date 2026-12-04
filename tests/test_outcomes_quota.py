from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.quota import admit_work, project_quota, settle_work
from ozagia.core.outcomes.store import OutcomeStore


def _world(root: Path, work_ids: tuple[str, ...] = ("work-a", "work-b")):
    root.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore(root, clock=lambda: 1000)
    submitted = store.submit_intent(
        "Complete bounded local work", intent_id="intent-quota")
    for work_id in work_ids:
        store.add_work(submitted["intent_id"], f"Do {work_id}",
                       work_id=work_id)
    return store, submitted["intent_id"]


def _finish_work(store: OutcomeStore, intent: str, work_id: str,
                 terminal: str = "succeeded") -> None:
    state = store.materialize()
    active_reservation = next((
        reservation_id
        for reservation_id, reservation in state.quota_reservations.items()
        if reservation.intent_id == intent
        and reservation.payload.get("work_id") == work_id
        and reservation_id not in state.quota_settlements
    ), None)
    if active_reservation is not None:
        attempt = store.start_attempt(
            intent, work_id, quota_reservation_id=active_reservation)
        store.finish_attempt(intent, attempt["attempt_id"], terminal)
    else:
        store.transition_work(intent, work_id, "running")
        store.transition_work(intent, work_id, terminal)


def _window(window_id: str, *, limit: int = 100, consumed: int = 10,
            uncertainty: int = 0, observed: int = 950,
            mode: str = "hard", enforcement: str = "local_admission",
            included: int = 0, ends: int = 10_000):
    return {
        "window_id": window_id,
        "starts_at_ms": 0,
        "ends_at_ms": ends,
        "limit_units": limit,
        "consumed_units": consumed,
        "uncertainty_units": uncertainty,
        "settled_units_included": included,
        "observed_at_ms": observed,
        "source_ref": f"reading:{window_id}",
        "unit": "micro_usd",
        "mode": mode,
        "enforcement": enforcement,
    }


def test_atomic_admission_serializes_competing_work_across_overlapping_caps(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    windows = [
        _window("daily", limit=100, consumed=10, uncertainty=5),
        _window("weekly", limit=140, consumed=20, uncertainty=5),
    ]

    def admit(reservation: str, work: str):
        try:
            return admit_work(
                store, intent, work, reservation, 70, unit="micro_usd",
                windows=windows, required_window_ids=["daily", "weekly"])
        except OutcomeTransitionError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda item: admit(*item),
            [("reserve-a", "work-a"), ("reserve-b", "work-b")]))

    assert sum(result is not None for result in results) == 1
    projected = project_quota(OutcomeStore(tmp_path), intent)
    assert len(projected["reservations"]) == 1
    assert projected["committed_by_window"] in ({"daily": 70, "weekly": 70},)


def test_overlapping_window_reservation_is_counted_once_per_window_not_summed(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    windows = [_window("daily", limit=75, consumed=10),
               _window("weekly", limit=120, consumed=15)]
    result = admit_work(
        store, intent, "work-a", "reserve-a", 50, unit="micro_usd",
        windows=windows, required_window_ids=["daily", "weekly"])

    assert result["assessment"]["windows"] == [
        {"window_id": "daily", "drift_units": 0,
         "settled_units_reconciled": 0, "active_reserved_units": 0,
         "conservative_committed_units": 10, "requested_units": 50,
         "limit_units": 75, "fits": True, "required": True},
        {"window_id": "weekly", "drift_units": 0,
         "settled_units_reconciled": 0, "active_reserved_units": 0,
         "conservative_committed_units": 15, "requested_units": 50,
         "limit_units": 120, "fits": True, "required": True},
    ]
    assert project_quota(store, intent)["committed_by_window"] == {
        "daily": 50, "weekly": 50,
    }


def test_stale_uncertain_or_unenforceable_required_caps_refuse_admission(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    with pytest.raises(OutcomeStaleError, match="stale"):
        admit_work(
            store, intent, "work-a", "stale", 1, unit="micro_usd",
            windows=[_window("daily", observed=0, ends=2_000_000)],
            required_window_ids=["daily"], now_ms=1_000_000)
    with pytest.raises(OutcomeTransitionError, match="cannot be enforced"):
        admit_work(
            store, intent, "work-a", "estimate", 1, unit="micro_usd",
            windows=[_window("daily", mode="estimate", enforcement="none")],
            required_window_ids=["daily"])
    with pytest.raises(OutcomeTransitionError, match="exceeds required"):
        admit_work(
            store, intent, "work-a", "uncertain", 90, unit="micro_usd",
            windows=[_window("daily", limit=100, consumed=10,
                             uncertainty=1)],
            required_window_ids=["daily"])


def test_usage_drift_and_uncertainty_are_reported_and_conservative(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    first = admit_work(
        store, intent, "work-a", "reserve-a", 20, unit="micro_usd",
        windows=[_window("daily", consumed=10)], required_window_ids=["daily"])
    assert first["assessment"]["windows"][0]["drift_units"] == 0
    store.add_work(intent, "Do work-c", work_id="work-c")
    second = admit_work(
        store, intent, "work-c", "reserve-c", 10, unit="micro_usd",
        windows=[_window("daily", consumed=15, uncertainty=4,
                         observed=980)], required_window_ids=["daily"])
    row = second["assessment"]["windows"][0]
    assert row["drift_units"] == 5
    assert row["active_reserved_units"] == 20
    assert row["conservative_committed_units"] == 39


def test_settlement_and_meter_reconciliation_do_not_double_count_after_reopen(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    reserved = admit_work(
        store, intent, "work-a", "reserve-a", 30, unit="micro_usd",
        windows=[_window("daily", consumed=10)], required_window_ids=["daily"])
    _finish_work(store, intent, "work-a")
    settle_work(store, intent, "reserve-a", disposition="settled",
                actual_units=25, now_ms=1001)

    reopened = OutcomeStore(tmp_path, clock=lambda: 1100)
    reopened.add_work(intent, "Do work-c", work_id="work-c")
    next_admission = admit_work(
        reopened, intent, "work-c", "reserve-c", 10, unit="micro_usd",
        windows=[_window("daily", consumed=35, included=25, observed=1050)],
        required_window_ids=["daily"], now_ms=1100)

    row = next_admission["assessment"]["windows"][0]
    assert row["settled_units_reconciled"] == 25
    assert row["conservative_committed_units"] == 35
    projected = project_quota(OutcomeStore(tmp_path), intent)
    assert [row["state"] for row in projected["reservations"]] == [
        "settled", "active",
    ]
    assert projected["committed_by_window"]["daily"] == 35
    assert reserved["state"] == "reserved"


def test_identical_admission_and_settlement_retries_are_idempotent(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    kwargs = dict(
        windows=[_window("daily")], required_window_ids=["daily"],
        unit="micro_usd", now_ms=1000)
    first = admit_work(store, intent, "work-a", "reserve-a", 20, **kwargs)
    duplicate = admit_work(store, intent, "work-a", "reserve-a", 20, **kwargs)
    assert first["duplicate"] is False
    assert duplicate["duplicate"] is True

    store.transition_work(intent, "work-a", "cancelled")
    release = settle_work(store, intent, "reserve-a", disposition="released",
                          now_ms=1001)
    release_retry = settle_work(
        store, intent, "reserve-a", disposition="released", now_ms=1002)
    assert release["duplicate"] is False
    assert release_retry["duplicate"] is True
    assert project_quota(store, intent)["committed_by_window"] == {}


def test_reservation_cannot_be_released_while_queued_work_can_execute(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    admit_work(
        store, intent, "work-a", "reserve-a", 20, unit="micro_usd",
        windows=[_window("shared-daily")],
        required_window_ids=["shared-daily"])

    with pytest.raises(OutcomeTransitionError, match="work can still execute"):
        settle_work(store, intent, "reserve-a", disposition="released")

    attempt = store.start_attempt(
        intent, "work-a", quota_reservation_id="reserve-a")
    store.finish_attempt(intent, attempt["attempt_id"], "cancelled")
    with pytest.raises(OutcomeTransitionError, match="never started"):
        settle_work(store, intent, "reserve-a", disposition="released")
    settle_work(store, intent, "reserve-a", disposition="settled",
                actual_units=5)
    assert project_quota(store, intent)["committed_by_window"] == {
        "shared-daily": 5,
    }


def test_active_hard_window_requires_one_fresh_work_bound_attempt_reservation(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path, ("work-a", "work-b"))
    admission = admit_work(
        store, intent, "work-a", "reserve-a", 30, unit="micro_usd",
        windows=[_window("daily")], required_window_ids=["daily"])
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeTransitionError, match="require an attempt reservation"):
        store.start_attempt(intent, "work-b", attempt_id="unreserved-attempt")
    with pytest.raises(OutcomeTransitionError, match="require starting an attempt"):
        store.transition_work(intent, "work-b", "running")
    assert store.materialize().cursor == cursor

    store.start_attempt(
        intent, "work-a", attempt_id="attempt-a",
        quota_reservation_id=admission["reservation_id"],
        idempotency_key="start-a")
    assert store.materialize().attempts["attempt-a"].quota_reservation_id == "reserve-a"
    replayed = OutcomeStore(tmp_path, clock=lambda: 1000).materialize()
    assert replayed.attempts["attempt-a"].quota_reservation_id == "reserve-a"

    store.finish_attempt(intent, "attempt-a", "failed")
    settle_work(store, intent, "reserve-a", disposition="settled",
                actual_units=5, now_ms=1001)
    store.retry_work(intent, "work-a")
    with pytest.raises(OutcomeTransitionError, match="already settled"):
        store.start_attempt(intent, "work-a", attempt_id="retry-old-reservation",
                            quota_reservation_id="reserve-a")

    fresh = admit_work(
        store, intent, "work-a", "reserve-a-retry", 20,
        unit="micro_usd", windows=[_window("daily", observed=1000)],
        required_window_ids=["daily"], now_ms=1000)
    store.start_attempt(
        intent, "work-a", attempt_id="attempt-a-retry",
        quota_reservation_id=fresh["reservation_id"])
    assert store.materialize().attempts["attempt-a-retry"].quota_reservation_id == "reserve-a-retry"


def test_attempt_start_rejects_reservation_with_aged_window_observation(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path, ("work-a",))
    admission = admit_work(
        store, intent, "work-a", "reserve-a", 30, unit="micro_usd",
        windows=[_window("daily", observed=1000, ends=2_000_000)],
        required_window_ids=["daily"], now_ms=1000)
    cursor = store.materialize().cursor

    from ozagia.core.outcomes.quota import MAX_SNAPSHOT_AGE_MS
    with pytest.raises(OutcomeStaleError, match="stale"):
        store.start_attempt(
            intent, "work-a", attempt_id="late-attempt",
            quota_reservation_id=admission["reservation_id"],
            now_ms=1000 + MAX_SNAPSHOT_AGE_MS + 1)
    assert store.materialize().cursor == cursor


def test_window_ids_share_capacity_and_settlement_reconciliation_across_intents(
        tmp_path: Path) -> None:
    store, first_intent = _world(tmp_path, ("work-a",))
    admit_work(
        store, first_intent, "work-a", "reserve-a", 30,
        unit="micro_usd", windows=[_window("organization-daily", limit=80)],
        required_window_ids=["organization-daily"])
    _finish_work(store, first_intent, "work-a")
    settle_work(store, first_intent, "reserve-a", disposition="settled",
                actual_units=25, now_ms=1001)

    second = store.submit_intent(
        "Complete another bounded task", intent_id="intent-quota-other")
    store.add_work(second["intent_id"], "Do other", work_id="work-other")
    next_admission = admit_work(
        store, second["intent_id"], "work-other", "reserve-other", 20,
        unit="micro_usd",
        windows=[_window("organization-daily", limit=80, consumed=35,
                         included=25, observed=1050)],
        required_window_ids=["organization-daily"], now_ms=1100)

    assert next_admission["assessment"]["windows"][0][
        "conservative_committed_units"] == 35
    assert project_quota(store, first_intent)["committed_by_window"] == {
        "organization-daily": 25,
    }
    assert project_quota(store, second["intent_id"])[
        "committed_by_window"] == {"organization-daily": 20}


def test_settled_usage_cannot_be_claimed_as_included_before_it_was_settled(
        tmp_path: Path) -> None:
    store, intent = _world(tmp_path)
    admit_work(
        store, intent, "work-a", "reserve-a", 10, unit="micro_usd",
        windows=[_window("daily")], required_window_ids=["daily"])
    with pytest.raises(OutcomeValidationError, match="unknown settled usage"):
        admit_work(
            store, intent, "work-b", "reserve-b", 1, unit="micro_usd",
            windows=[_window("daily", included=1, observed=1000)],
            required_window_ids=["daily"], now_ms=1000)
