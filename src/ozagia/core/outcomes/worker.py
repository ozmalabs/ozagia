"""Small durable dispatcher for the local outcomes pilot."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from threading import Event, Lock
import time
from typing import Any, Callable, Mapping

from .errors import (OutcomeConflictError, OutcomeStaleError,
                     OutcomeTransitionError, OutcomeValidationError)
from . import records as R
from .effects import (EffectAdapter, EffectRefusedError,
                      EffectStaleBaseError, EffectRequest)
from .store import OutcomeStore

_cancel_lock = Lock()
_cancel_events: dict[tuple[str, str], Event] = {}


class _AttemptCancellationEvent:
    """Cooperative signal combining local wakeup and durable journal polling.

    In-process requests set the local event immediately. Requests issued by a
    separate CLI/client process are observed by replaying the one canonical
    outcomes journal; no second cancellation store or remote workflow journal
    is introduced.
    """

    def __init__(self, store: OutcomeStore, attempt_id: str) -> None:
        self._store = store
        self._attempt_id = attempt_id
        self._local = Event()

    def set(self) -> None:
        self._local.set()

    def is_set(self) -> bool:
        if self._local.is_set():
            return True
        try:
            state = self._store.materialize()
        except Exception:
            # An unreadable canonical journal cannot authorize the effect to
            # continue. The caller will fail closed when it next reads state.
            return True
        attempt = state.attempts.get(self._attempt_id)
        if attempt is None or attempt.state != "running":
            # Explicit stop, timeout, and per-work revocation transitions
            # terminalize the attempt in the canonical journal. A worker in
            # another process has no in-memory event to signal, so treat that
            # durable transition as its cooperative wake-up condition.
            return True
        return any(
            item.payload.get("attempt_id") == self._attempt_id
            and item.payload.get("status") == "pending"
            for item in state.cancellation_requests.values())

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            remaining = (None if deadline is None
                         else max(0.0, deadline - time.monotonic()))
            if remaining == 0.0:
                return self.is_set()
            self._local.wait(0.05 if remaining is None else
                             min(0.05, remaining))
        return True


def signal_attempt_cancel(store: OutcomeStore, attempt_id: str) -> None:
    """Signal a cooperative worker in this process after journal cancellation."""
    key = (str(store.directory), attempt_id)
    with _cancel_lock:
        event = _cancel_events.get(key)
    if event is not None:
        event.set()


def _terminal_run_result(store: OutcomeStore, intent_id: str,
                         started: Mapping[str, Any]) -> dict[str, Any] | None:
    state = store.materialize()
    attempt = state.attempts.get(started.get("attempt_id"))
    if (attempt is None or attempt.intent_id != intent_id
            or attempt.state != "terminal"):
        return None
    record = next((item for item in state.records
                   if item.record_id == attempt.finish_record_id), None)
    if record is None:
        return None
    return {
        "attempt": dict(started),
        "finished": {
            "attempt_id": attempt.attempt_id,
            "work_id": attempt.work_id,
            "intent_id": intent_id,
            "revision": attempt.revision,
            "revision_hash": attempt.revision_hash,
            "state": attempt.state,
            "outcome": attempt.outcome,
            "lease_generation": attempt.lease_generation,
            "duplicate": True,
            "record_id": record.record_id,
            "record": record.to_dict(),
            "expertise_pins": [dict(item) for item in attempt.expertise_pins],
        },
        "interrupted": True,
    }


def dispatch_once(store: OutcomeStore, intent_id: str, *,
                  worker_ref: str, assignment_ref: str | None = None,
                  work_id: str | None = None,
                  baseline_ref: str | None = None,
                  binding_pin: Mapping[str, str] | None = None,
                  expertise_ids: Any = (),
                  quota_reservation_id: str | None = None,
                  quota_reservations_by_work: Mapping[str, str] | None = None,
                  ) -> dict[str, Any] | None:
    """Start one eligible work item, or return ``None`` when the frontier is empty.

    This is admission/orchestration only. It does not execute an effect or
    infer success; the worker must later report a bounded attempt result.
    ``start_attempt`` revalidates the revision and competing attempts under
    the journal lock, so a stale concurrent poll cannot claim the same item.
    """
    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    if (quota_reservations_by_work is not None
            and not isinstance(quota_reservations_by_work, Mapping)):
        raise OutcomeValidationError("quota_reservations_by_work must be a mapping")
    intent_value = R.identifier(intent_id, "intent_id")
    if work_id is None:
        frontier = store.ready_work(intent_value, limit=1)
        if not frontier["items"]:
            return None
        item = frontier["items"][0]
        dispatch_revision_hash = frontier["revision_hash"]
    else:
        selected_work = R.identifier(work_id, "work_id")
        current = store.materialize()
        intent_state = current.intent(intent_value)
        work_state = current.work.get(selected_work)
        if work_state is None or work_state.intent_id != intent_value:
            return None
        item = work_state.to_dict()
        dispatch_revision_hash = intent_state.current_revision.revision_hash
    attempt_id = None
    if binding_pin is not None:
        required = ("intent_id", "revision_hash", "work_id", "attempt_id")
        if (any(not isinstance(binding_pin.get(key), str)
                or not binding_pin[key] for key in required)
                or binding_pin["intent_id"] != intent_id
                or binding_pin["revision_hash"] != dispatch_revision_hash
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
        f"{intent_value}\0{item['work_id']}\0{item['last_seq']}\0"
        f"{worker_ref}\0{assignment_ref or ''}".encode()).hexdigest()
    try:
        return store.start_attempt(
            intent_value, item["work_id"], attempt_id=attempt_id,
            worker_ref=worker_ref,
            assignment_ref=assignment_ref,
            baseline_ref=(binding_pin.get("pin_ref")
                          if binding_pin is not None else baseline_ref),
            expertise_ids=expertise_ids,
            quota_reservation_id=(
                quota_reservation_id
                if quota_reservation_id is not None else
                (quota_reservations_by_work or {}).get(item["work_id"])),
            revision_hash=dispatch_revision_hash,
            idempotency_key=f"dispatch:{dispatch_key}")
    except OutcomeTransitionError as exc:
        if getattr(exc, "code", None) == "outcomes.quota_required":
            raise
        # A peer may have won the frontier race after our read-only poll.
        return None
    except (OutcomeConflictError, OutcomeStaleError):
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
             work_id: str | None = None,
             assignment_ref: str | None = None,
             baseline_ref: str | None = None,
             binding_pin: Mapping[str, str] | None = None,
             expertise_ids: Any = (),
             quota_reservation_id: str | None = None,
             quota_reservations_by_work: Mapping[str, str] | None = None,
             ) -> dict[str, Any] | None:
    """Dispatch one attempt, run an explicit worker, and durably finish it.

    The explicit executor may perform an authorized effect; this wrapper does
    not perform one implicitly. Success means only that the worker returned
    ``succeeded``; independent validation remains a later gate.
    """
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")
    attempt = dispatch_once(store, intent_id, worker_ref=worker_ref,
                            work_id=work_id,
                            assignment_ref=assignment_ref,
                            baseline_ref=baseline_ref,
                            binding_pin=binding_pin,
                            expertise_ids=expertise_ids,
                            quota_reservation_id=quota_reservation_id,
                            quota_reservations_by_work=quota_reservations_by_work)
    if attempt is None:
        return None
    cancel_event = _AttemptCancellationEvent(store, attempt["attempt_id"])
    cancel_key = (str(store.directory), attempt["attempt_id"])
    with _cancel_lock:
        _cancel_events[cancel_key] = cancel_event
    cancellation: BaseException | None = None
    try:
        terminal = _terminal_run_result(store, intent_id, attempt)
        if terminal is not None:
            return terminal
        try:
            # Resolve exact pins immediately before worker setup. Executors
            # may cooperatively observe cancel_event while running.
            from .expertise import worker_context
            worker_attempt = dict(attempt)
            worker_attempt["worker_context"] = worker_context(
                store, intent_id, attempt["attempt_id"])
            worker_attempt["cancel_event"] = cancel_event
            if cancel_event.is_set():
                terminal = _terminal_run_result(store, intent_id, attempt)
                if terminal is not None:
                    return terminal
            result = executor(worker_attempt)
        except BaseException as exc:
            # An exception is ambiguous: an adapter may have applied its
            # effect before losing its response. Only a typed, definitive
            # pre-effect failure should be reported as failed by a higher
            # level worker.
            result = WorkerResult("uncertain", detail="worker outcome uncertain")
            if not isinstance(exc, Exception):
                cancellation = exc
        terminal = _terminal_run_result(store, intent_id, attempt)
        if terminal is not None:
            if cancellation is not None:
                raise cancellation
            return terminal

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
            result = WorkerResult(
                "uncertain", detail="worker returned an invalid result")
        else:
            result = WorkerResult(result.outcome, tuple(evidence), detail)
        try:
            finished = store.finish_attempt(
                intent_id, attempt["attempt_id"], result.outcome,
                evidence_refs=result.evidence_refs, detail=result.detail,
                lease_generation=attempt["lease_generation"])
        except OutcomeTransitionError:
            # Revocation/stop may have terminalized the attempt between the
            # preceding read and this finish write. The journal wins.
            terminal = _terminal_run_result(store, intent_id, attempt)
            if terminal is None:
                raise
            if cancellation is not None:
                raise cancellation
            return terminal
        if cancellation is not None:
            raise cancellation
        return {"attempt": attempt, "finished": finished}
    finally:
        with _cancel_lock:
            if _cancel_events.get(cancel_key) is cancel_event:
                del _cancel_events[cancel_key]


def resume_once(
        store: OutcomeStore, intent_id: str, attempt_id: str, *,
        checkpoint_ref: str, worker_ref: str, lease_generation: int,
        executor: Callable[[dict[str, Any]], WorkerResult],
        scope_link_id: str | None = None,
        remote_fence: Callable[[Any, Any, str, int, str | None], Any] | None = None,
        actor: str | None = None,
        now_ms: int | None = None) -> dict[str, Any]:
    """Hand off one active attempt and execute from its journaled checkpoint.

    This runs the replacement executor in the caller's process. It exercises
    the local resume contract and lease fence; it does not prove an OS process
    restart, host-to-host transfer or remote worker lifecycle. Executor
    selection stays with the caller: this function never substitutes a model
    or other fallback, and validates the explicit executor before committing
    the worker handoff.
    """
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")
    from .portable_checkpoint import claim_resume, replace_attempt_worker

    handoff = replace_attempt_worker(
        store, intent_id, attempt_id, checkpoint_ref=checkpoint_ref,
        replacement_worker_ref=worker_ref, lease_generation=lease_generation,
        scope_link_id=scope_link_id, remote_fence=remote_fence,
        actor=actor, now_ms=now_ms)
    state = store.materialize()
    current = state.attempts.get(attempt_id)
    if (current is None or current.intent_id != intent_id
            or current.state != "running"
            or current.worker_ref != worker_ref
            or current.lease_generation != lease_generation):
        raise OutcomeStaleError("replacement lease is no longer current")
    work = state.work.get(current.work_id)
    if (work is None
            or work.revision_hash != state.intent(intent_id).revision_hash
            or current.revision_hash != state.intent(intent_id).revision_hash):
        raise OutcomeStaleError("replacement work is no longer current")
    from .store import _unresolved_effects
    if _unresolved_effects(state, intent_id, attempt_id=attempt_id):
        raise OutcomeTransitionError(
            "replacement attempt has an unresolved effect before resume")
    replacement_record = next(
        record for record in state.records
        if record.record_id == handoff["record_id"])
    replacement_data = replacement_record.payload["data"]
    if work.project_ref is not None:
        link_id = replacement_data.get("scope_link_id")
        scope = state.project_scopes.get(link_id)
        getuid = getattr(os, "getuid", None)
        principal = f"local-user:{getuid()}" if callable(getuid) else None
        if (scope is None or scope.payload.get("scope_ref")
                != replacement_data.get("scope_ref")
                or scope.payload.get("epoch") != replacement_data.get("scope_epoch")
                or scope.payload.get("project_id") != work.project_ref
                or scope.payload.get("principal") != principal
                or "write" not in scope.payload.get("capabilities", ())):
            raise OutcomeStaleError("replacement project write scope was revoked")
    checkpoint_record = next(
        record for record in state.records
        if record.record_id == checkpoint_ref)
    checkpoint = checkpoint_record.payload["data"]["checkpoint"]
    admission = claim_resume(
        store, intent_id, attempt_id, checkpoint_ref=checkpoint_ref,
        worker_ref=worker_ref, lease_generation=lease_generation,
        actor=actor, now_ms=now_ms)
    if admission["duplicate"]:
        return {"handoff": handoff, "resume_admission": admission,
                "resumed": False, "duplicate": True,
                "attempt": current.to_dict()}
    cancel_event = _AttemptCancellationEvent(store, attempt_id)
    cancel_key = (str(store.directory), attempt_id)
    with _cancel_lock:
        _cancel_events[cancel_key] = cancel_event
    worker_attempt = current.to_dict()
    worker_attempt["portable_checkpoint"] = dict(checkpoint)
    from .expertise import worker_context
    worker_attempt["worker_context"] = worker_context(
        store, intent_id, attempt_id)
    worker_attempt["cancel_event"] = cancel_event
    try:
        # The durable admission is the executor start boundary. Re-read all
        # mutable authority immediately before entering caller code as a claim
        # wrapper or concurrent revocation may have changed state meanwhile.
        start_state = store.materialize()
        start_intent = start_state.intent(intent_id)
        start_attempt = start_state.attempts.get(attempt_id)
        start_work = (start_state.work.get(start_attempt.work_id)
                      if start_attempt is not None else None)
        if (start_attempt is None or start_attempt.state != "running"
                or start_attempt.worker_ref != worker_ref
                or start_attempt.lease_generation != lease_generation
                or start_work is None
                or start_intent.revision_hash != start_attempt.revision_hash
                or start_work.revision_hash != start_intent.revision_hash):
            raise OutcomeStaleError("replacement lease or revision changed before executor start")
        if _unresolved_effects(start_state, intent_id, attempt_id=attempt_id):
            raise OutcomeTransitionError(
                "replacement attempt has an unresolved effect before executor start")
        if start_work.project_ref is not None:
            link_id = replacement_data.get("scope_link_id")
            scope = start_state.project_scopes.get(link_id)
            getuid = getattr(os, "getuid", None)
            principal = f"local-user:{getuid()}" if callable(getuid) else None
            if (scope is None
                    or scope.payload.get("scope_ref") != replacement_data.get("scope_ref")
                    or scope.payload.get("epoch") != replacement_data.get("scope_epoch")
                    or scope.payload.get("project_id") != start_work.project_ref
                    or scope.payload.get("principal") != principal
                    or "write" not in scope.payload.get("capabilities", ())):
                raise OutcomeStaleError(
                    "replacement project write scope changed before executor start")
        try:
            response = executor(worker_attempt)
        except Exception:
            response = WorkerResult("uncertain", detail="replacement outcome uncertain")
        terminal = _terminal_run_result(store, intent_id, current.to_dict())
        if terminal is not None:
            return {"handoff": handoff, "resume_admission": admission,
                    "resumed": True,
                    "interrupted": True, **terminal}
        malformed = not isinstance(response, WorkerResult)
        if not malformed:
            try:
                evidence = R.ref_list(
                    response.evidence_refs, "evidence_refs",
                    limit=R.MAX_EVIDENCE_REFS)
                detail = R.detail_text(response.detail, "detail")
                if response.outcome not in {
                        "succeeded", "failed", "cancelled", "uncertain"}:
                    malformed = True
                else:
                    response = WorkerResult(response.outcome,
                                            tuple(evidence), detail)
            except Exception:
                malformed = True
        if malformed:
            response = WorkerResult(
                "uncertain", detail="replacement returned an invalid result")
        try:
            finished = store.finish_attempt(
                intent_id, attempt_id, response.outcome,
                evidence_refs=response.evidence_refs, detail=response.detail,
                lease_generation=lease_generation,
                idempotency_key=(f"replacement-finish:{attempt_id}:"
                                 f"{lease_generation}"), now_ms=now_ms)
        except OutcomeTransitionError:
            terminal = _terminal_run_result(store, intent_id, current.to_dict())
            if terminal is None:
                raise
            return {"handoff": handoff, "resume_admission": admission,
                    "resumed": True,
                    "interrupted": True, **terminal}
        return {"handoff": handoff, "resume_admission": admission,
                "resumed": True,
                "attempt": worker_attempt, "finished": finished}
    finally:
        with _cancel_lock:
            if _cancel_events.get(cancel_key) is cancel_event:
                del _cancel_events[cancel_key]


def run_local_effect_once(
        store: OutcomeStore, intent_id: str, *, worker_ref: str,
        target: str, expected_base: str, new_text: str,
        effect_key: str | None = None, grant_epoch: int = 1,
        assignment_ref: str | None = None,
        expertise_ids: Any = (),
        quota_reservation_id: str | None = None
        ) -> dict[str, Any] | None:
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
                    assignment_ref=assignment_ref, executor=execute,
                    expertise_ids=expertise_ids,
                    quota_reservation_id=quota_reservation_id)


__all__ = ["WorkerResult", "dispatch_once", "resume_once",
           "run_local_effect_once", "run_once"]
