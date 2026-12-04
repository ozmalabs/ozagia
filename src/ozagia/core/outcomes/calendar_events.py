"""Offline scheduled-occurrence coordination in the canonical outcomes journal.

This module accepts caller-supplied local occurrence data and can run an
explicit bounded local executor after durable admission. It does not contact a
calendar provider or send messages. It never authorizes a required gate.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any

from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from .store import OutcomeStore, _Pending, _request_key
from . import state as S

EVENT_KIND = "calendar.occurrence"
SCHEMA = "ozagia.outcomes.calendar_occurrence.v1"
POLICIES = frozenset({"inspect", "notify", "proceed"})
MAX_OCCURRENCE_REVISION = 2**31 - 1
MAX_CATCH_UP_PAGE = 1000
MAX_RECOVERY_SCAN = 10_000
MAX_SUPERVISOR_CYCLES = 10_000
REEVALUATION_KIND = "calendar.reevaluation"
REEVALUATION_SCHEMA = "ozagia.outcomes.calendar_reevaluation.v1"
REEVALUATION_TRIGGERS = frozenset({"scheduled", "advisory_timeout"})
REEVALUATION_DECISIONS = frozenset({"admit", "hold"})
EXECUTION_STARTED_KIND = "calendar.execution_started"
EXECUTION_STARTED_SCHEMA = "ozagia.outcomes.calendar_execution_started.v1"
EXECUTION_RESULT_KIND = "calendar.execution_result"
EXECUTION_RESULT_SCHEMA = "ozagia.outcomes.calendar_execution_result.v1"
OCCURRENCE_CANCELLED_KIND = "calendar.occurrence_cancelled"
OCCURRENCE_CANCELLED_SCHEMA = "ozagia.outcomes.calendar_occurrence_cancelled.v1"


def admit_occurrence(
    store: OutcomeStore,
    intent_id: str,
    *,
    occurrence_id: str,
    revision: int,
    scheduled_at_ms: int,
    policy: str,
    actor: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Append one synthetic occurrence revision to the outcomes journal.

    Revisions begin at one and must increase without gaps. An identical retry
    of the current revision is idempotent; a conflicting retry uses the same
    deterministic idempotency key and is rejected by ``OutcomeStore``. An old
    revision cannot replace a newer projection. A new revision records a
    ``rescheduled`` action but never executes its policy.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    occurrence_value = R.identifier(occurrence_id, "occurrence_id")
    revision_value = R.integer(revision, "revision", minimum=1)
    if revision_value > MAX_OCCURRENCE_REVISION:
        raise OutcomeValidationError(
            f"revision exceeds {MAX_OCCURRENCE_REVISION}")
    scheduled_value = R.timestamp(scheduled_at_ms, "scheduled_at_ms")
    if not isinstance(policy, str) or policy not in POLICIES:
        raise OutcomeValidationError(
            "policy must be one of inspect, notify or proceed")

    existing = project_occurrences(store, intent_value).get(occurrence_value)
    current_revision = existing["revision"] if existing is not None else 0
    if revision_value < current_revision:
        raise OutcomeStaleError(
            f"occurrence revision {revision_value} is older than current "
            f"revision {current_revision}")
    if revision_value > current_revision + 1:
        raise OutcomeValidationError(
            f"occurrence revision must be {current_revision + 1}")

    action = "scheduled" if revision_value == 1 else "rescheduled"
    data = {
        "schema": SCHEMA,
        "occurrence_id": occurrence_value,
        "revision": revision_value,
        "scheduled_at_ms": scheduled_value,
        "policy": policy,
        "action": action,
    }
    key = f"calendar-occurrence:{occurrence_value}:revision:{revision_value}"
    appended = store.append_event(
        intent_value, EVENT_KIND, data,
        actor=actor,
        idempotency_key=key,
        now_ms=now_ms,
    )
    return {
        "schema": SCHEMA,
        "intent_id": intent_value,
        "occurrence_id": occurrence_value,
        "revision": revision_value,
        "scheduled_at_ms": scheduled_value,
        "policy": policy,
        "action": action,
        "event_ref": appended["event_ref"],
        "duplicate": appended["duplicate"],
    }


def project_occurrences(
    store: OutcomeStore,
    intent_id: str,
) -> dict[str, dict[str, Any]]:
    """Rebuild each occurrence's latest admitted revision from journal replay."""
    intent_value = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    return _project_occurrences(state, intent_value)


def _project_occurrences(state: Any, intent_value: str, *,
                         through_seq: int | None = None
                         ) -> dict[str, dict[str, Any]]:
    state.intent(intent_value)
    result: dict[str, dict[str, Any]] = {}
    for record in state.records:
        if through_seq is not None and record.seq > through_seq:
            break
        if record.intent_id != intent_value or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        if payload.get("kind") == OCCURRENCE_CANCELLED_KIND:
            data = payload.get("data")
            fields = {
                "schema", "occurrence_id", "schedule_revision",
                "source_id_hash", "source_digest", "uid_hash", "sequence",
            }
            if (not isinstance(data, dict)
                    or data.get("schema") != OCCURRENCE_CANCELLED_SCHEMA
                    or set(data) != fields):
                raise OutcomeValidationError(
                    "journaled calendar cancellation fields are invalid")
            occurrence_id = R.identifier(data["occurrence_id"], "occurrence_id")
            revision = R.integer(data["schedule_revision"],
                                 "schedule_revision", minimum=1)
            source_hash = R._hash(data["source_id_hash"], "source_id_hash")
            source_digest = R._hash(data["source_digest"], "source_digest")
            uid_hash = R._hash(data["uid_hash"], "uid_hash")
            sequence = R.integer(data["sequence"], "sequence", minimum=1)
            if sequence > 2**31 - 1:
                raise OutcomeValidationError(
                    "journaled cancellation sequence exceeds its bound")
            current = result.get(occurrence_id)
            if (current is None or current["revision"] != revision
                    or current.get("cancelled")):
                raise OutcomeValidationError(
                    "journaled cancellation does not bind the active schedule")
            expected_key = (
                f"calendar-occurrence-cancel:{occurrence_id}:revision:{revision}")
            if record.idempotency_key != expected_key:
                raise OutcomeValidationError(
                    "journaled calendar cancellation key is inconsistent")
            current["cancelled"] = True
            current["cancellation_ref"] = record.record_id
            current["cancellation_seq"] = record.seq
            current["source_id_hash"] = source_hash
            current["source_digest"] = source_digest
            current["uid_hash"] = uid_hash
            current["source_sequence"] = sequence
            continue
        if payload.get("kind") != EVENT_KIND:
            continue
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            continue
        allowed_fields = {
            "schema", "occurrence_id", "revision", "scheduled_at_ms",
            "policy", "action",
        }
        if set(data) != allowed_fields:
            raise OutcomeValidationError(
                "journaled calendar occurrence has unsupported or missing fields")
        occurrence_id = R.identifier(data.get("occurrence_id"),
                                     "occurrence_id")
        revision = R.integer(data.get("revision"), "revision", minimum=1)
        if revision > MAX_OCCURRENCE_REVISION:
            raise OutcomeValidationError(
                f"journaled calendar occurrence revision exceeds "
                f"{MAX_OCCURRENCE_REVISION}")
        scheduled_at_ms = R.timestamp(
            data.get("scheduled_at_ms"), "scheduled_at_ms")
        policy = data.get("policy")
        if not isinstance(policy, str) or policy not in POLICIES:
            raise OutcomeValidationError(
                "journaled calendar occurrence policy is unsupported")
        previous = result.get(occurrence_id)
        expected_revision = (previous["revision"] + 1
                             if previous is not None else 1)
        action = "scheduled" if revision == 1 else "rescheduled"
        expected_key = (
            f"calendar-occurrence:{occurrence_id}:revision:{revision}")
        if revision != expected_revision:
            raise OutcomeValidationError(
                "journaled calendar occurrence revisions are not consecutive")
        if data.get("action") != action:
            raise OutcomeValidationError(
                "journaled calendar occurrence action is inconsistent")
        if record.idempotency_key != expected_key:
            raise OutcomeValidationError(
                "journaled calendar occurrence idempotency key is inconsistent")
        result[occurrence_id] = {
            "occurrence_id": occurrence_id,
            "revision": revision,
            "scheduled_at_ms": scheduled_at_ms,
            "policy": policy,
            "action": action,
            "event_ref": record.record_id,
            "seq": record.seq,
        }
    return result


def due_occurrences(
    store: OutcomeStore,
    intent_id: str,
    *,
    now_ms: int,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Return a bounded catch-up page of due, not-yet-evaluated schedules.

    The first page captures the journal cursor. Pass its ``snapshot_seq`` to
    every continuation page so concurrent appends cannot add, remove or move
    items within that traversal. Occurrences are ordered by id, and a
    reschedule supersedes the previous revision. This is an offline queue
    view: it does not evaluate policy or perform an effect.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    now_value = R.timestamp(now_ms, "now_ms")
    limit_value = R.integer(limit, "limit", minimum=1)
    if limit_value > MAX_CATCH_UP_PAGE:
        raise OutcomeValidationError(
            f"limit exceeds {MAX_CATCH_UP_PAGE}")
    after_value = (R.identifier(after_occurrence_id, "after_occurrence_id")
                   if after_occurrence_id is not None else None)
    state = store.materialize()
    snapshot_value = (state.cursor if snapshot_seq is None else
                      R.integer(snapshot_seq, "snapshot_seq", minimum=1))
    if snapshot_value > state.cursor:
        raise OutcomeValidationError("snapshot_seq is ahead of the journal")
    schedules = _project_occurrences(
        state, intent_value, through_seq=snapshot_value)
    reevaluations = _project_reevaluations(
        state, intent_value, through_seq=snapshot_value)
    pending = [
        item for key, item in schedules.items()
        if item["scheduled_at_ms"] <= now_value
        and not item.get("cancelled", False)
        and (item["occurrence_id"], item["revision"]) not in reevaluations
        and (after_value is None or item["occurrence_id"] > after_value)
    ]
    pending.sort(key=lambda item: item["occurrence_id"])
    page = pending[:limit_value]
    return {
        "items": page,
        "next_after_occurrence_id": (
            page[-1]["occurrence_id"] if len(pending) > limit_value else None),
        "has_more": len(pending) > limit_value,
        "as_of_ms": now_value,
        "snapshot_seq": snapshot_value,
    }


def due_notify_occurrences(
    store: OutcomeStore,
    intent_id: str,
    *,
    now_ms: int,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    limit: int = 100,
    handled_revisions: set[tuple[str, int]] | None = None,
    allowed_occurrence_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Page due notify schedules at a stable journal snapshot.

    Unlike :func:`due_occurrences`, this includes schedules with a prior
    reevaluation so a supervisor can report their notification as already
    handled or uncertain without retrying it.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    now_value = R.timestamp(now_ms, "now_ms")
    limit_value = R.integer(limit, "limit", minimum=1)
    if limit_value > MAX_CATCH_UP_PAGE:
        raise OutcomeValidationError(
            f"limit exceeds {MAX_CATCH_UP_PAGE}")
    after_value = (None if after_occurrence_id is None else
                   R.identifier(after_occurrence_id, "after_occurrence_id"))
    handled = handled_revisions or set()
    if not isinstance(handled, set) or len(handled) > 10_000:
        raise OutcomeValidationError("handled_revisions must be a bounded set")
    for occurrence_id, revision in handled:
        R.identifier(occurrence_id, "handled occurrence_id")
        R.integer(revision, "handled schedule_revision", minimum=1)
    allowed = allowed_occurrence_ids
    if allowed is not None:
        if not isinstance(allowed, set) or len(allowed) > 10_000:
            raise OutcomeValidationError(
                "allowed_occurrence_ids must be a bounded set")
        for occurrence_id in allowed:
            R.identifier(occurrence_id, "allowed occurrence_id")
    state = store.materialize()
    snapshot_value = (state.cursor if snapshot_seq is None else
                      R.integer(snapshot_seq, "snapshot_seq", minimum=1))
    if snapshot_value > state.cursor:
        raise OutcomeValidationError("snapshot_seq is ahead of the journal")
    schedules = _project_occurrences(
        state, intent_value, through_seq=snapshot_value)
    reevaluations = _project_reevaluations(
        state, intent_value, through_seq=snapshot_value)
    due_items = [
        {**item, "reevaluation": reevaluations.get(
            (item["occurrence_id"], item["revision"]))}
        for item in schedules.values()
        if item["policy"] == "notify"
        and item["scheduled_at_ms"] <= now_value
        and not item.get("cancelled", False)
    ]
    excluded = [item for item in due_items
                if (item["occurrence_id"], item["revision"]) in handled]
    unmapped_count = sum(
        1 for item in due_items
        if allowed is not None and item["occurrence_id"] not in allowed)
    candidates = [item for item in due_items
                  if (item["occurrence_id"], item["revision"]) not in handled
                  and (allowed is None or item["occurrence_id"] in allowed)
                  and (after_value is None
                       or item["occurrence_id"] > after_value)]
    candidates.sort(key=lambda item: item["occurrence_id"])
    excluded.sort(key=lambda item: item["occurrence_id"])
    page = candidates[:limit_value]
    return {
        "items": page,
        "handled_items": excluded,
        "unmapped_count": unmapped_count,
        "next_after_occurrence_id": (
            page[-1]["occurrence_id"] if len(candidates) > limit_value else None),
        "has_more": len(candidates) > limit_value,
        "as_of_ms": now_value,
        "snapshot_seq": snapshot_value,
    }


def recover_one_due_occurrence(
    store: OutcomeStore,
    intent_id: str,
    *,
    work_by_occurrence: Mapping[str, str],
    worker_ref: str,
    executor: Callable[[dict[str, Any]], Any],
    now_ms: int,
    scan_limit: int = 1000,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    quota_reservation_by_occurrence: Mapping[str, str] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Reconcile bounded catch-up pages and run at most one eligible item.

    This is the restart entry point for a local supervisor. It takes a fresh
    canonical-journal snapshot, scans due pages in stable occurrence order,
    and delegates the first mapped ``proceed`` item to the normal fenced
    executor path. ``inspect`` and ``notify`` items are never promoted here;
    advisory timeout policy remains an explicit, separate hold operation.
    Repeating after restart is safe: journaled reevaluations disappear from
    the due projection and executor claims prevent duplicate entry.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    worker_value = R.identifier(worker_ref, "worker_ref")
    now_value = R.timestamp(now_ms, "now_ms")
    if not isinstance(work_by_occurrence, Mapping):
        raise OutcomeValidationError("work_by_occurrence must be a mapping")
    if (isinstance(scan_limit, bool) or not isinstance(scan_limit, int)
            or scan_limit < 1 or scan_limit > MAX_RECOVERY_SCAN):
        raise OutcomeValidationError(
            f"scan_limit must be between 1 and {MAX_RECOVERY_SCAN}")
    assignments = {
        R.identifier(occurrence, "occurrence_id"):
            R.identifier(work_id, "work_id")
        for occurrence, work_id in work_by_occurrence.items()
    }
    if (quota_reservation_by_occurrence is not None
            and not isinstance(quota_reservation_by_occurrence, Mapping)):
        raise OutcomeValidationError(
            "quota_reservation_by_occurrence must be a mapping")
    quota_assignments = {
        R.identifier(occurrence, "occurrence_id"):
            R.identifier(reservation, "quota_reservation_id")
        for occurrence, reservation in
        (quota_reservation_by_occurrence or {}).items()
    }
    state = store.materialize()
    snapshot = (state.cursor if snapshot_seq is None else
                R.integer(snapshot_seq, "snapshot_seq", minimum=1))
    if snapshot > state.cursor:
        raise OutcomeValidationError("snapshot_seq is ahead of the journal")
    after = (None if after_occurrence_id is None else
             R.identifier(after_occurrence_id, "after_occurrence_id"))
    page = due_occurrences(
        store, intent_value, now_ms=now_value,
        after_occurrence_id=after, snapshot_seq=snapshot,
        limit=min(MAX_CATCH_UP_PAGE, scan_limit),
    )
    schedules = _project_occurrences(
        state, intent_value, through_seq=snapshot)
    reevaluations = _project_reevaluations(
        state, intent_value, through_seq=snapshot)
    completed: set[tuple[str, int]] = set()
    for record in state.records:
        if record.seq > snapshot:
            break
        if record.intent_id != intent_value or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        data = payload.get("data")
        if (payload.get("kind") == EXECUTION_RESULT_KIND
                and isinstance(data, dict)
                and data.get("schema") == EXECUTION_RESULT_SCHEMA):
            completed.add((data.get("occurrence_id"),
                           data.get("schedule_revision")))

    # An admission is journaled before its attempt and executor-entry claim.
    # If the process stops in that gap, the ordinary due projection hides the
    # occurrence because it already has a reevaluation. Include current,
    # result-less admissions so restart can safely resume that gap. The
    # execution-start claim still prevents replay from entering a callback
    # twice after the claim has committed.
    admitted = []
    for (occurrence_id, revision), reevaluation in reevaluations.items():
        if (reevaluation["decision"] != "admit"
                or (occurrence_id, revision) in completed
                or (after is not None and occurrence_id <= after)):
            continue
        schedule = schedules.get(occurrence_id)
        if (schedule is None or schedule["revision"] != revision
                or schedule["policy"] != "proceed"
                or schedule.get("cancelled", False)):
            continue
        admitted.append(schedule)

    # Merge not-yet-reevaluated due schedules with interrupted admissions in
    # stable occurrence order, then enforce the caller's scan bound.
    candidates = sorted(
        [*page["items"], *admitted], key=lambda item: item["occurrence_id"])
    more = len(candidates) > scan_limit or page["has_more"]
    scanned_candidates = candidates[:scan_limit]
    for item_index, item in enumerate(scanned_candidates):
        occurrence_id = item["occurrence_id"]
        work_id = assignments.get(occurrence_id)
        if item["policy"] != "proceed" or work_id is None:
            continue
        execution = run_due_occurrence_once(
            store, intent_value, occurrence_id=occurrence_id,
            schedule_revision=item["revision"], work_id=work_id,
            worker_ref=worker_value, executor=executor,
            now_ms=now_value,
            quota_reservation_id=quota_assignments.get(occurrence_id),
            actor=actor,
        )
        more_after = item_index + 1 < len(scanned_candidates) or more
        return {
            "schema": "ozagia.outcomes.calendar_recovery.v1",
            "status": execution["status"],
            "scanned": item_index + 1,
            "snapshot_seq": snapshot,
            "has_more": more_after,
            "next_after_occurrence_id": occurrence_id if more_after else None,
            "execution": execution,
        }

    if more:
        cursor = (scanned_candidates[-1]["occurrence_id"]
                  if scanned_candidates else after)
        return {
            "schema": "ozagia.outcomes.calendar_recovery.v1",
            "status": "scan_limit",
            "scanned": len(scanned_candidates),
            "snapshot_seq": snapshot,
            "has_more": True,
            "next_after_occurrence_id": cursor,
            "execution": None,
        }
    return {
        "schema": "ozagia.outcomes.calendar_recovery.v1",
        "status": "idle",
        "scanned": len(scanned_candidates),
        "snapshot_seq": snapshot,
        "has_more": False,
        "next_after_occurrence_id": None,
        "execution": None,
    }


def run_local_recovery_cycle(
    store: OutcomeStore,
    intent_id: str,
    *,
    work_by_occurrence: Mapping[str, str],
    worker_ref: str,
    executor: Callable[[dict[str, Any]], Any],
    now_ms: int,
    max_items: int = 100,
    page_size: int = 100,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    quota_reservation_by_occurrence: Mapping[str, str] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Run one bounded local supervisor cycle over a stable journal snapshot.

    A caller can repeat a cycle with the returned ``next_after_occurrence_id``
    and ``snapshot_seq`` after interruption. The item budget counts schedule
    candidates scanned, including inspect/notify schedules and unmapped work;
    no single invocation can turn a large backlog into an unbounded run.
    Executor entry remains fenced by :func:`run_due_occurrence_once`.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    worker_value = R.identifier(worker_ref, "worker_ref")
    now_value = R.timestamp(now_ms, "now_ms")
    max_value = R.integer(max_items, "max_items", minimum=1)
    if max_value > MAX_CATCH_UP_PAGE:
        raise OutcomeValidationError(
            f"max_items exceeds {MAX_CATCH_UP_PAGE}")
    page_value = R.integer(page_size, "page_size", minimum=1)
    if page_value > MAX_CATCH_UP_PAGE:
        raise OutcomeValidationError(
            f"page_size exceeds {MAX_CATCH_UP_PAGE}")
    state = store.materialize()
    snapshot_value = (state.cursor if snapshot_seq is None else
                      R.integer(snapshot_seq, "snapshot_seq", minimum=1))
    if snapshot_value > state.cursor:
        raise OutcomeValidationError("snapshot_seq is ahead of the journal")
    cursor = (None if after_occurrence_id is None else
              R.identifier(after_occurrence_id, "after_occurrence_id"))

    scanned = 0
    executions: list[dict[str, Any]] = []
    has_more = False
    while scanned < max_value:
        step = recover_one_due_occurrence(
            store, intent_value,
            work_by_occurrence=work_by_occurrence,
            worker_ref=worker_value, executor=executor, now_ms=now_value,
            scan_limit=min(page_value, max_value - scanned),
            after_occurrence_id=cursor, snapshot_seq=snapshot_value,
            quota_reservation_by_occurrence=quota_reservation_by_occurrence,
            actor=actor,
        )
        scanned += step["scanned"]
        execution = step.get("execution")
        if execution is not None:
            executions.append(execution)
        has_more = step["has_more"]
        next_cursor = step["next_after_occurrence_id"]
        if not has_more:
            cursor = None
            break
        if next_cursor is None or next_cursor == cursor:
            raise OutcomeValidationError(
                "recovery continuation did not advance its cursor")
        cursor = next_cursor

    return {
        "schema": "ozagia.outcomes.calendar_recovery_cycle.v1",
        "snapshot_seq": snapshot_value,
        "scanned": scanned,
        "executions": executions,
        "has_more": has_more,
        "next_after_occurrence_id": cursor if has_more else None,
    }


def supervise_local_occurrences(
    store: OutcomeStore,
    intent_id: str,
    *,
    work_by_occurrence: Mapping[str, str],
    worker_ref: str,
    executor: Callable[[dict[str, Any]], Any],
    clock_ms: Callable[[], int],
    stop_requested: Callable[[], bool],
    wait: Callable[[int], bool],
    poll_interval_ms: int = 1_000,
    max_cycles: int = 100,
    max_items_per_cycle: int = 100,
    page_size: int = 100,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    quota_reservation_by_occurrence: Mapping[str, str] | None = None,
    before_cycle: Callable[[], Any] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Run a bounded local supervisor loop with injectable time and waiting.

    This is suitable for deterministic embedding or tests; it does not install
    an OS service, create a thread, or contact an event provider. The caller
    owns lifecycle and cancellation. ``wait(interval_ms)`` should return true
    when cancellation is requested. Backlog continuation pages keep one
    journal snapshot and run immediately; an idle poll waits before capturing
    a fresh snapshot. ``max_cycles`` bounds blocking even if cancellation never
    arrives.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    worker_value = R.identifier(worker_ref, "worker_ref")
    interval_value = R.integer(
        poll_interval_ms, "poll_interval_ms", minimum=1)
    cycle_limit = R.integer(max_cycles, "max_cycles", minimum=1)
    if cycle_limit > MAX_SUPERVISOR_CYCLES:
        raise OutcomeValidationError(
            f"max_cycles exceeds {MAX_SUPERVISOR_CYCLES}")
    if not callable(clock_ms):
        raise OutcomeValidationError("clock_ms must be callable")
    if not callable(stop_requested):
        raise OutcomeValidationError("stop_requested must be callable")
    if not callable(wait):
        raise OutcomeValidationError("wait must be callable")
    if before_cycle is not None and not callable(before_cycle):
        raise OutcomeValidationError("before_cycle must be callable")
    if (after_occurrence_id is None) != (snapshot_seq is None):
        raise OutcomeValidationError(
            "recovery cursor and snapshot_seq must be supplied together")
    cursor = (None if after_occurrence_id is None else
              R.identifier(after_occurrence_id, "after_occurrence_id"))
    snapshot = (None if snapshot_seq is None else
                R.integer(snapshot_seq, "snapshot_seq", minimum=1))

    cycles = 0
    executions: list[dict[str, Any]] = []
    stopped = False
    while cycles < cycle_limit:
        stop_value = stop_requested()
        if not isinstance(stop_value, bool):
            raise OutcomeValidationError(
                "stop_requested must return a boolean")
        if stop_value:
            stopped = True
            break
        if before_cycle is not None:
            before_cycle()
        now_value = R.timestamp(clock_ms(), "now_ms")
        cycle = run_local_recovery_cycle(
            store, intent_value,
            work_by_occurrence=work_by_occurrence,
            worker_ref=worker_value, executor=executor,
            now_ms=now_value, max_items=max_items_per_cycle,
            page_size=page_size, after_occurrence_id=cursor,
            snapshot_seq=snapshot,
            quota_reservation_by_occurrence=quota_reservation_by_occurrence,
            actor=actor,
        )
        cycles += 1
        executions.extend(cycle["executions"])
        if cycle["has_more"]:
            cursor = cycle["next_after_occurrence_id"]
            snapshot = cycle["snapshot_seq"]
            continue

        cursor = None
        snapshot = None
        if cycles >= cycle_limit:
            break
        wait_value = wait(interval_value)
        if not isinstance(wait_value, bool):
            raise OutcomeValidationError("wait must return a boolean")
        if wait_value:
            stopped = True
            break

    return {
        "schema": "ozagia.outcomes.calendar_supervisor.v1",
        "status": "stop_requested" if stopped else "cycle_limit",
        "cycles": cycles,
        "executions": executions,
        "snapshot_seq": snapshot,
        "next_after_occurrence_id": cursor if snapshot is not None else None,
    }


def record_occurrence_reevaluation(
    store: OutcomeStore,
    intent_id: str,
    *,
    occurrence_id: str,
    schedule_revision: int,
    policy_outcome: str,
    work_id: str,
    decision: str,
    evaluated_at_ms: int,
    trigger: str = "scheduled",
    timeout_ms: int | None = None,
    actor: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Journal a local data-only decision for an eligible scheduled occurrence.

    ``admit`` records a dispatch admission decision but does not queue or run
    work. Each occurrence schedule revision can have only one decision, and a
    work item can be admitted by at most one occurrence. Exact retries replay
    idempotently. The decision binds both the current intent revision hash and
    the occurrence schedule revision.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    occurrence_value = R.identifier(occurrence_id, "occurrence_id")
    schedule_value = R.integer(schedule_revision, "schedule_revision",
                               minimum=1)
    policy_value = policy_outcome
    if not isinstance(policy_value, str) or policy_value not in POLICIES:
        raise OutcomeValidationError(
            "policy_outcome must be one of inspect, notify or proceed")
    work_value = R.identifier(work_id, "work_id")
    decision_value = decision
    if not isinstance(decision_value, str) or decision_value not in REEVALUATION_DECISIONS:
        raise OutcomeValidationError("decision must be admit or hold")
    evaluated_value = R.timestamp(evaluated_at_ms, "evaluated_at_ms")
    trigger_value = trigger
    if not isinstance(trigger_value, str) or trigger_value not in REEVALUATION_TRIGGERS:
        raise OutcomeValidationError("trigger must be scheduled or advisory_timeout")
    timeout_value = (R.integer(timeout_ms, "timeout_ms", minimum=1)
                     if timeout_ms is not None else None)
    if ((trigger_value == "advisory_timeout") != (timeout_value is not None)):
        raise OutcomeValidationError(
            "advisory_timeout requires timeout_ms; scheduled reevaluation forbids it")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None

    current_state = store.materialize()
    pinned_revision = current_state.intent(intent_value).revision_hash
    data = {
        "schema": REEVALUATION_SCHEMA,
        "occurrence_id": occurrence_value,
        "schedule_revision": schedule_value,
        "intent_revision_hash": pinned_revision,
        "policy_outcome": policy_value,
        "work_id": work_value,
        "decision": decision_value,
        "evaluated_at_ms": evaluated_value,
    }
    # Keep the original v1 payload and idempotency contract for ordinary
    # reevaluations; only the new timeout event needs extra replay metadata.
    if trigger_value == "advisory_timeout":
        data["trigger"] = trigger_value
        data["timeout_ms"] = timeout_value
    request = {
        "intent_id": intent_value,
        "kind": REEVALUATION_KIND,
        "data": data,
        "correlation_id": None,
        "causation_id": None,
    }
    fingerprint = _request_key(R.EVENT_APPENDED, intent_value, request)
    key = (f"calendar-work-admit:{work_value}"
           if decision_value == "admit" else
           (f"calendar-reevaluation:{occurrence_value}:revision:{schedule_value}:advisory_timeout"
            if trigger_value == "advisory_timeout" else
            f"calendar-reevaluation:{occurrence_value}:revision:{schedule_value}"))

    def build(current: Any) -> _Pending:
        intent = current.intent(intent_value)
        if intent.revision_hash != pinned_revision:
            raise OutcomeStaleError(
                "intent revision changed during occurrence reevaluation")
        occurrence = _occurrence_revision(
            current, intent_value, occurrence_value, schedule_value)
        if occurrence is None:
            raise OutcomeStaleError("occurrence schedule revision does not exist")
        if policy_value != occurrence["policy"]:
            raise OutcomeConflictError(
                "explicit policy outcome does not match scheduled occurrence")
        if evaluated_value < occurrence["scheduled_at_ms"]:
            raise OutcomeValidationError("occurrence is not yet eligible")
        if trigger_value == "advisory_timeout":
            if policy_value != "notify" or decision_value != "hold":
                raise OutcomeConflictError("advisory timeout can only hold notify occurrences")
            assert timeout_value is not None
            if evaluated_value < occurrence["scheduled_at_ms"] + timeout_value:
                raise OutcomeValidationError("advisory timeout has not elapsed")
        latest = _project_occurrences(current, intent_value).get(occurrence_value)
        if latest is None or latest["revision"] != schedule_value:
            raise OutcomeStaleError(
                "occurrence schedule revision has been superseded")
        if latest.get("cancelled"):
            raise OutcomeStaleError("calendar occurrence was cancelled")
        prior_reevaluation = _project_reevaluations(current, intent_value).get(
            (occurrence_value, schedule_value))
        if prior_reevaluation is not None:
            raise OutcomeConflictError(
                "occurrence schedule revision already has a reevaluation")
        item = current.work.get(work_value)
        if (item is None or item.intent_id != intent_value
                or item.revision_hash != intent.revision_hash):
            raise OutcomeStaleError(
                "reevaluation work must belong to the current intent revision")
        if decision_value == "admit":
            if policy_value != "proceed":
                raise OutcomeConflictError(
                    "only a proceed policy outcome can admit work")
            claimed = {
                attempt.work_id for attempt in current.attempts.values()
                if attempt.intent_id == intent_value
                and attempt.state in {"queued", "running"}
            }
            eligible = (
                intent.state in {"accepted", "running"}
                and item.state == "queued"
                and item.work_id not in claimed
                and item.revision_hash == intent.revision_hash
                and (item.workflow_node is None
                     or item.workflow_node.get("node_type")
                     not in {"branch", "consultation"})
                and S._workflow_branch_prerequisites_satisfied(current, item)
                and not S._unresolved_work_prerequisites(current, item)
            )
            if not eligible:
                raise OutcomeConflictError("work item is not ready for admission")
            if any(record.intent_id == intent_value
                   and record.event == R.EVENT_APPENDED
                   and record.payload.get("kind") == REEVALUATION_KIND
                   and isinstance(record.payload.get("data"), dict)
                   and record.payload["data"].get("decision") == "admit"
                   and record.payload["data"].get("work_id") == work_value
                   for record in current.records):
                raise OutcomeConflictError(
                    "work item is already admitted by another occurrence")

        payload = {"schema": R.EVENT_SCHEMA, "kind": REEVALUATION_KIND,
                   "data": data, "request_hash": fingerprint}
        return _Pending(R.EVENT_APPENDED, intent_value, payload, actor_value,
                        None, None, None, fingerprint)

    # Schedule revision, current graph prerequisites, work uniqueness and the
    # admission append are serialized under the same journal lock.
    result = store._execute(build, idempotency_key=key,
                            request_hash=fingerprint, now_ms=now_ms)
    record = result.records[0]
    return {**record.payload["data"], "intent_id": intent_value,
            "event_ref": record.record_id, "duplicate": result.duplicate}


def apply_advisory_timeout_fallback(
    store: OutcomeStore,
    intent_id: str,
    *,
    occurrence_id: str,
    schedule_revision: int,
    work_id: str,
    now_ms: int,
    timeout_ms: int,
    actor: str | None = None,
) -> dict[str, Any]:
    """Resolve an overdue advisory occurrence to a durable hold.

    The default timeout behavior is deliberately conservative: it records a
    hold in the same reevaluation journal and never admits or executes work.
    Timeout duration is an operator supplied starting policy; replay and
    reschedule checks remain enforced by ``record_occurrence_reevaluation``.
    """
    occurrence_value = R.identifier(occurrence_id, "occurrence_id")
    revision_value = R.integer(schedule_revision, "schedule_revision", minimum=1)
    now_value = R.timestamp(now_ms, "now_ms")
    timeout_value = R.integer(timeout_ms, "timeout_ms", minimum=1)
    occurrence = project_occurrences(store, intent_id).get(occurrence_value)
    if occurrence is None or occurrence["revision"] != revision_value:
        raise OutcomeStaleError("occurrence schedule revision is missing or superseded")
    if occurrence["policy"] != "notify":
        raise OutcomeConflictError("timeout fallback applies only to advisory notify occurrences")
    deadline = occurrence["scheduled_at_ms"] + timeout_value
    prior = project_reevaluations(store, intent_id).get(
        (occurrence_value, revision_value))
    if prior is not None and prior.get("trigger") == "advisory_timeout":
        if prior.get("timeout_ms") != timeout_value:
            raise OutcomeConflictError(
                "advisory timeout fallback was already recorded with a different duration")
        return {**prior, "fallback": "hold",
                "timeout_deadline_ms": deadline, "duplicate": True}
    if prior is not None:
        raise OutcomeConflictError(
            "occurrence schedule revision already has a reevaluation")
    if now_value < deadline:
        raise OutcomeValidationError("advisory timeout has not elapsed")
    result = record_occurrence_reevaluation(
        store, intent_id, occurrence_id=occurrence_value,
        schedule_revision=revision_value, policy_outcome="notify",
        work_id=work_id, decision="hold", evaluated_at_ms=now_value,
        trigger="advisory_timeout", timeout_ms=timeout_value,
        actor=actor, now_ms=now_value,
    )
    return {**result, "fallback": "hold", "timeout_deadline_ms": deadline}


def apply_due_advisory_timeout_fallbacks(
    store: OutcomeStore,
    intent_id: str,
    *,
    work_by_occurrence: Mapping[str, str],
    now_ms: int,
    timeout_ms: int,
    limit: int = 100,
    actor: str | None = None,
) -> dict[str, Any]:
    """Catch up a bounded page of overdue notify occurrences as durable holds.

    This is the restart-safe primitive for a local periodic supervisor. It
    never promotes ``inspect`` or ``notify`` work to execution. Reevaluated,
    cancelled and rescheduled occurrences are excluded by the canonical
    journal projection; after each append, a restart can continue from the
    beginning without duplicating a hold.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    now_value = R.timestamp(now_ms, "now_ms")
    timeout_value = R.integer(timeout_ms, "timeout_ms", minimum=1)
    limit_value = R.integer(limit, "limit", minimum=1)
    if limit_value > MAX_CATCH_UP_PAGE:
        raise OutcomeValidationError(
            f"limit exceeds {MAX_CATCH_UP_PAGE}")
    if not isinstance(work_by_occurrence, Mapping):
        raise OutcomeValidationError("work_by_occurrence must be a mapping")
    assignments = {
        R.identifier(occurrence, "occurrence_id"):
            R.identifier(work_id, "work_id")
        for occurrence, work_id in work_by_occurrence.items()
    }
    state = store.materialize()
    schedules = _project_occurrences(state, intent_value)
    reevaluations = _project_reevaluations(state, intent_value)
    candidates = sorted(
        (item for item in schedules.values()
         if item["policy"] == "notify"
         and item["occurrence_id"] in assignments
         and not item.get("cancelled", False)
         and (item["occurrence_id"], item["revision"]) not in reevaluations
         and item["scheduled_at_ms"] + timeout_value <= now_value),
        key=lambda item: item["occurrence_id"])
    selected = candidates[:limit_value]
    holds = []
    for item in selected:
        occurrence_id = item["occurrence_id"]
        holds.append(apply_advisory_timeout_fallback(
            store, intent_value, occurrence_id=occurrence_id,
            schedule_revision=item["revision"],
            work_id=assignments[occurrence_id], now_ms=now_value,
            timeout_ms=timeout_value, actor=actor))
    return {
        "schema": "ozagia.outcomes.calendar_timeout_scan.v1",
        "intent_id": intent_value,
        "snapshot_seq": state.cursor,
        "scanned": len(selected),
        "has_more": len(candidates) > limit_value,
        "next_after_occurrence_id": (
            selected[-1]["occurrence_id"] if len(candidates) > limit_value
            and selected else None),
        "holds": holds,
    }


def project_reevaluations(
    store: OutcomeStore, intent_id: str,
) -> dict[tuple[str, int], dict[str, Any]]:
    """Replay reevaluation decisions and verify their revision bindings."""
    intent_value = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    return _project_reevaluations(state, intent_value)


def _claim_occurrence_executor(
    store: OutcomeStore,
    intent_id: str,
    *,
    occurrence_id: str,
    schedule_revision: int,
    intent_revision_hash: str,
    work_id: str,
    admission_ref: str,
    attempt_id: str,
    idempotency_key: str,
    actor: str | None,
) -> dict[str, Any]:
    """Serialize the final cancellation fence with the executor-entry claim."""
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    data = {
        "schema": EXECUTION_STARTED_SCHEMA,
        "occurrence_id": occurrence_id,
        "schedule_revision": schedule_revision,
        "intent_revision_hash": intent_revision_hash,
        "work_id": work_id,
        "attempt_id": attempt_id,
    }
    request = {
        "intent_id": intent_id,
        "kind": EXECUTION_STARTED_KIND,
        "data": data,
        "correlation_id": None,
        "causation_id": admission_ref,
        "expected_revision_hash": intent_revision_hash,
    }
    fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
    payload = {"schema": R.EVENT_SCHEMA, "kind": EXECUTION_STARTED_KIND,
               "data": data, "request_hash": fingerprint}

    def build(state: Any) -> _Pending:
        intent = state.intent(intent_id)
        if intent.revision_hash != intent_revision_hash:
            raise OutcomeStaleError(
                "intent revision changed before scheduled executor entry")
        schedule = _project_occurrences(state, intent_id).get(occurrence_id)
        if schedule is None or schedule["revision"] != schedule_revision:
            raise OutcomeStaleError(
                "calendar occurrence changed before scheduled executor entry")
        if schedule.get("cancelled"):
            raise OutcomeStaleError(
                "calendar occurrence was cancelled before executor entry")
        admission = _project_reevaluations(state, intent_id).get(
            (occurrence_id, schedule_revision))
        if (admission is None or admission["decision"] != "admit"
                or admission["work_id"] != work_id):
            raise OutcomeStaleError(
                "current occurrence admission is unavailable at executor entry")
        return _Pending(
            R.EVENT_APPENDED, intent_id, payload, actor_value, None,
            None, admission_ref, fingerprint)

    result = store._execute(build, idempotency_key=idempotency_key,
                            request_hash=fingerprint)
    record = result.records[0]
    return {"event_ref": record.record_id, "duplicate": result.duplicate,
            "record": record.to_dict()}


def run_due_occurrence_once(
    store: OutcomeStore,
    intent_id: str,
    *,
    occurrence_id: str,
    schedule_revision: int,
    work_id: str,
    worker_ref: str,
    executor: Callable[[dict[str, Any]], Any],
    now_ms: int,
    quota_reservation_id: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Admit and run one due ``proceed`` occurrence on a local executor.

    The occurrence admission, attempt lifecycle and executor-entry claim all
    use the canonical outcomes journal. Concurrent callers may observe the
    same attempt, but only the caller that appends the unique executor-entry
    claim may enter ``executor``. If a process disappears after that claim,
    this generation remains unresolved and a later call returns ``in_progress``
    rather than risking a duplicate run. This is local orchestration; the
    callback must be bounded and deterministic and no provider or messaging
    effects are performed here.
    """
    from .worker import WorkerResult

    intent_value = R.identifier(intent_id, "intent_id")
    occurrence_value = R.identifier(occurrence_id, "occurrence_id")
    revision_value = R.integer(schedule_revision, "schedule_revision", minimum=1)
    work_value = R.identifier(work_id, "work_id")
    worker_value = R.identifier(worker_ref, "worker_ref")
    evaluated_value = R.timestamp(now_ms, "now_ms")
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")

    schedule = project_occurrences(store, intent_value).get(occurrence_value)
    if schedule is None or schedule["revision"] != revision_value:
        raise OutcomeStaleError("occurrence schedule revision is missing or superseded")
    if schedule.get("cancelled"):
        raise OutcomeStaleError("calendar occurrence was cancelled")
    if schedule["scheduled_at_ms"] > evaluated_value:
        raise OutcomeValidationError("occurrence is not yet eligible")
    if schedule["policy"] != "proceed":
        raise OutcomeConflictError("only a proceed occurrence can run work")

    prior_admission = project_reevaluations(store, intent_value).get(
        (occurrence_value, revision_value))
    if prior_admission is None:
        admission = record_occurrence_reevaluation(
            store, intent_value, occurrence_id=occurrence_value,
            schedule_revision=revision_value, policy_outcome="proceed",
            work_id=work_value, decision="admit",
            evaluated_at_ms=evaluated_value, actor=actor,
        )
    else:
        if (prior_admission["decision"] != "admit"
                or prior_admission["policy_outcome"] != "proceed"
                or prior_admission["work_id"] != work_value):
            raise OutcomeConflictError(
                "existing occurrence reevaluation does not admit this work")
        admission = {
            "event_ref": prior_admission["event_ref"],
            "intent_revision_hash": prior_admission["intent_revision_hash"],
            "duplicate": True,
        }
    state = store.materialize()
    intent = state.intent(intent_value)
    if intent.revision_hash != admission["intent_revision_hash"]:
        raise OutcomeStaleError("intent revision changed after occurrence admission")

    key_digest = hashlib.sha256(
        f"{intent_value}\0{occurrence_value}\0{revision_value}\0{work_value}".encode()
    ).hexdigest()
    attempt = store.start_attempt(
        intent_value, work_value, worker_ref=worker_value,
        assignment_ref=f"calendar:{occurrence_value}:{revision_value}",
        quota_reservation_id=quota_reservation_id,
        idempotency_key=f"calendar-attempt:{key_digest}", actor=actor,
    )
    attempt_id = R.identifier(attempt["attempt_id"], "attempt_id")
    try:
        started = _claim_occurrence_executor(
            store, intent_value, occurrence_id=occurrence_value,
            schedule_revision=revision_value,
            intent_revision_hash=intent.revision_hash, work_id=work_value,
            admission_ref=admission["event_ref"], attempt_id=attempt_id,
            idempotency_key=f"calendar-executor-start:{key_digest}",
            actor=actor,
        )
    except OutcomeStaleError:
        # The attempt was claimed, but the current intent changed before the
        # executor-entry fence. Close that unused attempt without invoking it.
        store.finish_attempt(
            intent_value, attempt_id, "failed",
            detail="intent revision changed before scheduled executor entry",
            lease_generation=attempt["lease_generation"], actor=actor,
        )
        raise

    current = store.materialize().attempts.get(attempt_id)
    if current is None:
        raise OutcomeValidationError("calendar attempt disappeared from journal")
    if current.state == "terminal":
        finished_record = next(
            record for record in store.materialize().records
            if record.record_id == current.finish_record_id)
        outcome = current.outcome
        evidence_refs = list(finished_record.payload.get("evidence_refs", ()))
        detail = finished_record.payload.get("detail")
    elif started["duplicate"]:
        return {
            "status": "in_progress",
            "intent_id": intent_value,
            "occurrence_id": occurrence_value,
            "schedule_revision": revision_value,
            "work_id": work_value,
            "attempt_id": attempt_id,
            "executor_started_ref": started["event_ref"],
            "duplicate": True,
        }
    else:
        try:
            result = executor({
                "intent_id": intent_value,
                "intent_revision_hash": intent.revision_hash,
                "occurrence_id": occurrence_value,
                "schedule_revision": revision_value,
                "work_id": work_value,
                "attempt_id": attempt_id,
                "worker_ref": worker_value,
                "lease_generation": attempt["lease_generation"],
            })
        except Exception:
            result = WorkerResult("uncertain", detail="local executor outcome uncertain")
        if not isinstance(result, WorkerResult):
            result = WorkerResult("uncertain", detail="local executor returned invalid result")
        finished = store.finish_attempt(
            intent_value, attempt_id, result.outcome,
            evidence_refs=result.evidence_refs, detail=result.detail,
            lease_generation=attempt["lease_generation"], actor=actor,
        )
        outcome = finished["outcome"]
        evidence_refs = list(result.evidence_refs)
        detail = result.detail

    result_data = {
        "schema": EXECUTION_RESULT_SCHEMA,
        "occurrence_id": occurrence_value,
        "schedule_revision": revision_value,
        "intent_revision_hash": intent.revision_hash,
        "work_id": work_value,
        "attempt_id": attempt_id,
        "outcome": outcome,
        "evidence_refs": evidence_refs,
        "detail": detail,
        "executor_started_ref": started["event_ref"],
    }
    result_record = store.append_event(
        intent_value, EXECUTION_RESULT_KIND, result_data,
        actor=actor,
        causation_id=started["event_ref"],
        idempotency_key=f"calendar-executor-result:{key_digest}",
    )
    return {
        "status": "finished",
        "intent_id": intent_value,
        "occurrence_id": occurrence_value,
        "schedule_revision": revision_value,
        "work_id": work_value,
        "attempt_id": attempt_id,
        "outcome": outcome,
        "evidence_refs": evidence_refs,
        "detail": detail,
        "executor_started_ref": started["event_ref"],
        "result_ref": result_record["event_ref"],
        "duplicate": result_record["duplicate"],
    }


def _project_reevaluations(state: Any, intent_value: str, *,
                           through_seq: int | None = None
                           ) -> dict[tuple[str, int], dict[str, Any]]:
    state.intent(intent_value)
    occurrences: dict[tuple[str, int], dict[str, Any]] = {}
    for record in state.records:
        if through_seq is not None and record.seq > through_seq:
            break
        if record.intent_id != intent_value or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        if payload.get("kind") == EVENT_KIND and isinstance(payload.get("data"), dict):
            occurrence_data = payload["data"]
            if occurrence_data.get("schema") == SCHEMA:
                occurrences[(occurrence_data.get("occurrence_id"),
                             occurrence_data.get("revision"))] = occurrence_data
    result: dict[tuple[str, int], dict[str, Any]] = {}
    admitted_work: set[str] = set()
    for record in state.records:
        if through_seq is not None and record.seq > through_seq:
            break
        if record.intent_id != intent_value or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        if payload.get("kind") != REEVALUATION_KIND:
            continue
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("schema") != REEVALUATION_SCHEMA:
            raise OutcomeValidationError("journaled reevaluation schema is invalid")
        legacy_fields = {
            "schema", "occurrence_id", "schedule_revision",
            "intent_revision_hash", "policy_outcome", "work_id",
            "decision", "evaluated_at_ms",
        }
        fields = legacy_fields | {"trigger"}
        fields_with_timeout = fields | {"timeout_ms"}
        if set(data) not in {frozenset(legacy_fields), frozenset(fields),
                             frozenset(fields_with_timeout)}:
            raise OutcomeValidationError(
                "journaled reevaluation has unsupported or missing fields")
        occurrence_id = R.identifier(data["occurrence_id"], "occurrence_id")
        schedule_revision = R.integer(data["schedule_revision"],
                                       "schedule_revision", minimum=1)
        binding = occurrences.get((occurrence_id, schedule_revision))
        if binding is None:
            raise OutcomeValidationError(
                "journaled reevaluation schedule binding is inconsistent")
        revision_hash = data["intent_revision_hash"]
        if not isinstance(revision_hash, str):
            raise OutcomeValidationError(
                "journaled reevaluation intent revision is invalid")
        try:
            bound_revision = state.revision(intent_value, revision_hash)
        except Exception as exc:
            raise OutcomeValidationError(
                "journaled reevaluation intent revision is unknown") from exc
        policy = data["policy_outcome"]
        if policy not in POLICIES or policy != binding["policy"]:
            raise OutcomeValidationError(
                "journaled reevaluation policy outcome is inconsistent")
        work_id = R.identifier(data["work_id"], "work_id")
        decision = data["decision"]
        if decision not in REEVALUATION_DECISIONS:
            raise OutcomeValidationError("journaled reevaluation decision is invalid")
        evaluated = R.timestamp(data["evaluated_at_ms"], "evaluated_at_ms")
        trigger = data.get("trigger", "scheduled")
        if trigger not in REEVALUATION_TRIGGERS:
            raise OutcomeValidationError("journaled reevaluation trigger is invalid")
        timeout_value = data.get("timeout_ms")
        if "timeout_ms" in data:
            if trigger == "advisory_timeout":
                timeout_value = R.integer(timeout_value, "timeout_ms", minimum=1)
            elif timeout_value is not None:
                raise OutcomeValidationError(
                    "scheduled reevaluation cannot carry timeout_ms")
        elif trigger == "advisory_timeout":
            raise OutcomeValidationError(
                "journaled advisory timeout is missing timeout_ms")
        if trigger == "advisory_timeout":
            if policy != "notify" or decision != "hold":
                raise OutcomeValidationError(
                    "journaled advisory timeout must hold a notify occurrence")
            assert timeout_value is not None
            if evaluated < binding["scheduled_at_ms"] + timeout_value:
                raise OutcomeValidationError(
                    "journaled advisory timeout predates its timeout deadline")
        if evaluated < binding["scheduled_at_ms"]:
            raise OutcomeValidationError("journaled reevaluation predates schedule")
        item = state.work.get(work_id)
        if (item is None or item.intent_id != intent_value
                or item.revision_hash != bound_revision.revision_hash):
            raise OutcomeValidationError("journaled reevaluation work is missing")
        if decision == "admit":
            if policy != "proceed" or work_id in admitted_work:
                raise OutcomeValidationError(
                    "journaled work admission is duplicate or policy-ineligible")
            admitted_work.add(work_id)
        key = (occurrence_id, schedule_revision)
        if key in result:
            raise OutcomeValidationError("duplicate occurrence reevaluation")
        expected_key = (f"calendar-work-admit:{work_id}" if decision == "admit" else
                        f"calendar-reevaluation:{occurrence_id}:revision:{schedule_revision}:{trigger}")
        if "trigger" not in data and decision != "admit":
            expected_key = f"calendar-reevaluation:{occurrence_id}:revision:{schedule_revision}"
        if record.idempotency_key != expected_key:
            raise OutcomeValidationError(
                "journaled reevaluation idempotency key is inconsistent")
        result[key] = {**data, "trigger": trigger,
                       "event_ref": record.record_id, "seq": record.seq}
    return result


def _occurrence_revision(state: Any, intent_id: str, occurrence_id: str,
                         revision: int) -> dict[str, Any] | None:
    for record in state.records:
        if record.intent_id != intent_id or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        data = payload.get("data")
        if (payload.get("kind") == EVENT_KIND and isinstance(data, dict)
                and data.get("schema") == SCHEMA
                and data.get("occurrence_id") == occurrence_id
                and data.get("revision") == revision):
            return data
    return None


__all__ = ["EVENT_KIND", "POLICIES", "REEVALUATION_KIND",
           "REEVALUATION_SCHEMA", "SCHEMA", "admit_occurrence",
           "due_occurrences", "due_notify_occurrences",
           "project_occurrences", "project_reevaluations",
           "record_occurrence_reevaluation", "recover_one_due_occurrence",
           "apply_due_advisory_timeout_fallbacks", "run_due_occurrence_once", "run_local_recovery_cycle",
           "supervise_local_occurrences"]
