"""Small durable dispatcher for the local outcomes pilot."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable

from .errors import (OutcomeConflictError, OutcomeStaleError,
                     OutcomeTransitionError, OutcomeValidationError)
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
    # ``last_seq`` advances on retry, so a worker's idempotency identity is
    # stable within one work generation but cannot resurrect a terminal
    # attempt after ``retry_work``. Assignment is included to avoid masking a
    # changed dispatch context behind the same worker identity.
    dispatch_key = hashlib.sha256(
        f"{intent_id}\0{item['work_id']}\0{item['last_seq']}\0"
        f"{worker_ref}\0{assignment_ref or ''}".encode()).hexdigest()
    try:
        return store.start_attempt(
            intent_id, item["work_id"], worker_ref=worker_ref,
            assignment_ref=assignment_ref,
            idempotency_key=f"dispatch:{dispatch_key}")
    except (OutcomeConflictError, OutcomeStaleError, OutcomeTransitionError):
        # A peer won the frontier race after our read-only poll.  Dispatch is
        # a best-effort admission tick; the next tick will observe the claim.
        return None


@dataclass(frozen=True)
class WorkerResult:
    """Bounded worker response; it is not validation evidence."""

    outcome: str
    evidence_refs: tuple[str, ...] = ()
    detail: str | None = None


def run_once(store: OutcomeStore, intent_id: str, *, worker_ref: str,
             executor: Callable[[dict[str, Any]], WorkerResult],
             assignment_ref: str | None = None) -> dict[str, Any] | None:
    """Dispatch one attempt, run an explicit worker, and durably finish it.

    No network, model, or workspace effect is performed here. Success means
    only that the worker returned ``succeeded``; independent validation remains
    a later gate.
    """
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")
    attempt = dispatch_once(store, intent_id, worker_ref=worker_ref,
                            assignment_ref=assignment_ref)
    if attempt is None:
        return None
    cancellation: BaseException | None = None
    try:
        result = executor(attempt)
    except BaseException as exc:
        # An exception is ambiguous: an adapter may have applied its effect
        # before losing its response.  Only a typed, definitive pre-effect
        # failure should be reported as failed by a higher-level worker.
        result = WorkerResult("uncertain", detail="worker outcome uncertain")
        if not isinstance(exc, Exception):
            cancellation = exc
    malformed = (
        not isinstance(result, WorkerResult)
        or result.outcome not in {"succeeded", "failed", "cancelled", "uncertain"}
        or not isinstance(result.evidence_refs, tuple)
        or any(not isinstance(ref, str) for ref in result.evidence_refs)
        or (result.detail is not None and not isinstance(result.detail, str))
    )
    if malformed:
        result = WorkerResult("uncertain", detail="worker returned an invalid result")
    elif result.detail is not None:
        # Keep malformed/oversized worker metadata from making durable finish
        # fail after the worker may already have performed an effect.
        result = WorkerResult(result.outcome, result.evidence_refs,
                              result.detail[:2000])
    finished = store.finish_attempt(
        intent_id, attempt["attempt_id"], result.outcome,
        evidence_refs=result.evidence_refs, detail=result.detail,
        lease_generation=attempt["lease_generation"])
    if cancellation is not None:
        raise cancellation
    return {"attempt": attempt, "finished": finished}


__all__ = ["WorkerResult", "dispatch_once", "run_once"]
