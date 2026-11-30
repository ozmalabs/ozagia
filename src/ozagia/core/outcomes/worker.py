"""Small durable dispatcher for the local outcomes pilot."""

from __future__ import annotations

from typing import Any

from .errors import OutcomeValidationError
from .store import OutcomeStore


def dispatch_once(store: OutcomeStore, intent_id: str, *,
                  worker_ref: str, assignment_ref: str | None = None) -> dict[str, Any] | None:
    """Start one eligible work item, or return ``None`` when the frontier is empty.

    This is admission/orchestration only. It does not execute an effect or
    infer success; the worker must later report a bounded attempt result.
    ``start_attempt`` revalidates the revision and competing attempts under
    the journal lock, so a stale concurrent poll cannot claim the same item.
    """
    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    frontier = store.ready_work(intent_id, limit=1)
    if not frontier["items"]:
        return None
    item = frontier["items"][0]
    return store.start_attempt(
        intent_id, item["work_id"], worker_ref=worker_ref,
        assignment_ref=assignment_ref,
        idempotency_key=f"dispatch:{intent_id}:{item['work_id']}:{worker_ref}")


__all__ = ["dispatch_once"]
