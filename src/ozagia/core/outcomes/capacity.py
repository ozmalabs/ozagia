"""Journal-backed local capacity slot lifecycle fixture.

This models logical slots only. It does not manage ``resource_grants`` or
create, inspect, stop, or release a provider resource. Slot claims, work
observations, drain proof and release facts live in the canonical outcomes
journal and are replayed by :func:`project_capacity`.
"""
from __future__ import annotations

import secrets
from collections.abc import Mapping
from typing import Any, Callable

from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from .store import OutcomeStore, _Pending, _request_key

SCHEMA = "ozagia.outcomes.capacity.v1"
CLAIMED = "capacity.claimed"
OBSERVED = "capacity.work_observed"
WORK_ADDED = "capacity.work_added"
WORK_COMPLETED = "capacity.work_completed"
DRAINED = "capacity.drain_verified"
RELEASED = "capacity.released"
EVENTS = {CLAIMED, OBSERVED, WORK_ADDED, WORK_COMPLETED, DRAINED, RELEASED}
MAX_SLOTS = 64
MAX_WORK = 10_000


def reconcile_ambiguous_create(*, lookup_complete: bool,
                               matching_resource_ids: Any,
                               release_receipt: bool = False
                               ) -> dict[str, Any]:
    """Choose a safe next step after a provider create response is lost.

    This is a pure provider-contract fixture, not a provider client. A complete
    lookup returning no resource permits a retry; an incomplete lookup never
    does. Any unresolved create keeps its reservation held. Release is
    acknowledged only by an explicit provider receipt.
    """
    if not isinstance(lookup_complete, bool):
        raise OutcomeValidationError("lookup_complete must be a boolean")
    if not isinstance(release_receipt, bool):
        raise OutcomeValidationError("release_receipt must be a boolean")
    if not isinstance(matching_resource_ids, (list, tuple)):
        raise OutcomeValidationError("matching_resource_ids must be a list")
    if len(matching_resource_ids) > MAX_SLOTS:
        raise OutcomeValidationError("too many matching resources")
    resources = [R.identifier(value, "resource_id")
                 for value in matching_resource_ids]
    if len(resources) != len(set(resources)):
        raise OutcomeValidationError("matching resource IDs must be unique")

    if release_receipt:
        if resources:
            raise OutcomeConflictError(
                "release receipt conflicts with a discovered resource")
        return {"action": "released", "resource_id": None,
                "reservation": "release", "create_retry_allowed": False}
    if len(resources) > 1:
        return {"action": "manual_reconcile", "resource_id": None,
                "reservation": "hold", "create_retry_allowed": False}
    if len(resources) == 1:
        return {"action": "adopt_existing", "resource_id": resources[0],
                "reservation": "hold", "create_retry_allowed": False}
    if not lookup_complete:
        return {"action": "retry_lookup", "resource_id": None,
                "reservation": "hold", "create_retry_allowed": False}
    return {"action": "retry_create", "resource_id": None,
            "reservation": "hold", "create_retry_allowed": True}


class JournalCapacityPool:
    """Operate a fixed set of logical slots using journal state as authority.

    ``session_id`` identifies this process's current observation epoch. A new
    pool instance gets a fresh ID, so an existing claim requires an explicit
    ``observe_work`` call before work, drain or release can proceed.
    """

    def __init__(self, store: OutcomeStore, intent_id: str,
                 slot_ids: Any, *, pool_id: str = "local-pool",
                 session_id: str | None = None) -> None:
        self.store = store
        self.intent_id = R.identifier(intent_id, "intent_id")
        if not isinstance(slot_ids, (list, tuple)):
            raise OutcomeValidationError("slot_ids must be a list")
        self.slot_ids = R.ref_list(slot_ids, "slot_ids", limit=MAX_SLOTS)
        if not self.slot_ids or len(self.slot_ids) != len(set(self.slot_ids)):
            raise OutcomeValidationError("pool must have 1..64 unique slots")
        self.pool_id = R.identifier(pool_id, "pool_id")
        self.session_id = R.identifier(
            session_id or f"process-{secrets.token_hex(12)}", "session_id")
        self.store.materialize().intent(self.intent_id)

    def claim(self, slot_id: str, *, session_ref: str,
              claim_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        session = R.ref(session_ref, "session_ref")
        claim = R.identifier(claim_id, "claim_id")
        data = {"schema": SCHEMA, "pool_id": self.pool_id,
                "slot_id": slot, "claim_id": claim,
                "session_ref": session, "observer_session": self.session_id}

        def check(slots: dict[str, dict[str, Any]]) -> None:
            current = slots.get(slot)
            if current is not None and current["state"] != "released":
                raise OutcomeConflictError("capacity slot is already claimed")

        return self._append(CLAIMED, slot, claim, data, check=check)

    def observe_work(self, slot_id: str, count: int, *,
                     operation_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        amount = R.integer(count, "work_count", minimum=0)
        if amount > MAX_WORK:
            raise OutcomeValidationError("work_count exceeds the local fixture bound")
        operation = R.identifier(operation_id, "operation_id")
        data = {"schema": SCHEMA, "pool_id": self.pool_id,
                "slot_id": slot, "operation_id": operation,
                "work_count": amount, "observer_session": self.session_id}

        def check(slots: dict[str, dict[str, Any]]) -> None:
            current = self._claimed(slots, slot)
            if current["state"] == "released":
                raise OutcomeTransitionError("released capacity cannot be observed")

        return self._append(OBSERVED, slot, operation, data, check=check)

    def add_work(self, slot_id: str, count: int = 1, *,
                 operation_id: str) -> dict[str, Any]:
        return self._change_work(WORK_ADDED, slot_id, count,
                                 operation_id=operation_id)

    def complete_work(self, slot_id: str, count: int = 1, *,
                      operation_id: str) -> dict[str, Any]:
        return self._change_work(WORK_COMPLETED, slot_id, count,
                                 operation_id=operation_id)

    def drain(self, slot_id: str, *, operation_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        operation = R.identifier(operation_id, "operation_id")
        data = {"schema": SCHEMA, "pool_id": self.pool_id,
                "slot_id": slot, "operation_id": operation,
                "work_count": 0, "observer_session": self.session_id}

        def check(slots: dict[str, dict[str, Any]]) -> None:
            current = self._claimed(slots, slot)
            self._require_observed(current)
            if current["state"] != "active":
                raise OutcomeTransitionError("only active capacity can be drained")
            if current["work_count"] != 0:
                raise OutcomeTransitionError("work remains; zero-work drain refused")

        return self._append(DRAINED, slot, operation, data, check=check)

    def release(self, slot_id: str, *, operation_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        operation = R.identifier(operation_id, "operation_id")
        data = {"schema": SCHEMA, "pool_id": self.pool_id,
                "slot_id": slot, "operation_id": operation,
                "observer_session": self.session_id}

        def check(slots: dict[str, dict[str, Any]]) -> None:
            current = self._claimed(slots, slot)
            if (current["state"] != "drained"
                    or current["work_count"] != 0
                    or current["observer_session"] != self.session_id
                    or current["drain_session"] != self.session_id):
                raise OutcomeTransitionError(
                    "current-session zero-work drain proof required before release")

        return self._append(RELEASED, slot, operation, data, check=check)

    def inspect(self, slot_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        state = project_capacity(self.store, self.intent_id, pool_id=self.pool_id)
        current = state["slots"].get(slot)
        if current is None:
            return {"pool_id": self.pool_id, "slot_id": slot,
                    "state": "available", "provider_resource": False}
        return {**current,
                "work_known": current.get("observer_session") == self.session_id,
                "provider_resource": False}

    def list_slots(self) -> dict[str, Any]:
        state = project_capacity(self.store, self.intent_id, pool_id=self.pool_id)
        rows = {}
        for slot in self.slot_ids:
            current = state["slots"].get(slot)
            rows[slot] = ({"pool_id": self.pool_id, "slot_id": slot,
                           "state": "available", "work_known": True,
                           "provider_resource": False}
                          if current is None else {
                              **current,
                              "work_known": current.get("observer_session") == self.session_id,
                              "provider_resource": False})
        return {"intent_id": self.intent_id, "pool_id": self.pool_id,
                "slots": rows}

    def _change_work(self, kind: str, slot_id: str, count: int, *,
                     operation_id: str) -> dict[str, Any]:
        slot = self._slot_id(slot_id)
        amount = R.integer(count, "count", minimum=1)
        if amount > MAX_WORK:
            raise OutcomeValidationError("count exceeds the local fixture bound")
        operation = R.identifier(operation_id, "operation_id")
        data = {"schema": SCHEMA, "pool_id": self.pool_id,
                "slot_id": slot, "operation_id": operation,
                "count": amount, "observer_session": self.session_id}

        def check(slots: dict[str, dict[str, Any]]) -> None:
            current = self._claimed(slots, slot)
            self._require_observed(current)
            if current["state"] != "active":
                raise OutcomeTransitionError("work requires an active capacity slot")
            if kind == WORK_COMPLETED and amount > current["work_count"]:
                raise OutcomeTransitionError("work completion exceeds observed work")
            updated = (current["work_count"] + amount if kind == WORK_ADDED
                       else current["work_count"] - amount)
            if updated > MAX_WORK:
                raise OutcomeValidationError("work count exceeds the local fixture bound")
            data["work_count"] = updated

        return self._append(kind, slot, operation, data, check=check)

    def _append(self, kind: str, slot: str, operation: str,
                data: dict[str, Any], *,
                check: Callable[[dict[str, dict[str, Any]]], None]) -> dict[str, Any]:
        key = f"capacity:{self.pool_id}:{slot}:{kind}:{operation}"
        request_data = {name: value for name, value in data.items()
                        if name not in {"observer_session", "claim_id"}}
        if kind in {WORK_ADDED, WORK_COMPLETED}:
            request_data.pop("work_count", None)
        fields = {"kind": kind, "data": request_data}
        fingerprint = _request_key(R.EVENT_APPENDED, self.intent_id, fields)
        actor = R.text(self.store.actor, "actor", limit=R.MAX_ACTOR)
        assert actor is not None

        def build(state: Any) -> _Pending:
            state.intent(self.intent_id)
            slots = _project_records(state.records, self.intent_id,
                                     self.pool_id)
            if slot not in self.slot_ids:
                raise OutcomeNotFoundError("slot is not configured in this pool")
            check(slots)
            event_data = data
            if kind != CLAIMED:
                event_data = {**data, "claim_id": slots[slot]["claim_id"]}
            event_payload = {"schema": R.EVENT_SCHEMA, "kind": kind,
                             "data": event_data, "request_hash": fingerprint}
            return _Pending(R.EVENT_APPENDED, self.intent_id, event_payload,
                            actor, key, None, None, fingerprint)

        result = self.store._execute(build, idempotency_key=key,
                                     request_hash=fingerprint)
        record = result.records[0]
        return {"intent_id": self.intent_id, "pool_id": self.pool_id,
                "slot_id": slot, "state": self.inspect(slot)["state"],
                "event_ref": record.record_id,
                "duplicate": result.duplicate,
                "provider_resource": False}

    def _slot_id(self, slot_id: str) -> str:
        slot = R.identifier(slot_id, "slot_id")
        if slot not in self.slot_ids:
            raise OutcomeNotFoundError(f"slot {slot!r} is not configured")
        return slot

    @staticmethod
    def _claimed(slots: dict[str, dict[str, Any]], slot: str) -> dict[str, Any]:
        current = slots.get(slot)
        if current is None:
            raise OutcomeNotFoundError("capacity slot has no journaled claim")
        return current

    def _require_observed(self, current: Mapping[str, Any]) -> None:
        if current.get("observer_session") != self.session_id:
            raise OutcomeStaleError(
                "work count must be explicitly observed in this process session")


def project_capacity(store: OutcomeStore, intent_id: str, *,
                     pool_id: str | None = None) -> dict[str, Any]:
    """Replay validated logical slot lifecycle facts from the outcome journal."""
    intent = R.identifier(intent_id, "intent_id")
    pool = None if pool_id is None else R.identifier(pool_id, "pool_id")
    state = store.materialize()
    state.intent(intent)
    pools: dict[str, dict[str, Any]] = {}
    for record in state.records:
        if (record.intent_id != intent or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") not in EVENTS):
            continue
        kind = record.payload["kind"]
        data = record.payload.get("data")
        if not isinstance(data, Mapping):
            raise OutcomeValidationError("capacity journal event data is invalid")
        pool_value = R.identifier(data.get("pool_id"), "pool_id")
        if pool is not None and pool_value != pool:
            continue
        slot = R.identifier(data.get("slot_id"), "slot_id")
        slots = pools.setdefault(pool_value, {})
        _apply_projected_event(slots, slot, kind, data, record)
    if pool is not None:
        slots = pools.get(pool, {})
        return {"intent_id": intent, "pool_id": pool, "slots": slots}
    return {"intent_id": intent, "pools": pools}


def _project_records(records: list[Any], intent_id: str, pool_id: str,
                     ) -> dict[str, dict[str, Any]]:
    slots: dict[str, dict[str, Any]] = {}
    for record in records:
        if (record.intent_id != intent_id or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") not in EVENTS):
            continue
        data = record.payload.get("data")
        if not isinstance(data, Mapping) or data.get("pool_id") != pool_id:
            continue
        slot = R.identifier(data.get("slot_id"), "slot_id")
        _apply_projected_event(slots, slot, record.payload["kind"], data, record)
    return slots


def _apply_projected_event(slots: dict[str, dict[str, Any]], slot: str,
                           kind: str, raw: Mapping[str, Any], record: Any) -> None:
    data = dict(raw)
    if data.get("schema") != SCHEMA:
        raise OutcomeValidationError("capacity journal schema is unsupported")
    request_data = {name: value for name, value in data.items()
                    if name not in {"observer_session", "claim_id"}}
    if kind in {WORK_ADDED, WORK_COMPLETED}:
        request_data.pop("work_count", None)
    expected_hash = _request_key(
        R.EVENT_APPENDED, record.intent_id,
        {"kind": kind, "data": request_data})
    if record.payload.get("request_hash") != expected_hash:
        raise OutcomeValidationError("capacity event request hash is invalid")
    if kind == CLAIMED:
        if set(data) != {"schema", "pool_id", "slot_id", "claim_id",
                         "session_ref", "observer_session"}:
            raise OutcomeValidationError("capacity claim fields are invalid")
        claim_id = R.identifier(data["claim_id"], "claim_id")
        R.ref(data["session_ref"], "session_ref")
        observer = R.identifier(data["observer_session"], "observer_session")
        if record.idempotency_key != f"capacity:{data['pool_id']}:{slot}:{kind}:{claim_id}":
            raise OutcomeValidationError("capacity claim idempotency key is invalid")
        previous = slots.get(slot)
        if previous is not None and previous["state"] != "released":
            raise OutcomeConflictError("capacity slot was claimed while occupied")
        slots[slot] = {"pool_id": data["pool_id"], "slot_id": slot,
                       "claim_id": claim_id, "session_ref": data["session_ref"],
                       "state": "active", "work_count": 0,
                       "observer_session": observer,
                       "drain_session": None, "claim_event_ref": record.record_id,
                       "last_event_ref": record.record_id, "seq": record.seq}
        return

    current = slots.get(slot)
    if current is None or current["state"] == "released":
        raise OutcomeNotFoundError("capacity event has no active claim")
    if data.get("claim_id") != current["claim_id"]:
        raise OutcomeStaleError("capacity event claim id is stale")
    if data.get("pool_id") != current["pool_id"]:
        raise OutcomeConflictError("capacity event pool changed")
    observer = R.identifier(data.get("observer_session"), "observer_session")
    operation = data.get("operation_id")
    if kind != OBSERVED:
        operation = R.identifier(operation, "operation_id")
    if kind == OBSERVED:
        if set(data) != {"schema", "pool_id", "slot_id", "operation_id",
                         "work_count", "observer_session", "claim_id"}:
            raise OutcomeValidationError("capacity observation fields are invalid")
        R.identifier(operation, "operation_id")
        count = R.integer(data.get("work_count"), "work_count", minimum=0)
        if count > MAX_WORK:
            raise OutcomeValidationError("capacity observation exceeds work bound")
        _check_key(record, data, kind, operation)
        current.update(state="active", work_count=count,
                       observer_session=observer, drain_session=None)
    elif kind in {WORK_ADDED, WORK_COMPLETED}:
        if set(data) != {"schema", "pool_id", "slot_id", "operation_id",
                         "count", "work_count", "observer_session", "claim_id"}:
            raise OutcomeValidationError("capacity work event fields are invalid")
        _check_key(record, data, kind, operation)
        if current["state"] != "active" or observer != current["observer_session"]:
            raise OutcomeStaleError("capacity work event is outside active observed session")
        count = R.integer(data.get("count"), "count", minimum=1)
        before = current["work_count"]
        expected = before + count if kind == WORK_ADDED else before - count
        if kind == WORK_COMPLETED and count > before:
            raise OutcomeValidationError("capacity work completion underflows")
        if expected > MAX_WORK or data.get("work_count") != expected:
            raise OutcomeValidationError("capacity work count does not replay")
        current["work_count"] = expected
    elif kind == DRAINED:
        if set(data) != {"schema", "pool_id", "slot_id", "operation_id",
                         "work_count", "observer_session", "claim_id"}:
            raise OutcomeValidationError("capacity drain fields are invalid")
        _check_key(record, data, kind, operation)
        if (current["state"] != "active" or current["work_count"] != 0
                or data.get("work_count") != 0
                or observer != current["observer_session"]):
            raise OutcomeTransitionError("capacity drain lacks current zero-work observation")
        current.update(state="drained", drain_session=observer)
    elif kind == RELEASED:
        if set(data) != {"schema", "pool_id", "slot_id", "operation_id",
                         "observer_session", "claim_id"}:
            raise OutcomeValidationError("capacity release fields are invalid")
        _check_key(record, data, kind, operation)
        if (current["state"] != "drained" or current["work_count"] != 0
                or observer != current["observer_session"]
                or observer != current["drain_session"]):
            raise OutcomeTransitionError("capacity release lacks zero-work drain proof")
        current.update(state="released", drain_session=None)
    current["last_event_ref"] = record.record_id
    current["seq"] = record.seq


def _check_key(record: Any, data: Mapping[str, Any], kind: str,
               operation_id: str) -> None:
    expected = f"capacity:{data['pool_id']}:{data['slot_id']}:{kind}:{operation_id}"
    if record.idempotency_key != expected:
        raise OutcomeValidationError("capacity event idempotency key is invalid")


__all__ = ["CLAIMED", "DRAINED", "JournalCapacityPool", "RELEASED",
           "SCHEMA", "WORK_ADDED", "WORK_COMPLETED", "OBSERVED",
           "project_capacity", "reconcile_ambiguous_create"]
