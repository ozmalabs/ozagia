"""Journal-backed local quota snapshots and atomic work admission.

Quota observations are caller supplied and can be estimates or locally
enforceable hard caps. This module never contacts a provider. Reservations and
settlements are records in the canonical outcomes journal, so competing
admissions serialize through its append lock. A ``window_id`` is global within
one journal: reuse means the same shared budget, and any still-active hard
window already admitted in that journal is required for every later admission.
Use distinct window IDs for independently applicable budgets.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)

if TYPE_CHECKING:
    from .state import OutcomeState
    from .store import OutcomeStore

SCHEMA = R.QUOTA_ADMISSION_SCHEMA
SETTLEMENT_SCHEMA = R.QUOTA_SETTLEMENT_SCHEMA
MAX_WINDOWS = 16
MAX_SNAPSHOT_AGE_MS = 15 * 60 * 1000


def normalize_windows(raw_windows: Sequence[Mapping[str, Any]], *,
                      at_ms: int, unit: str) -> list[dict[str, Any]]:
    """Validate, normalize and sort an explicit set of quota readings."""
    if not isinstance(raw_windows, Sequence) or isinstance(raw_windows, (str, bytes)):
        raise OutcomeValidationError("quota windows must be a list")
    if not 1 <= len(raw_windows) <= MAX_WINDOWS:
        raise OutcomeValidationError(f"quota windows must contain 1..{MAX_WINDOWS} items")
    unit_value = R.identifier(unit, "unit")
    moment = R.timestamp(at_ms, "at_ms")
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_windows):
        if not isinstance(raw, Mapping):
            raise OutcomeValidationError(f"windows[{index}] must be an object")
        expected = {
            "window_id", "starts_at_ms", "ends_at_ms", "limit_units",
            "consumed_units", "uncertainty_units", "settled_units_included",
            "observed_at_ms", "source_ref", "unit", "mode", "enforcement",
        }
        if set(raw) != expected:
            raise OutcomeValidationError(f"windows[{index}] has unknown or missing fields")
        window_id = R.identifier(raw["window_id"], f"windows[{index}].window_id")
        start = R.timestamp(raw["starts_at_ms"], f"windows[{index}].starts_at_ms")
        end = R.timestamp(raw["ends_at_ms"], f"windows[{index}].ends_at_ms")
        if start >= end or not start <= moment < end:
            raise OutcomeValidationError(f"windows[{index}] is not active at admission time")
        limit = R.integer(raw["limit_units"], f"windows[{index}].limit_units", minimum=1)
        consumed = R.integer(raw["consumed_units"], f"windows[{index}].consumed_units")
        uncertainty = R.integer(raw["uncertainty_units"], f"windows[{index}].uncertainty_units")
        included = R.integer(raw["settled_units_included"],
                             f"windows[{index}].settled_units_included")
        observed = R.timestamp(raw["observed_at_ms"], f"windows[{index}].observed_at_ms")
        source = R.ref(raw["source_ref"], f"windows[{index}].source_ref")
        row_unit = R.identifier(raw["unit"], f"windows[{index}].unit")
        mode = raw["mode"]
        enforcement = raw["enforcement"]
        if row_unit != unit_value:
            raise OutcomeValidationError("all quota windows must use the request unit")
        if mode not in {"hard", "estimate"}:
            raise OutcomeValidationError(f"windows[{index}].mode must be hard or estimate")
        if enforcement not in {"local_admission", "none"}:
            raise OutcomeValidationError(
                f"windows[{index}].enforcement is unsupported")
        if observed > moment or moment - observed > MAX_SNAPSHOT_AGE_MS:
            raise OutcomeStaleError(f"quota window {window_id!r} is stale")
        assert source is not None
        result.append({
            "window_id": window_id,
            "starts_at_ms": start,
            "ends_at_ms": end,
            "limit_units": limit,
            "consumed_units": consumed,
            "uncertainty_units": uncertainty,
            "settled_units_included": included,
            "observed_at_ms": observed,
            "source_ref": source,
            "unit": row_unit,
            "mode": mode,
            "enforcement": enforcement,
        })
    result.sort(key=lambda row: row["window_id"])
    if len({row["window_id"] for row in result}) != len(result):
        raise OutcomeValidationError("quota window IDs must be unique")
    return result


def assess_admission(state: OutcomeState, *, intent_id: str, at_ms: int,
                     units: int, unit: str,
                     windows: Sequence[Mapping[str, Any]],
                     required_window_ids: Sequence[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compute conservative per-window commitments from replay state."""
    normalized = normalize_windows(windows, at_ms=at_ms, unit=unit)
    required = R.ref_list(required_window_ids, "required_window_ids",
                          limit=MAX_WINDOWS)
    if not required:
        raise OutcomeValidationError("at least one required hard window is needed")
    by_id = {row["window_id"]: row for row in normalized}
    if not set(required) <= set(by_id):
        raise OutcomeValidationError("a required quota window is missing")
    for window_id in required:
        row = by_id[window_id]
        if row["mode"] != "hard" or row["enforcement"] != "local_admission":
            raise OutcomeTransitionError(
                f"required hard cap {window_id!r} cannot be enforced locally")

    # An active hard cap previously admitted into this journal cannot silently
    # disappear from the next request's required set.
    prior_hard = {
        window_id
        for window_id, row in state.quota_window_latest.items()
        if row.get("mode") == "hard" and row.get("ends_at_ms", 0) > at_ms
    }
    if not prior_hard <= set(required):
        raise OutcomeTransitionError(
            "an active hard quota window was omitted from required windows")

    reservations_by_window: dict[str, int] = {}
    settled_by_window: dict[str, int] = {}
    for reservation_id, reservation in state.quota_reservations.items():
        payload = reservation.payload
        status = state.quota_settlements.get(reservation_id)
        for window_id in payload["window_ids"]:
            if status is None:
                reservations_by_window[window_id] = (
                    reservations_by_window.get(window_id, 0) + payload["units"])
            elif status.payload["disposition"] == "settled":
                settled_units = status.payload["actual_units"]
                settled_by_window[window_id] = (
                    settled_by_window.get(window_id, 0) + settled_units)

    assessments: list[dict[str, Any]] = []
    for row in normalized:
        window_id = row["window_id"]
        previous = state.quota_window_latest.get(window_id)
        drift = 0
        if previous is not None:
            if (previous["starts_at_ms"] != row["starts_at_ms"]
                    or previous["ends_at_ms"] != row["ends_at_ms"]
                    or previous["unit"] != row["unit"]):
                raise OutcomeConflictError(
                    f"quota window {window_id!r} changed identity or unit")
            if row["observed_at_ms"] < previous["observed_at_ms"]:
                raise OutcomeStaleError(
                    f"quota window {window_id!r} observation moved backwards")
            if row["consumed_units"] < previous["consumed_units"]:
                raise OutcomeStaleError(
                    f"quota window {window_id!r} usage reading regressed")
            drift = row["consumed_units"] - previous["consumed_units"]
        settled = settled_by_window.get(window_id, 0)
        included = row["settled_units_included"]
        settled_at_observation = sum(
            status.payload["actual_units"]
            for reservation_id, status in state.quota_settlements.items()
            if status.payload["disposition"] == "settled"
            and status.timestamp <= row["observed_at_ms"]
            and window_id in state.quota_reservations[reservation_id].payload["window_ids"]
        )
        if included > settled_at_observation:
            raise OutcomeValidationError(
                f"quota window {window_id!r} claims unknown settled usage")
        active = reservations_by_window.get(window_id, 0)
        # If a caller reports a meter that includes earlier local settlements,
        # subtract only that proven included amount from the ledger add-back.
        effective_consumed = row["consumed_units"] + max(0, settled - included)
        conservative_before = (effective_consumed + row["uncertainty_units"]
                              + active)
        fits = conservative_before + units <= row["limit_units"]
        if window_id in required and not fits:
            raise OutcomeTransitionError(
                f"quota admission exceeds required window {window_id!r}")
        assessments.append({
            "window_id": window_id,
            "drift_units": drift,
            "settled_units_reconciled": included,
            "active_reserved_units": active,
            "conservative_committed_units": conservative_before,
            "requested_units": units,
            "limit_units": row["limit_units"],
            "fits": fits,
            "required": window_id in required,
        })
    return normalized, {"windows": assessments, "required_window_ids": required}


def active_hard_window_ids(state: OutcomeState, *, at_ms: int) -> set[str]:
    """Return journaled hard windows still active at ``at_ms``."""
    moment = R.timestamp(at_ms, "at_ms")
    return {
        window_id for window_id, row in state.quota_window_latest.items()
        if row.get("mode") == "hard" and row.get("ends_at_ms", 0) > moment
    }


def _require_fresh_hard_windows(
        state: OutcomeState, *, at_ms: int,
        window_ids: set[str]) -> None:
    moment = R.timestamp(at_ms, "at_ms")
    for window_id in window_ids:
        row = state.quota_window_latest[window_id]
        observed = R.timestamp(row.get("observed_at_ms"),
                               "quota.observed_at_ms")
        if observed > moment or moment - observed > MAX_SNAPSHOT_AGE_MS:
            raise OutcomeStaleError(
                f"active hard quota window {window_id!r} has a stale reading")


def validate_attempt_reservation(
        state: OutcomeState, *, intent_id: str, work_id: str,
        revision_hash: str, at_ms: int,
        reservation_id: str | None, work_last_seq: int,
) -> str | None:
    """Validate and return the one-use reservation pinned to an attempt.

    Existing active hard windows make a reservation mandatory. A reservation
    can authorize one attempt start only; retries need a fresh reservation
    appended after the previous work state transition. Old attempts without a
    quota field remain replayable because replay calls this only for newly
    written attempt-start records carrying ``quota_enforcement_checked``.
    """
    active_windows = active_hard_window_ids(state, at_ms=at_ms)
    _require_fresh_hard_windows(state, at_ms=at_ms,
                                window_ids=active_windows)
    if reservation_id is None:
        if active_windows:
            raise OutcomeTransitionError(
                "active hard quota windows require an attempt reservation",
                code="outcomes.quota_required")
        return None

    reservation_value = R.identifier(reservation_id, "quota_reservation_id")
    reservation = state.quota_reservations.get(reservation_value)
    if reservation is None or reservation.intent_id != intent_id:
        raise OutcomeNotFoundError("attempt quota reservation does not exist")
    payload = reservation.payload
    if (payload.get("work_id") != work_id
            or payload.get("revision_hash") != revision_hash):
        raise OutcomeStaleError(
            "attempt quota reservation does not match current work revision")
    if reservation_value in state.quota_settlements:
        raise OutcomeTransitionError("attempt quota reservation is already settled")
    if reservation.seq <= work_last_seq:
        raise OutcomeStaleError(
            "attempt quota reservation predates the current work state")

    window_ids = set(payload.get("window_ids", ()))
    required_ids = set(payload.get("required_window_ids", ()))
    if not active_windows <= window_ids or not active_windows <= required_ids:
        raise OutcomeTransitionError(
            "attempt quota reservation does not cover every active hard window",
            code="outcomes.quota_required")
    rows = {row.get("window_id"): row for row in payload.get("windows", ())}
    for window_id in active_windows:
        row = rows.get(window_id)
        if (row is None or row.get("mode") != "hard"
                or row.get("enforcement") != "local_admission"):
            raise OutcomeTransitionError(
                f"active hard quota window {window_id!r} is not locally enforced",
                code="outcomes.quota_required")

    if any(record.event == R.ATTEMPT_STARTED
           and record.payload.get("quota_reservation_id") == reservation_value
           for record in state.records):
        raise OutcomeTransitionError(
            "attempt quota reservation has already authorized an attempt")
    return reservation_value


def admit_work(
    store: OutcomeStore,
    intent_id: str,
    work_id: str,
    reservation_id: str,
    units: int,
    *,
    unit: str,
    windows: Sequence[Mapping[str, Any]],
    required_window_ids: Sequence[str],
    actor: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Atomically reserve planned units across all declared quota windows."""
    from .store import _Pending

    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    reservation = R.identifier(reservation_id, "reservation_id")
    amount = R.integer(units, "units", minimum=1)
    unit_value = R.identifier(unit, "unit")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    moment = store._now(now_ms)
    normalized = normalize_windows(windows, at_ms=moment, unit=unit_value)
    required = R.ref_list(required_window_ids, "required_window_ids",
                          limit=MAX_WINDOWS)
    payload_base = {
        "schema": SCHEMA,
        "reservation_id": reservation,
        "work_id": work_value,
        "revision_hash": None,
        "units": amount,
        "unit": unit_value,
        "window_ids": [row["window_id"] for row in normalized],
        "windows": normalized,
        "required_window_ids": required,
        "assessment": {},
    }
    request_fields = {
        "reservation_id": reservation,
        "work_id": work_value,
        "units": amount,
        "unit": unit_value,
        "windows": normalized,
        "required_window_ids": required,
    }
    fingerprint = R.request_hash(R.QUOTA_ADMITTED, intent_value, request_fields)

    def build(state: OutcomeState) -> Any:
        intent = state.intent(intent_value)
        if intent.state not in R.ACTIVE_INTENT_STATES:
            raise OutcomeTransitionError("quota admission requires an active intent")
        work = state.work.get(work_value)
        if (work is None or work.intent_id != intent_value
                or work.revision_hash != intent.revision_hash):
            raise OutcomeStaleError("quota admission work is missing or stale")
        if work.state != "queued":
            raise OutcomeTransitionError("quota admission requires queued work")
        if reservation in state.quota_reservations:
            raise OutcomeConflictError("quota reservation ID already exists")
        snapshot_rows, assessment = assess_admission(
            state, intent_id=intent_value, at_ms=moment, units=amount,
            unit=unit_value, windows=normalized,
            required_window_ids=required)
        payload = {**payload_base,
                   "revision_hash": intent.revision_hash,
                   "windows": snapshot_rows,
                   "assessment": assessment}
        request = {**payload, "request_hash": fingerprint}
        return _Pending(R.QUOTA_ADMITTED, intent_value, request, actor_value,
                        f"quota-admission:{reservation}", None, None,
                        fingerprint)

    result = store._execute(
        build, idempotency_key=f"quota-admission:{reservation}",
        request_hash=fingerprint, now_ms=moment)
    record = result.records[0]
    return {"intent_id": intent_value, "reservation_id": reservation,
            "work_id": work_value, "units": amount, "unit": unit_value,
            "state": "reserved", "duplicate": result.duplicate,
            "record_id": record.record_id,
            "assessment": record.payload["assessment"]}


def settle_work(store: OutcomeStore, intent_id: str, reservation_id: str, *,
                disposition: str, actual_units: int = 0,
                actor: str | None = None,
                now_ms: int | None = None) -> dict[str, Any]:
    """Settle a reservation to actual units or release it with zero spend."""
    from .store import _Pending

    intent_value = R.identifier(intent_id, "intent_id")
    reservation = R.identifier(reservation_id, "reservation_id")
    if disposition not in {"settled", "released"}:
        raise OutcomeValidationError("disposition must be settled or released")
    actual = R.integer(actual_units, "actual_units")
    if disposition == "released" and actual != 0:
        raise OutcomeValidationError("released reservations must have zero actual_units")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    key = f"quota-settlement:{reservation}"
    request_fields = {"reservation_id": reservation,
                      "disposition": disposition, "actual_units": actual}
    request_hash = R.request_hash(R.QUOTA_SETTLED, intent_value, request_fields)

    def build(state: OutcomeState) -> Any:
        state.intent(intent_value)
        admitted = state.quota_reservations.get(reservation)
        if admitted is None or admitted.intent_id != intent_value:
            raise OutcomeNotFoundError("quota reservation does not exist")
        if reservation in state.quota_settlements:
            raise OutcomeConflictError("quota reservation is already settled")
        work = state.work.get(admitted.payload["work_id"])
        if work is None or work.state not in R.WORK_TERMINAL_STATES:
            raise OutcomeTransitionError(
                "quota reservation cannot close while work can still execute")
        if (disposition == "released"
                and (work.state != "cancelled" or work.ever_started)):
            raise OutcomeTransitionError(
                "only cancelled work that never started can release its reservation")
        payload = {"schema": SETTLEMENT_SCHEMA,
                   **request_fields,
                   "revision_hash": admitted.payload["revision_hash"],
                   "work_id": admitted.payload["work_id"],
                   "unit": admitted.payload["unit"],
                   "request_hash": request_hash}
        return _Pending(R.QUOTA_SETTLED, intent_value, payload, actor_value,
                        key, None, admitted.record_id, request_hash)

    result = store._execute(build, idempotency_key=key,
                            request_hash=request_hash, now_ms=now_ms)
    record = result.records[0]
    return {"intent_id": intent_value, "reservation_id": reservation,
            "disposition": disposition, "actual_units": actual,
            "duplicate": result.duplicate, "record_id": record.record_id}


def project_quota(store: OutcomeStore, intent_id: str) -> dict[str, Any]:
    """Return replay-validated reservations and current local commitments."""
    intent_value = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    state.intent(intent_value)
    reservations = []
    commitments: dict[str, int] = {}
    for reservation_id, record in sorted(
            state.quota_reservations.items(), key=lambda pair: pair[1].seq):
        if record.intent_id != intent_value:
            continue
        settlement = state.quota_settlements.get(reservation_id)
        disposition = (settlement.payload["disposition"]
                       if settlement is not None else "active")
        amount = (record.payload["units"] if settlement is None else
                  settlement.payload["actual_units"]
                  if disposition == "settled" else 0)
        if amount:
            for window_id in record.payload["window_ids"]:
                commitments[window_id] = commitments.get(window_id, 0) + amount
        reservations.append({
            "reservation_id": reservation_id,
            "work_id": record.payload["work_id"],
            "units": record.payload["units"],
            "unit": record.payload["unit"],
            "state": disposition,
            "actual_units": (settlement.payload["actual_units"]
                             if settlement is not None else None),
            "record_id": record.record_id,
            "settlement_ref": (settlement.record_id
                               if settlement is not None else None),
        })
    return {"intent_id": intent_value, "reservations": reservations,
            "committed_by_window": commitments,
            "latest_windows": dict(state.quota_window_latest)}


__all__ = ["MAX_SNAPSHOT_AGE_MS", "SCHEMA", "SETTLEMENT_SCHEMA",
           "admit_work", "normalize_windows", "project_quota", "settle_work"]
