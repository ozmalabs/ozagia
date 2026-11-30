"""Small durable dispatcher for the local outcomes pilot."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .errors import (OutcomeConflictError, OutcomeStaleError,
                     OutcomeTransitionError, OutcomeValidationError)
from . import records as R
from .effects import (EffectAdapter, EffectRefusedError,
                      EffectStaleBaseError, EffectRequest)
from .store import OutcomeStore


def dispatch_once(store: OutcomeStore, intent_id: str, *,
                  worker_ref: str, assignment_ref: str | None = None,
                  baseline_ref: str | None = None,
                  binding_pin: Mapping[str, str] | None = None) -> dict[str, Any] | None:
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
    attempt_id = None
    if binding_pin is not None:
        required = ("intent_id", "revision_hash", "work_id", "attempt_id")
        if (any(not isinstance(binding_pin.get(key), str)
                or not binding_pin[key] for key in required)
                or binding_pin["intent_id"] != intent_id
                or binding_pin["revision_hash"] != frontier["revision_hash"]
                or binding_pin["work_id"] != item["work_id"]):
            raise OutcomeStaleError("host work pin does not match current frontier")
        if not isinstance(binding_pin.get("pin_ref"), str):
            raise OutcomeStaleError("host work pin is not durably recorded")
        attempt_id = binding_pin["attempt_id"]
    # ``last_seq`` advances on retry, so a worker's idempotency identity is
    # stable within one work generation but cannot resurrect a terminal
    # attempt after ``retry_work``. Assignment is included to avoid masking a
    # changed dispatch context behind the same worker identity.
    dispatch_key = hashlib.sha256(
        f"{intent_id}\0{item['work_id']}\0{item['last_seq']}\0"
        f"{worker_ref}\0{assignment_ref or ''}".encode()).hexdigest()
    try:
        return store.start_attempt(
            intent_id, item["work_id"], attempt_id=attempt_id,
            worker_ref=worker_ref,
            assignment_ref=assignment_ref,
            baseline_ref=(baseline_ref
                          or (binding_pin.get("pin_ref")
                              if binding_pin is not None else None)),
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
             assignment_ref: str | None = None,
             baseline_ref: str | None = None,
             binding_pin: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    """Dispatch one attempt, run an explicit worker, and durably finish it.

    The explicit executor may perform an authorized effect; this wrapper does
    not perform one implicitly. Success means only that the worker returned
    ``succeeded``; independent validation remains a later gate.
    """
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")
    attempt = dispatch_once(store, intent_id, worker_ref=worker_ref,
                            assignment_ref=assignment_ref,
                            baseline_ref=baseline_ref,
                            binding_pin=binding_pin)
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
    evidence: list[str] = []
    detail: str | None = None
    malformed = not isinstance(result, WorkerResult)
    if not malformed:
        try:
            evidence = R.ref_list(
                result.evidence_refs, "evidence_refs",
                limit=R.MAX_EVIDENCE_REFS)
            detail = R.detail_text(result.detail, "detail")
        except Exception:
            malformed = True
    if (not malformed
            and (not isinstance(result.outcome, str)
                 or result.outcome not in {
                     "succeeded", "failed", "cancelled", "uncertain"})):
        malformed = True
    if malformed:
        result = WorkerResult("uncertain", detail="worker returned an invalid result")
    else:
        result = WorkerResult(result.outcome, tuple(evidence), detail)
    finished = store.finish_attempt(
        intent_id, attempt["attempt_id"], result.outcome,
        evidence_refs=result.evidence_refs, detail=result.detail,
        lease_generation=attempt["lease_generation"])
    if cancellation is not None:
        raise cancellation
    return {"attempt": attempt, "finished": finished}


def run_local_effect_once(
        store: OutcomeStore, intent_id: str, *, worker_ref: str,
        target: str, expected_base: str, new_text: str,
        effect_key: str | None = None, grant_epoch: int = 1,
        assignment_ref: str | None = None) -> dict[str, Any] | None:
    """Run one bounded local one-file effect through the durable adapter.

    This is the first supported concrete worker: it can only use the existing
    atomic local edit adapter.  Refusals before replacement are definitive
    failures; uncertainty from the adapter remains uncertainty for recovery.
    It does not imply validation or user approval.
    """
    def execute(attempt: dict[str, Any]) -> WorkerResult:
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt["attempt_id"],
            target=target, expected_base=expected_base, new_text=new_text,
            effect_key=effect_key, grant_epoch=grant_epoch,
            lease_generation=attempt["lease_generation"])
        try:
            effect = EffectAdapter(store).apply(request)
        except (EffectRefusedError, EffectStaleBaseError):
            return WorkerResult("failed", detail="local effect was refused")
        evidence = ((effect.effect_ref,) if effect.effect_ref else ())
        if not effect.applied:
            return WorkerResult(
                "uncertain", evidence_refs=evidence,
                detail="local effect requires reconciliation")
        return WorkerResult("succeeded", evidence_refs=evidence,
                            detail="local effect applied")

    return run_once(store, intent_id, worker_ref=worker_ref,
                    assignment_ref=assignment_ref, executor=execute)


__all__ = ["WorkerResult", "dispatch_once", "run_local_effect_once", "run_once"]
