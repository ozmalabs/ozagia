"""Deterministic local provider adapter fixture for Stage 6 contract tests.

Receipts are stored as generic events in the canonical outcomes journal. The
fixture creates no VM, container, grant or cloud resource and is not provider
exit evidence.
"""
from __future__ import annotations

import hashlib
from typing import Any

from .errors import OutcomeConflictError, OutcomeTransitionError, OutcomeValidationError
from .store import OutcomeStore

_EVENT_PREFIX = "provider_fixture."
_STATES = {"provisioned", "drained", "released"}


class LocalProviderFixture:
    """Journal-backed simulation of idempotent provider lifecycle operations."""

    def __init__(self, store: OutcomeStore, intent_id: str, *,
                 fixture_id: str = "stage6-local") -> None:
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise OutcomeValidationError("fixture_id must be nonempty text")
        store.materialize().intent(intent_id)
        self.store = store
        self.intent_id = intent_id
        self.fixture_id = fixture_id

    def provision(self, resource_key: str, *,
                  lose_response: bool = False) -> dict[str, Any]:
        key = self._key(resource_key)
        current = self.inspect(key)
        if current["state"] != "absent":
            if current["state"] == "provisioned":
                return current
            raise OutcomeTransitionError("resource cannot be provisioned in this state")
        resource_id = "fixture-" + hashlib.sha256(
            f"{self.intent_id}:{self.fixture_id}:{key}".encode()).hexdigest()[:20]
        receipt = {"receipt_id": f"create-{resource_id}",
                   "resource_id": resource_id, "operation": "create"}
        self._append("created", key, {"resource_id": resource_id,
                                       "receipt": receipt})
        if lose_response:
            # Durable creation has happened, but simulate the caller losing
            # the response. Reopening and inspecting recovers the same receipt.
            return {"resource_key": key, "state": "uncertain",
                    "resource_id": None, "receipt": None}
        return self.inspect(key)

    def inspect(self, resource_key: str) -> dict[str, Any]:
        key = self._key(resource_key)
        rows = self._rows(key)
        if not rows:
            return {"resource_key": key, "state": "absent",
                    "resource_id": None, "receipt": None}
        created = rows[0]["data"]
        state = "provisioned"
        for row in rows[1:]:
            state = {"drained": "drained", "released": "released"}.get(
                row["kind"], state)
        return {"resource_key": key, "state": state,
                "resource_id": created["resource_id"],
                "receipt": created["receipt"]}

    def drain(self, resource_key: str) -> dict[str, Any]:
        key = self._key(resource_key)
        current = self.inspect(key)
        if current["state"] == "drained":
            return current
        if current["state"] != "provisioned":
            raise OutcomeTransitionError("only a provisioned resource can be drained")
        self._append("drained", key, {"resource_id": current["resource_id"],
                                       "receipt": {
                                           "receipt_id": f"drain-{current['resource_id']}",
                                           "resource_id": current["resource_id"],
                                           "operation": "drain"}})
        return self.inspect(key)

    def release(self, resource_key: str) -> dict[str, Any]:
        key = self._key(resource_key)
        current = self.inspect(key)
        if current["state"] == "released":
            return current
        if current["state"] != "drained":
            raise OutcomeTransitionError("verified drain is required before release")
        self._append("released", key, {"resource_id": current["resource_id"],
                                        "receipt": {
                                            "receipt_id": f"release-{current['resource_id']}",
                                            "resource_id": current["resource_id"],
                                            "operation": "release"}})
        return self.inspect(key)

    def _append(self, suffix: str, resource_key: str,
                details: dict[str, Any]) -> None:
        self.store.append_event(
            self.intent_id, _EVENT_PREFIX + suffix,
            {"fixture_id": self.fixture_id, "resource_key": resource_key,
             **details},
            idempotency_key=f"{self.fixture_id}:{resource_key}:{suffix}")

    def _rows(self, resource_key: str) -> list[dict[str, Any]]:
        state = self.store.materialize()
        rows = []
        for record in state.records:
            if record.event != "event.appended" or record.intent_id != self.intent_id:
                continue
            data = record.payload.get("data", {})
            if (record.payload.get("kind", "").startswith(_EVENT_PREFIX)
                    and data.get("fixture_id") == self.fixture_id
                    and data.get("resource_key") == resource_key):
                rows.append({"kind": record.payload["kind"].removeprefix(_EVENT_PREFIX),
                             "data": data})
        if any(kind not in _STATES and kind != "created" for kind in
               (row["kind"] for row in rows)):
            raise OutcomeConflictError("provider fixture journal has unknown lifecycle state")
        if rows:
            created = rows[0]
            if created["kind"] != "created":
                raise OutcomeConflictError(
                    "provider fixture journal has invalid lifecycle order")
            resource_id = created["data"].get("resource_id")
            if not isinstance(resource_id, str) or not resource_id:
                raise OutcomeConflictError(
                    "provider fixture create record has no resource ID")
            expected_order = {"created": 0, "drained": 1, "released": 2}
            previous = -1
            for index, row in enumerate(rows):
                kind = row["kind"]
                data = row["data"]
                position = expected_order[kind]
                if position <= previous:
                    raise OutcomeConflictError(
                        "provider fixture journal has duplicate or out-of-order lifecycle records")
                previous = position
                if data.get("resource_id") != resource_id:
                    raise OutcomeConflictError(
                        "provider fixture lifecycle record changed resource ID")
                receipt = data.get("receipt")
                receipt_operation = {"created": "create", "drained": "drain",
                                     "released": "release"}[kind]
                if (not isinstance(receipt, dict)
                        or receipt.get("resource_id") != resource_id
                        or receipt.get("operation") != receipt_operation
                        or not isinstance(receipt.get("receipt_id"), str)
                        or not receipt["receipt_id"]):
                    raise OutcomeConflictError(
                        "provider fixture lifecycle receipt is invalid")
                if (kind == "released"
                        and (index == 0 or rows[index - 1]["kind"] != "drained")):
                    raise OutcomeConflictError(
                        "provider fixture release lacks a drain receipt")
        return rows

    @staticmethod
    def _key(value: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 100:
            raise OutcomeValidationError("resource_key must be nonempty text up to 100 chars")
        return value.strip()
