"""Journaled assignment checkpoints, remote fences and worker replacement.

The outcomes journal persists the canonical transfer request, remote fence
receipt and replacement. Remote worker state remains limited to per-attempt
generation fencing and idempotency receipts; the journal remains authoritative
for assignment and workflow state.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, Callable, Mapping, Sequence

from ozagia.core import contracts as C

from . import records as R
from .errors import (OutcomeConflictError, OutcomeStaleError, OutcomeTransitionError,
                     OutcomeValidationError)

if TYPE_CHECKING:
    from .store import OutcomeStore

SCHEMA = "ozagia.outcomes.portable_checkpoint.v1"
MAX_COMPLETED_NODES = 256
MAX_UNRESOLVED_EFFECTS = 128
CHECKPOINT_EVENT = "assignment.checkpoint"
FENCE_REQUEST_EVENT = "assignment.remote_fence_requested"
FENCE_RECEIPT_EVENT = "assignment.remote_fence_recorded"
REPLACEMENT_EVENT = "assignment.worker_replaced"
REPLACEMENT_SCHEMA = "ozagia.outcomes.assignment_replacement.v1"
RESUME_EVENT = "assignment.resume_started"
RESUME_SCHEMA = "ozagia.outcomes.assignment_resume.v1"


def create_checkpoint(
    *,
    assignment_id: str,
    intent_id: str,
    revision_hash: str,
    worker_id: str,
    lease_generation: int,
    checkpoint_seq: int,
    next_node_id: str,
    completed_node_ids: Sequence[str],
    safe_point: bool,
    created_at_ms: int,
) -> dict[str, Any]:
    """Build a bounded, content-addressed transfer checkpoint."""
    if not isinstance(safe_point, bool):
        raise OutcomeValidationError("safe_point must be a boolean")
    nodes = R.ref_list(completed_node_ids, "completed_node_ids",
                       limit=MAX_COMPLETED_NODES)
    if len(nodes) != len(completed_node_ids):
        raise OutcomeValidationError("completed_node_ids must be unique")
    body = {
        "schema": SCHEMA,
        "assignment_id": R.identifier(assignment_id, "assignment_id"),
        "intent_id": R.identifier(intent_id, "intent_id"),
        "revision_hash": R._hash(revision_hash, "revision_hash"),
        "worker_id": R.identifier(worker_id, "worker_id"),
        "lease_generation": R.integer(lease_generation,
                                       "lease_generation", minimum=1),
        "checkpoint_seq": R.integer(checkpoint_seq, "checkpoint_seq",
                                     minimum=1),
        "next_node_id": R.identifier(next_node_id, "next_node_id"),
        "completed_node_ids": nodes,
        "safe_point": safe_point,
        "created_at_ms": R.timestamp(created_at_ms, "created_at_ms"),
    }
    if not safe_point:
        raise OutcomeValidationError(
            "portable checkpoint must be captured at a declared safe point")
    body["checkpoint_hash"] = C.content_hash(body)
    return body


def validate_checkpoint(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate shape, bounds and content hash, returning a detached copy."""
    if not isinstance(raw, Mapping):
        raise OutcomeValidationError("checkpoint must be an object")
    allowed = {
        "schema", "assignment_id", "intent_id", "revision_hash",
        "worker_id", "lease_generation", "checkpoint_seq", "next_node_id",
        "completed_node_ids", "safe_point", "created_at_ms",
        "checkpoint_hash",
    }
    if set(raw) != allowed:
        raise OutcomeValidationError("checkpoint has unknown or missing fields")
    if raw.get("schema") != SCHEMA:
        raise OutcomeValidationError("checkpoint schema is unsupported")
    body = {key: value for key, value in raw.items()
            if key != "checkpoint_hash"}
    # Reuse the constructor's semantic validation, then compare the digest.
    normalized = create_checkpoint(
        assignment_id=body["assignment_id"], intent_id=body["intent_id"],
        revision_hash=body["revision_hash"], worker_id=body["worker_id"],
        lease_generation=body["lease_generation"],
        checkpoint_seq=body["checkpoint_seq"],
        next_node_id=body["next_node_id"],
        completed_node_ids=body["completed_node_ids"],
        safe_point=body["safe_point"], created_at_ms=body["created_at_ms"],
    )
    if raw.get("checkpoint_hash") != normalized["checkpoint_hash"]:
        raise OutcomeValidationError("checkpoint hash does not match content")
    return normalized


def replacement_recovery_decision(
    checkpoint: Mapping[str, Any],
    *,
    replacement_worker_id: str,
    current_revision_hash: str,
    current_lease_generation: int,
    project_access_active: bool,
    unresolved_effects: Sequence[str] = (),
) -> dict[str, Any]:
    """Decide whether caller-observed canonical state permits safe resume.

    The decision is advisory and fixture-only. It requires a strictly newer
    lease, the same intent revision, active access, and no unresolved effects.
    """
    checked = validate_checkpoint(checkpoint)
    replacement = R.identifier(replacement_worker_id,
                                "replacement_worker_id")
    revision = R._hash(current_revision_hash, "current_revision_hash")
    lease = R.integer(current_lease_generation,
                      "current_lease_generation", minimum=1)
    if not isinstance(project_access_active, bool):
        raise OutcomeValidationError("project_access_active must be a boolean")
    effects = R.ref_list(unresolved_effects, "unresolved_effects",
                         limit=MAX_UNRESOLVED_EFFECTS)

    reason: str | None = None
    if replacement == checked["worker_id"]:
        reason = "replacement_worker_must_differ"
    elif not project_access_active:
        reason = "project_access_revoked"
    elif revision != checked["revision_hash"]:
        reason = "intent_revision_changed"
    elif lease <= checked["lease_generation"]:
        reason = "replacement_lease_not_newer"
    elif effects:
        reason = "unresolved_effects_require_reconciliation"

    if reason is not None:
        return {
            "decision": "refuse",
            "reason": reason,
            "assignment_id": checked["assignment_id"],
            "intent_id": checked["intent_id"],
            "replacement_worker_id": replacement,
        }
    return {
        "decision": "resume",
        "assignment_id": checked["assignment_id"],
        "intent_id": checked["intent_id"],
        "replacement_worker_id": replacement,
        "revision_hash": checked["revision_hash"],
        "lease_generation": lease,
        "resume_node_id": checked["next_node_id"],
        "completed_node_ids": list(checked["completed_node_ids"]),
        "checkpoint_hash": checked["checkpoint_hash"],
    }


def record_checkpoint(store: OutcomeStore,
                      checkpoint: Mapping[str, Any], *,
                      now_ms: int | None = None) -> dict[str, Any]:
    """Append a verified checkpoint to the canonical outcomes journal."""
    checked = validate_checkpoint(checkpoint)
    intent_id = checked["intent_id"]
    payload = {"schema": SCHEMA, "checkpoint": checked}
    result = store.append_event(
        intent_id, CHECKPOINT_EVENT, payload,
        expected_revision_hash=checked["revision_hash"],
        idempotency_key=(f"assignment-checkpoint:{checked['assignment_id']}:"
                         f"{checked['checkpoint_seq']}"),
        now_ms=now_ms,
    )
    return {
        "intent_id": intent_id,
        "assignment_id": checked["assignment_id"],
        "checkpoint_seq": checked["checkpoint_seq"],
        "checkpoint_hash": checked["checkpoint_hash"],
        "event_ref": result["event_ref"],
        "duplicate": result["duplicate"],
    }


def _fence_request_payload(
        *, intent_id: str, attempt_id: str, checkpoint_ref: str, checkpoint_hash: str,
        previous_worker_ref: str, previous_generation: int,
        worker_ref: str, lease_generation: int, mapping_id: str,
        mapping_revision: int, scope_link_id: str | None) -> dict[str, Any]:
    body = {
        "schema": "ozagia.outcomes.remote_fence_request.v1",
        "kind": FENCE_REQUEST_EVENT,
        "attempt_id": attempt_id,
        "checkpoint_ref": checkpoint_ref,
        "checkpoint_hash": checkpoint_hash,
        "previous_worker_ref": previous_worker_ref,
        "previous_generation": previous_generation,
        "worker_ref": worker_ref,
        "lease_generation": lease_generation,
        "mapping_id": mapping_id,
        "mapping_revision": mapping_revision,
        "scope_link_id": scope_link_id,
    }
    body["request_hash"] = R.request_hash(
        FENCE_REQUEST_EVENT, intent_id, {
            key: value for key, value in body.items()
            if key not in {"schema", "kind"}})
    return body


def record_remote_fence_request(
        store: OutcomeStore, intent_id: str, *, attempt_id: str,
        checkpoint_ref: str, previous_worker_ref: str,
        previous_generation: int, worker_ref: str, lease_generation: int,
        mapping_id: str, mapping_revision: int,
        scope_link_id: str | None, now_ms: int | None = None) -> dict[str, Any]:
    """Journal the exact idempotent remote fence request before network I/O."""
    state = store.materialize()
    attempt = state.attempts.get(attempt_id)
    checkpoint_record = next((record for record in state.records
                              if record.record_id == checkpoint_ref), None)
    if (attempt is None or attempt.intent_id != intent_id
            or attempt.state != "running" or checkpoint_record is None):
        raise OutcomeStaleError("remote fence request has no active checkpointed attempt")
    checkpoint = validate_checkpoint(
        checkpoint_record.payload.get("data", {}).get("checkpoint"))
    request = _fence_request_payload(
        intent_id=intent_id, attempt_id=attempt_id, checkpoint_ref=checkpoint_ref,
        checkpoint_hash=checkpoint["checkpoint_hash"],
        previous_worker_ref=previous_worker_ref,
        previous_generation=previous_generation, worker_ref=worker_ref,
        lease_generation=lease_generation, mapping_id=mapping_id,
        mapping_revision=mapping_revision, scope_link_id=scope_link_id)
    result = store.append_event(
        intent_id, FENCE_REQUEST_EVENT, request,
        expected_revision_hash=checkpoint["revision_hash"],
        idempotency_key=f"assignment-fence:{attempt_id}:{lease_generation}",
        now_ms=now_ms)
    return {"intent_id": intent_id, "attempt_id": attempt_id,
            "event_ref": result["event_ref"],
            "request_hash": request["request_hash"],
            "duplicate": result["duplicate"]}


def validate_remote_fence_request(
        state: Any, intent_id: str, data: Mapping[str, Any], *,
        idempotency_key: str) -> dict[str, Any]:
    allowed = {
        "schema", "kind", "attempt_id", "checkpoint_ref", "checkpoint_hash",
        "previous_worker_ref", "previous_generation", "worker_ref",
        "lease_generation", "mapping_id", "mapping_revision",
        "scope_link_id", "request_hash",
    }
    if (set(data) != allowed
            or data.get("schema") != "ozagia.outcomes.remote_fence_request.v1"
            or data.get("kind") != FENCE_REQUEST_EVENT):
        raise OutcomeValidationError("remote fence request fields are invalid")
    attempt_id = R.identifier(data.get("attempt_id"), "attempt_id")
    generation = R.integer(data.get("lease_generation"), "lease_generation", minimum=2)
    if idempotency_key != f"assignment-fence:{attempt_id}:{generation}":
        raise OutcomeValidationError("remote fence request idempotency key is invalid")
    request = {key: value for key, value in data.items()
               if key not in {"schema", "kind", "request_hash"}}
    if R.require_request_hash(data) != R.request_hash(
            FENCE_REQUEST_EVENT, intent_id, request):
        raise OutcomeValidationError("remote fence request hash is invalid")
    attempt = state.attempts.get(attempt_id)
    checkpoint_ref = R.ref(data.get("checkpoint_ref"), "checkpoint_ref")
    checkpoint_hash = R._hash(data.get("checkpoint_hash"), "checkpoint_hash")
    checkpoint_record = next((record for record in state.records
                              if record.record_id == checkpoint_ref
                              and record.intent_id == intent_id
                              and record.event == R.EVENT_APPENDED
                              and record.payload.get("kind") == CHECKPOINT_EVENT), None)
    if checkpoint_record is None or attempt is None or attempt.intent_id != intent_id:
        raise OutcomeStaleError("remote fence request checkpoint is unavailable")
    checkpoint = validate_checkpoint(
        checkpoint_record.payload.get("data", {}).get("checkpoint"))
    if (checkpoint["checkpoint_hash"] != checkpoint_hash
            or checkpoint["revision_hash"] != attempt.revision_hash
            or checkpoint["assignment_id"] != attempt.assignment_ref
            or checkpoint["worker_id"] != attempt.worker_ref
            or checkpoint["lease_generation"] != attempt.lease_generation
            or data.get("previous_worker_ref") != attempt.worker_ref
            or data.get("previous_generation") != attempt.lease_generation
            or generation != attempt.lease_generation + 1
            or attempt.state != "running"):
        raise OutcomeStaleError("remote fence request does not match current lease")
    latest_checkpoint = max((record.seq for record in state.records
                             if record.intent_id == intent_id
                             and record.event == R.EVENT_APPENDED
                             and record.payload.get("kind") == CHECKPOINT_EVENT
                             and record.payload.get("data", {}).get("checkpoint", {}).get(
                                 "assignment_id") == checkpoint["assignment_id"]),
                            default=0)
    if checkpoint_record.seq != latest_checkpoint:
        raise OutcomeStaleError("remote fence checkpoint is no longer latest")
    mapping_id = R.identifier(data.get("mapping_id"), "mapping_id")
    mapping = state.backend_mappings.get(mapping_id)
    if (mapping is None or mapping.intent_id != intent_id
            or not str(mapping.payload.get("backend_id", "")).startswith(
                "ssh-json-192.168.40.19-")
            or mapping.payload.get("mapping_revision")
            != R.integer(data.get("mapping_revision"), "mapping_revision", minimum=1)):
        raise OutcomeStaleError("remote fence mapping is stale")
    if (work := state.work.get(attempt.work_id)) is None:
        raise OutcomeStaleError("remote fence work is unavailable")
    if mapping.payload.get("project_id") != work.project_ref:
        raise OutcomeStaleError(
            "remote fence mapping does not match the work project")
    link_id = data.get("scope_link_id")
    if work.project_ref is None or work.project_link_id != link_id:
        raise OutcomeStaleError("remote fence scope does not match project work")
    link = state.project_links.get(link_id)
    scope = state.project_scopes.get(link_id)
    getuid = getattr(os, "getuid", None)
    principal = f"local-user:{getuid()}" if callable(getuid) else None
    if (link is None or link.intent_id != intent_id
            or link.payload.get("project_id") != work.project_ref
            or scope is None or scope.intent_id != intent_id
            or scope.payload.get("project_id") != work.project_ref
            or scope.payload.get("principal") != principal
            or "write" not in scope.payload.get("capabilities", ())):
        raise OutcomeStaleError("remote fence write scope is unavailable")
    # No unresolved effect can straddle the fence linearization point.
    from .store import _unresolved_effects
    if _unresolved_effects(state, intent_id, attempt_id=attempt_id):
        raise OutcomeTransitionError("remote fence request has unresolved effects")
    for record in state.records:
        if (record.intent_id == intent_id and record.event == R.EVENT_APPENDED
                and record.payload.get("kind") == FENCE_REQUEST_EVENT
                and record.payload.get("data", {}).get("attempt_id") == attempt_id
                and record.payload.get("data", {}).get("lease_generation") == generation
                and record.payload.get("data", {}).get("request_hash")
                != data.get("request_hash")):
            raise OutcomeConflictError("another remote fence request is pending")
    return dict(data)


def record_remote_fence_receipt(
        store: OutcomeStore, intent_id: str, *, request_ref: str,
        request_hash: str, attempt_id: str, worker_ref: str,
        lease_generation: int, now_ms: int | None = None) -> dict[str, Any]:
    data = {"schema": "ozagia.outcomes.remote_fence_receipt.v1",
            "kind": FENCE_RECEIPT_EVENT, "request_ref": request_ref,
            "request_hash": request_hash, "attempt_id": attempt_id,
            "worker_ref": worker_ref, "lease_generation": lease_generation}
    data["receipt_hash"] = R.request_hash(
        FENCE_RECEIPT_EVENT, intent_id,
        {key: value for key, value in data.items()
         if key not in {"schema", "kind"}})
    result = store.append_event(
        intent_id, FENCE_RECEIPT_EVENT, data,
        idempotency_key=f"assignment-fence-receipt:{attempt_id}:{lease_generation}",
        now_ms=now_ms)
    return {"intent_id": intent_id, "attempt_id": attempt_id,
            "event_ref": result["event_ref"],
            "receipt_hash": data["receipt_hash"],
            "duplicate": result["duplicate"]}


def validate_remote_fence_receipt(
        state: Any, intent_id: str, data: Mapping[str, Any], *,
        idempotency_key: str) -> dict[str, Any]:
    allowed = {"schema", "kind", "request_ref", "request_hash",
               "attempt_id", "worker_ref", "lease_generation", "receipt_hash"}
    if (set(data) != allowed
            or data.get("schema") != "ozagia.outcomes.remote_fence_receipt.v1"
            or data.get("kind") != FENCE_RECEIPT_EVENT):
        raise OutcomeValidationError("remote fence receipt fields are invalid")
    attempt_id = R.identifier(data.get("attempt_id"), "attempt_id")
    generation = R.integer(data.get("lease_generation"), "lease_generation", minimum=2)
    if idempotency_key != f"assignment-fence-receipt:{attempt_id}:{generation}":
        raise OutcomeValidationError("remote fence receipt idempotency key is invalid")
    request_ref = R.ref(data.get("request_ref"), "request_ref")
    request_record = next((record for record in state.records
                           if record.record_id == request_ref
                           and record.intent_id == intent_id
                           and record.event == R.EVENT_APPENDED
                           and record.payload.get("kind") == FENCE_REQUEST_EVENT), None)
    if request_record is None:
        raise OutcomeStaleError("remote fence receipt has no journaled request")
    request = request_record.payload.get("data", {})
    if (request.get("request_hash") != data.get("request_hash")
            or request.get("attempt_id") != attempt_id
            or request.get("worker_ref") != data.get("worker_ref")
            or request.get("lease_generation") != generation):
        raise OutcomeConflictError("remote fence receipt does not match request")
    body = {key: value for key, value in data.items()
            if key not in {"schema", "kind", "receipt_hash"}}
    if R.require_request_hash({"request_hash": data.get("receipt_hash")}) != R.request_hash(
            FENCE_RECEIPT_EVENT, intent_id, body):
        raise OutcomeValidationError("remote fence receipt hash is invalid")
    return dict(data)


def remote_fence_pending(state: Any, intent_id: str,
                         attempt_id: str | None = None) -> bool:
    """Whether a journaled SSH fence still needs its canonical handoff."""
    for request_record in state.records:
        if (request_record.intent_id != intent_id
                or request_record.event != R.EVENT_APPENDED
                or request_record.payload.get("kind") != FENCE_REQUEST_EVENT):
            continue
        request = request_record.payload.get("data", {})
        target_attempt = request.get("attempt_id")
        if attempt_id is not None and target_attempt != attempt_id:
            continue
        generation = request.get("lease_generation")
        if any(record.intent_id == intent_id
               and record.event == R.EVENT_APPENDED
               and record.payload.get("kind") == REPLACEMENT_EVENT
               and record.payload.get("data", {}).get("attempt_id") == target_attempt
               and record.payload.get("data", {}).get("lease_generation") == generation
               and record.payload.get("data", {}).get("worker_ref") == request.get("worker_ref")
               for record in state.records):
            continue
        return True
    return False


def validate_checkpoint_event(state: Any, intent_id: str,
                              data: Mapping[str, Any], *,
                              idempotency_key: str) -> dict[str, Any]:
    """Validate a checkpoint event before append and during replay."""
    if (not isinstance(data, Mapping) or set(data) != {"schema", "checkpoint"}
            or data.get("schema") != SCHEMA):
        raise OutcomeValidationError("checkpoint event has invalid fields")
    checkpoint = validate_checkpoint(data.get("checkpoint"))
    intent = state.intent(intent_id)
    if (checkpoint["intent_id"] != intent_id
            or intent.revision_for(checkpoint["revision_hash"]) is None):
        raise OutcomeValidationError("checkpoint revision is invalid")
    expected_key = (f"assignment-checkpoint:{checkpoint['assignment_id']}:"
                    f"{checkpoint['checkpoint_seq']}")
    if idempotency_key != expected_key:
        raise OutcomeValidationError("checkpoint idempotency key is invalid")
    previous: list[dict[str, Any]] = []
    for record in state.records:
        if (record.intent_id != intent_id
                or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != CHECKPOINT_EVENT):
            continue
        row = record.payload.get("data", {}).get("checkpoint")
        if isinstance(row, Mapping) and row.get("assignment_id") == checkpoint[
                "assignment_id"]:
            previous.append(validate_checkpoint(row))
    expected_seq = previous[-1]["checkpoint_seq"] + 1 if previous else 1
    if checkpoint["checkpoint_seq"] != expected_seq:
        raise OutcomeValidationError("checkpoint sequence is not consecutive")
    active = [attempt for attempt in state.attempts.values()
              if attempt.intent_id == intent_id
              and attempt.assignment_ref == checkpoint["assignment_id"]
              and attempt.state == "running"]
    if len(active) > 1:
        raise OutcomeValidationError("checkpoint assignment has multiple running attempts")
    if active and (
            active[0].worker_ref != checkpoint["worker_id"]
            or active[0].lease_generation != checkpoint["lease_generation"]
            or active[0].revision_hash != checkpoint["revision_hash"]):
        raise OutcomeValidationError("checkpoint does not match the active assignment lease")
    return checkpoint


def replace_attempt_worker(
        store: OutcomeStore, intent_id: str, attempt_id: str, *,
        checkpoint_ref: str, replacement_worker_ref: str,
        lease_generation: int, scope_link_id: str | None = None,
        remote_fence: Callable[[Any, Any, str, int, str | None], Any] | None = None,
        actor: str | None = None, idempotency_key: str | None = None,
        now_ms: int | None = None) -> dict[str, Any]:
    """Atomically hand a running attempt to a newer local worker lease.

    The caller must name the latest checkpoint. Project-scoped work requires
    the exact current local write scope. The canonical journal serializes this
    with effect starts and other replacements; unresolved effects refuse the
    handoff. A replacement does not run work by itself.
    """
    import os

    from .store import _Pending, _request_key

    intent_value = R.identifier(intent_id, "intent_id")
    attempt_value = R.identifier(attempt_id, "attempt_id")
    checkpoint_value = R.ref(checkpoint_ref, "checkpoint_ref")
    worker_value = R.identifier(replacement_worker_ref,
                                "replacement_worker_ref")
    generation = R.integer(lease_generation, "lease_generation", minimum=1)
    link_value = (None if scope_link_id is None
                  else R.identifier(scope_link_id, "scope_link_id"))
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    request = {
        "intent_id": intent_value,
        "attempt_id": attempt_value,
        "checkpoint_ref": checkpoint_value,
        "replacement_worker_ref": worker_value,
        "lease_generation": generation,
        "scope_link_id": link_value,
    }
    key = (R.idempotency_key(idempotency_key)
           if idempotency_key is not None else
           f"assignment-replace:{C.content_hash(request)}")
    fingerprint = _request_key(R.EVENT_APPENDED, intent_value, {
        "kind": REPLACEMENT_EVENT,
        "data": request,
        "correlation_id": None,
        "causation_id": None,
    })

    pre_state = store.materialize()
    ssh_mappings = [mapping for mapping in pre_state.backend_mappings.values()
                    if mapping.intent_id == intent_value
                    and str(mapping.payload.get("backend_id", "")).startswith(
                        "ssh-json-192.168.40.19-")]
    already_replaced = any(
        record.intent_id == intent_value
        and record.event == R.EVENT_APPENDED
        and record.payload.get("kind") == REPLACEMENT_EVENT
        and record.idempotency_key == key
        and record.payload.get("request_hash") == fingerprint
        for record in pre_state.records)
    if ssh_mappings and not already_replaced:
        if len(ssh_mappings) != 1 or not callable(remote_fence):
            raise OutcomeValidationError(
                "SSH worker replacement requires a remote generation fence")
        old_attempt = pre_state.attempts.get(attempt_value)
        if old_attempt is None:
            raise OutcomeValidationError("replacement attempt does not exist")
        backend_mapping = ssh_mappings[0]
        mapping_id_value = R.identifier(
            backend_mapping.payload.get("mapping_id"), "mapping_id")
        checkpoint_record = next((record for record in pre_state.records
                                  if record.record_id == checkpoint_value), None)
        if checkpoint_record is None:
            raise OutcomeValidationError("replacement checkpoint is not journaled")
        validate_checkpoint(
            checkpoint_record.payload.get("data", {}).get("checkpoint"))
        fence_request = record_remote_fence_request(
            store, intent_value, attempt_id=attempt_value,
            checkpoint_ref=checkpoint_value,
            previous_worker_ref=old_attempt.worker_ref,
            previous_generation=old_attempt.lease_generation,
            worker_ref=worker_value, lease_generation=generation,
            mapping_id=mapping_id_value,
            mapping_revision=backend_mapping.payload["mapping_revision"],
            scope_link_id=link_value, now_ms=now_ms)
        # Pending intent is now durable. The network call is bounded by the
        # adapter timeout; failure leaves N active and blocks a changed retry.
        fence_ack = remote_fence(old_attempt, backend_mapping, worker_value,
                                 generation, link_value)
        if (not isinstance(fence_ack, Mapping)
                or fence_ack.get("state") != "fenced"
                or fence_ack.get("lease_generation") != generation
                or fence_ack.get("worker_ref") != worker_value):
            raise OutcomeTransitionError(
                "remote fence did not return a matching terminal receipt")
        record_remote_fence_receipt(
            store, intent_value, request_ref=fence_request["event_ref"],
            request_hash=fence_request["request_hash"],
            attempt_id=attempt_value, worker_ref=worker_value,
            lease_generation=generation, now_ms=now_ms)

    def build(state: Any) -> Any:
        intent = state.intent(intent_value)
        attempt = state.attempts.get(attempt_value)
        if attempt is None or attempt.intent_id != intent_value:
            raise OutcomeValidationError("replacement attempt does not exist")
        work = state.work.get(attempt.work_id)
        if work is None or work.intent_id != intent_value:
            raise OutcomeValidationError("replacement work does not exist")
        principal = None
        scope_ref = None
        scope_epoch = None
        if work.project_ref is not None:
            getuid = getattr(os, "getuid", None)
            if not callable(getuid) or link_value is None:
                raise OutcomeValidationError(
                    "project replacement requires a local exact write scope")
            if work.project_link_id is None or attempt.project_link_id != work.project_link_id or link_value != work.project_link_id:
                raise OutcomeValidationError(
                    "replacement scope must match the work's pinned project link")
            principal = f"local-user:{getuid()}"
            link = state.project_links.get(link_value)
            scope = state.project_scopes.get(link_value)
            if (link is None or link.intent_id != intent_value
                    or link.payload.get("project_id") != work.project_ref
                    or scope is None or scope.intent_id != intent_value
                    or scope.payload.get("project_id") != work.project_ref
                    or scope.payload.get("principal") != principal
                    or "write" not in scope.payload.get("capabilities", ())):
                raise OutcomeValidationError(
                    "replacement project write scope is unavailable")
            scope_ref = scope.payload.get("scope_ref")
            scope_epoch = scope.payload.get("epoch")
        elif link_value is not None:
            raise OutcomeValidationError(
                "unscoped work cannot claim project scope")

        checkpoint_record = next(
            (record for record in state.records
             if record.record_id == checkpoint_value), None)
        if checkpoint_record is None:
            raise OutcomeValidationError("replacement checkpoint is not journaled")
        checkpoint_data = checkpoint_record.payload.get("data", {})
        checkpoint = validate_checkpoint(checkpoint_data.get("checkpoint"))
        data = {
            "schema": REPLACEMENT_SCHEMA,
            "kind": REPLACEMENT_EVENT,
            "attempt_id": attempt_value,
            "checkpoint_ref": checkpoint_value,
            "checkpoint_hash": checkpoint["checkpoint_hash"],
            "previous_worker_ref": attempt.worker_ref,
            "previous_lease_generation": attempt.lease_generation,
            "worker_ref": worker_value,
            "lease_generation": generation,
            "lease_ref": f"local-lease:{C.content_hash({
                'intent_id': intent_value, 'attempt_id': attempt_value,
                'worker_ref': worker_value, 'lease_generation': generation})}",
            "revision_hash": intent.revision_hash,
            "scope_link_id": link_value,
            "scope_ref": scope_ref,
            "scope_epoch": scope_epoch,
            "principal": principal,
        }
        data["request_hash"] = R.request_hash(
            REPLACEMENT_EVENT, intent_value,
            {name: value for name, value in data.items()
             if name not in {"schema", "kind", "request_hash"}})
        validate_worker_replacement(state, intent_value, data)
        payload = {"schema": R.EVENT_SCHEMA, "kind": REPLACEMENT_EVENT,
                   "data": data, "request_hash": fingerprint}
        return _Pending(R.EVENT_APPENDED, intent_value, payload,
                        actor_value, None, None, None, fingerprint)

    result = store._execute(build, idempotency_key=key,
                            request_hash=fingerprint, now_ms=now_ms)
    record = result.records[0]
    data = record.payload["data"]
    if not result.duplicate:
        from .worker import signal_attempt_cancel
        signal_attempt_cancel(store, attempt_value)
    return {"intent_id": intent_value, "attempt_id": attempt_value,
            "worker_ref": data["worker_ref"],
            "lease_generation": data["lease_generation"],
            "lease_ref": data["lease_ref"],
            "checkpoint_ref": checkpoint_value,
            "record_id": record.record_id,
            "duplicate": result.duplicate}


def claim_resume(
        store: OutcomeStore, intent_id: str, attempt_id: str, *,
        checkpoint_ref: str, worker_ref: str, lease_generation: int,
        actor: str | None = None, now_ms: int | None = None) -> dict[str, Any]:
    """Durably claim executor entry once for a replacement lease generation.

    A retry after handoff but before this event can still claim and run. Once
    this event exists, the same lease cannot start a second executor; crash
    recovery must advance to a newer lease.
    """
    from .store import _request_key

    intent_value = R.identifier(intent_id, "intent_id")
    attempt_value = R.identifier(attempt_id, "attempt_id")
    checkpoint_value = R.ref(checkpoint_ref, "checkpoint_ref")
    worker_value = R.identifier(worker_ref, "worker_ref")
    generation = R.integer(lease_generation, "lease_generation", minimum=1)
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    state = store.materialize()
    attempt = state.attempts.get(attempt_value)
    if (attempt is None or attempt.intent_id != intent_value
            or attempt.assignment_ref is None):
        raise OutcomeValidationError("replacement attempt is unavailable")
    checkpoint_record = next(
        (record for record in state.records
         if record.record_id == checkpoint_value), None)
    if checkpoint_record is None:
        raise OutcomeValidationError("resume checkpoint is unavailable")
    checkpoint = validate_checkpoint(
        checkpoint_record.payload.get("data", {}).get("checkpoint"))
    replacement = next(
        (record for record in reversed(state.records)
         if record.intent_id == intent_value
         and record.event == R.EVENT_APPENDED
         and record.payload.get("kind") == REPLACEMENT_EVENT
         and record.payload.get("data", {}).get("attempt_id") == attempt_value
         and record.payload.get("data", {}).get("lease_generation") == generation),
        None)
    if replacement is None:
        raise OutcomeValidationError("resume lease has no journaled replacement")
    replacement_data = replacement.payload["data"]
    data = {
        "schema": RESUME_SCHEMA,
        "kind": RESUME_EVENT,
        "attempt_id": attempt_value,
        "checkpoint_ref": checkpoint_value,
        "checkpoint_hash": checkpoint["checkpoint_hash"],
        "worker_ref": worker_value,
        "lease_generation": generation,
        "revision_hash": attempt.revision_hash,
        "scope_link_id": replacement_data.get("scope_link_id"),
        "scope_ref": replacement_data.get("scope_ref"),
        "scope_epoch": replacement_data.get("scope_epoch"),
        "principal": replacement_data.get("principal"),
    }
    data["request_hash"] = R.request_hash(
        RESUME_EVENT, intent_value,
        {name: value for name, value in data.items()
         if name not in {"schema", "kind", "request_hash"}})
    request = {"kind": RESUME_EVENT, "data": data,
               "correlation_id": None, "causation_id": replacement.record_id}
    key = f"assignment-resume:{attempt_value}:{generation}"
    fingerprint = _request_key(R.EVENT_APPENDED, intent_value, request)
    result = store.append_event(
        intent_value, RESUME_EVENT, data,
        expected_revision_hash=attempt.revision_hash,
        causation_id=replacement.record_id,
        actor=actor_value, idempotency_key=key, now_ms=now_ms)
    return {"intent_id": intent_value, "attempt_id": attempt_value,
            "checkpoint_ref": checkpoint_value, "worker_ref": worker_value,
            "lease_generation": generation,
            "record_id": result["event_ref"],
            "duplicate": result["duplicate"],
            "request_hash": fingerprint}


def project_checkpoints(store: OutcomeStore,
                        intent_id: str) -> dict[str, list[dict[str, Any]]]:
    """Replay and validate portable checkpoints from the canonical journal."""
    intent_value = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    intent = state.intent(intent_value)
    result: dict[str, list[dict[str, Any]]] = {}
    for record in state.records:
        if (record.intent_id != intent_value
                or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != CHECKPOINT_EVENT):
            continue
        data = record.payload.get("data")
        if not isinstance(data, Mapping) or set(data) != {"schema", "checkpoint"}:
            raise OutcomeValidationError("journaled checkpoint event has invalid fields")
        if data.get("schema") != SCHEMA:
            raise OutcomeValidationError("journaled checkpoint schema is unsupported")
        checked = validate_checkpoint(data.get("checkpoint"))
        if checked["intent_id"] != intent_value:
            raise OutcomeValidationError("checkpoint belongs to another intent")
        if intent.revision_for(checked["revision_hash"]) is None:
            raise OutcomeValidationError("checkpoint revision does not exist")
        if record.idempotency_key != (
                f"assignment-checkpoint:{checked['assignment_id']}:"
                f"{checked['checkpoint_seq']}"):
            raise OutcomeValidationError("checkpoint idempotency key is invalid")
        previous = result.setdefault(checked["assignment_id"], [])
        expected = previous[-1]["checkpoint_seq"] + 1 if previous else 1
        if checked["checkpoint_seq"] != expected:
            raise OutcomeValidationError("checkpoint sequence is not consecutive")
        previous.append({**checked, "event_ref": record.record_id,
                         "seq": record.seq})
    return result


def validate_worker_replacement(
        state: Any, intent_id: str, data: Mapping[str, Any], *,
        apply: bool = False) -> dict[str, Any]:
    """Validate a fenced replacement against the replay state at this record.

    A replacement consumes the latest checkpoint for one active attempt. Its
    lease must increase, project-scoped work must still have the exact active
    local write scope, and no effect may be in flight or uncertain. Replay
    updates the attempt's worker and lease so old generations cannot finish.
    """
    allowed = {
        "schema", "kind", "attempt_id", "checkpoint_ref", "checkpoint_hash",
        "previous_worker_ref", "previous_lease_generation", "worker_ref",
        "lease_generation", "lease_ref", "revision_hash", "scope_link_id", "scope_ref",
        "scope_epoch", "principal", "request_hash",
    }
    if set(data) != allowed or data.get("schema") != REPLACEMENT_SCHEMA \
            or data.get("kind") != REPLACEMENT_EVENT:
        raise OutcomeValidationError("worker replacement event has invalid fields")
    attempt_id = R.identifier(data.get("attempt_id"), "attempt_id")
    checkpoint_ref = R.ref(data.get("checkpoint_ref"), "checkpoint_ref")
    checkpoint_hash = R._hash(data.get("checkpoint_hash"), "checkpoint_hash")
    previous_worker = R.identifier(
        data.get("previous_worker_ref"), "previous_worker_ref")
    previous_generation = R.integer(
        data.get("previous_lease_generation"), "previous_lease_generation",
        minimum=1)
    worker = R.identifier(data.get("worker_ref"), "worker_ref")
    generation = R.integer(data.get("lease_generation"), "lease_generation",
                           minimum=1)
    lease_ref = R.identifier(data.get("lease_ref"), "lease_ref")
    revision_hash = R._hash(data.get("revision_hash"), "revision_hash")
    if worker == previous_worker or generation <= previous_generation:
        raise OutcomeValidationError("replacement worker and lease must advance")
    expected_lease_ref = f"local-lease:{C.content_hash({
        'intent_id': intent_id, 'attempt_id': attempt_id,
        'worker_ref': worker, 'lease_generation': generation})}"
    if lease_ref != expected_lease_ref:
        raise OutcomeValidationError("replacement lease reference is not canonical")
    request = {key: value for key, value in data.items()
               if key not in {"schema", "kind", "request_hash"}}
    expected_hash = R.request_hash(REPLACEMENT_EVENT, intent_id, request)
    if R.require_request_hash(data) != expected_hash:
        raise OutcomeValidationError("worker replacement request hash is invalid")

    intent = state.intent(intent_id)
    attempt = state.attempts.get(attempt_id)
    if attempt is None or attempt.intent_id != intent_id:
        raise OutcomeValidationError("replacement attempt does not exist")
    work = state.work.get(attempt.work_id)
    if (attempt.state != "running" or work is None or work.intent_id != intent_id
            or intent.revision_hash != revision_hash
            or attempt.revision_hash != revision_hash
            or work.revision_hash != revision_hash):
        raise OutcomeValidationError("replacement attempt is not current and running")
    if (attempt.worker_ref != previous_worker
            or attempt.lease_generation != previous_generation):
        raise OutcomeValidationError("replacement lease is stale")

    ssh_mappings = [mapping for mapping in state.backend_mappings.values()
                    if mapping.intent_id == intent_id
                    and str(mapping.payload.get("backend_id", "")).startswith(
                        "ssh-json-192.168.40.19-")]
    if ssh_mappings:
        fence_requests = [record for record in state.records
                          if record.intent_id == intent_id
                          and record.event == R.EVENT_APPENDED
                          and record.payload.get("kind") == FENCE_REQUEST_EVENT
                          and record.payload.get("data", {}).get("attempt_id") == attempt_id
                          and record.payload.get("data", {}).get("lease_generation") == generation]
        if len(fence_requests) != 1:
            raise OutcomeTransitionError(
                "SSH worker replacement requires one journaled remote fence request")
        fence_request = fence_requests[0]
        fence_data = fence_request.payload.get("data", {})
        receipt = next((record for record in state.records
                        if record.intent_id == intent_id
                        and record.event == R.EVENT_APPENDED
                        and record.payload.get("kind") == FENCE_RECEIPT_EVENT
                        and record.payload.get("data", {}).get("request_ref")
                        == fence_request.record_id
                        and record.payload.get("data", {}).get("request_hash")
                        == fence_data.get("request_hash")), None)
        if receipt is None:
            raise OutcomeTransitionError(
                "SSH worker replacement is waiting for its remote fence receipt")
        if (fence_data.get("previous_worker_ref") != previous_worker
                or fence_data.get("previous_generation") != previous_generation
                or fence_data.get("worker_ref") != worker
                or fence_data.get("lease_generation") != generation
                or fence_data.get("checkpoint_ref") != checkpoint_ref):
            raise OutcomeConflictError(
                "SSH remote fence receipt does not match this replacement")

    checkpoint_history: dict[str, list[tuple[Any, dict[str, Any]]]] = {}
    for candidate in state.records:
        if (candidate.intent_id != intent_id
                or candidate.event != R.EVENT_APPENDED
                or candidate.payload.get("kind") != CHECKPOINT_EVENT):
            continue
        checkpoint_data = candidate.payload.get("data")
        if (not isinstance(checkpoint_data, Mapping)
                or set(checkpoint_data) != {"schema", "checkpoint"}
                or checkpoint_data.get("schema") != SCHEMA):
            raise OutcomeValidationError("journaled checkpoint record is malformed")
        checked = validate_checkpoint(checkpoint_data.get("checkpoint"))
        if (checked["intent_id"] != intent_id
                or intent.revision_for(checked["revision_hash"]) is None):
            raise OutcomeValidationError("journaled checkpoint revision is invalid")
        expected_key = (f"assignment-checkpoint:{checked['assignment_id']}:"
                        f"{checked['checkpoint_seq']}")
        if candidate.idempotency_key != expected_key:
            raise OutcomeValidationError("journaled checkpoint idempotency key is invalid")
        history = checkpoint_history.setdefault(checked["assignment_id"], [])
        expected_seq = history[-1][1]["checkpoint_seq"] + 1 if history else 1
        if checked["checkpoint_seq"] != expected_seq:
            raise OutcomeValidationError("journaled checkpoint sequence is not consecutive")
        history.append((candidate, checked))

    checkpoint_entry = next(
        ((record, checked)
         for rows in checkpoint_history.values()
         for record, checked in rows if record.record_id == checkpoint_ref),
        None)
    if checkpoint_entry is None:
        raise OutcomeValidationError("replacement checkpoint is not journaled")
    checkpoint_record, checkpoint = checkpoint_entry
    if (checkpoint["checkpoint_hash"] != checkpoint_hash
            or checkpoint["intent_id"] != intent_id
            or checkpoint["revision_hash"] != revision_hash
            or checkpoint["assignment_id"] != attempt.assignment_ref):
        raise OutcomeValidationError("checkpoint does not match the active attempt")
    checkpoint_worker, checkpoint_generation = _attempt_lease_at(
        state, intent_id, attempt_id, checkpoint_record.seq)
    if (checkpoint["worker_id"] != checkpoint_worker
            or checkpoint["lease_generation"] != checkpoint_generation):
        raise OutcomeValidationError("checkpoint lease did not own the assignment")
    latest = checkpoint_history[checkpoint["assignment_id"]][-1][0]
    if latest.record_id != checkpoint_ref:
        raise OutcomeValidationError("replacement checkpoint is no longer latest")
    if any(effect.intent_id == intent_id
           and effect.payload.get("attempt_id") == attempt_id
           and effect.seq > checkpoint_record.seq
           for effect in state.effects.values()):
        raise OutcomeValidationError(
            "an effect was recorded after the checkpoint; a newer checkpoint is required")
    unresolved = _unresolved_attempt_effects(state, intent_id, attempt_id)
    if unresolved:
        raise OutcomeValidationError("attempt has an unresolved effect")
    if _pending_attempt_cancellations(state, intent_id, attempt_id):
        raise OutcomeValidationError(
            "attempt has a pending cancellation request")

    link_id = data.get("scope_link_id")
    scope_ref = data.get("scope_ref")
    scope_epoch = data.get("scope_epoch")
    principal = data.get("principal")
    if work.project_ref is None:
        if any(value is not None for value in
               (link_id, scope_ref, scope_epoch, principal)):
            raise OutcomeValidationError("unscoped work cannot claim project scope")
    else:
        link_id = R.identifier(link_id, "scope_link_id")
        scope_ref = R.identifier(scope_ref, "scope_ref")
        scope_epoch = R.integer(scope_epoch, "scope_epoch", minimum=1)
        principal = R.text(principal, "principal", limit=128)
        attempt = state.attempts.get(attempt_id)
        if work.project_link_id is None or attempt is None or attempt.project_link_id != work.project_link_id or link_id != work.project_link_id:
            raise OutcomeValidationError(
                "replacement scope must match the work's pinned project link")
        link = state.project_links.get(link_id)
        scope = state.project_scopes.get(link_id)
        if (link is None or link.intent_id != intent_id
                or link.payload.get("project_id") != work.project_ref
                or scope is None or scope.intent_id != intent_id
                or scope.payload.get("project_id") != work.project_ref
                or scope.payload.get("scope_ref") != scope_ref
                or scope.payload.get("epoch") != scope_epoch
                or scope.payload.get("principal") != principal
                or "write" not in scope.payload.get("capabilities", ())):
            raise OutcomeValidationError("replacement project write scope is stale")

    result = {"attempt_id": attempt_id, "worker_ref": worker,
              "lease_generation": generation,
              "checkpoint_ref": checkpoint_ref,
              "checkpoint_hash": checkpoint_hash,
              "revision_hash": revision_hash}
    if apply:
        attempt.worker_ref = worker
        attempt.lease_generation = generation
        attempt.lease_ref = lease_ref
        attempt.last_seq = state.cursor + 1
        work.last_seq = state.cursor + 1
    return result


def validate_resume_started(
        state: Any, intent_id: str, data: Mapping[str, Any], *,
        idempotency_key: str) -> dict[str, Any]:
    """Validate a durable one-time executor admission for a lease."""
    allowed = {
        "schema", "kind", "attempt_id", "checkpoint_ref", "checkpoint_hash",
        "worker_ref", "lease_generation", "revision_hash", "scope_link_id",
        "scope_ref", "scope_epoch", "principal", "request_hash",
    }
    if set(data) != allowed or data.get("schema") != RESUME_SCHEMA \
            or data.get("kind") != RESUME_EVENT:
        raise OutcomeValidationError("resume admission event has invalid fields")
    attempt_id = R.identifier(data.get("attempt_id"), "attempt_id")
    generation = R.integer(data.get("lease_generation"), "lease_generation", minimum=1)
    if idempotency_key != f"assignment-resume:{attempt_id}:{generation}":
        raise OutcomeValidationError("resume admission idempotency key is invalid")
    request = {key: value for key, value in data.items()
               if key not in {"schema", "kind", "request_hash"}}
    if R.require_request_hash(data) != R.request_hash(RESUME_EVENT, intent_id, request):
        raise OutcomeValidationError("resume admission request hash is invalid")
    intent = state.intent(intent_id)
    attempt = state.attempts.get(attempt_id)
    if (attempt is None or attempt.intent_id != intent_id
            or attempt.state != "running"
            or attempt.worker_ref != data.get("worker_ref")
            or attempt.lease_generation != generation):
        raise OutcomeStaleError("resume admission lease is no longer current")
    revision_hash = R._hash(data.get("revision_hash"), "revision_hash")
    work = state.work.get(attempt.work_id)
    if (work is None or intent.revision_hash != revision_hash
            or attempt.revision_hash != revision_hash
            or work.revision_hash != revision_hash):
        raise OutcomeStaleError("resume admission revision is no longer current")
    checkpoint_ref = R.ref(data.get("checkpoint_ref"), "checkpoint_ref")
    checkpoint_hash = R._hash(data.get("checkpoint_hash"), "checkpoint_hash")
    checkpoint_record = next((record for record in state.records
                              if record.record_id == checkpoint_ref
                              and record.intent_id == intent_id
                              and record.event == R.EVENT_APPENDED
                              and record.payload.get("kind") == CHECKPOINT_EVENT), None)
    if checkpoint_record is None:
        raise OutcomeValidationError("resume checkpoint is not journaled")
    checkpoint = validate_checkpoint(checkpoint_record.payload.get("data", {}).get("checkpoint"))
    if (checkpoint["checkpoint_hash"] != checkpoint_hash
            or checkpoint["assignment_id"] != attempt.assignment_ref
            or checkpoint["revision_hash"] != revision_hash):
        raise OutcomeValidationError("resume checkpoint does not match assignment")
    history = project_checkpoints_from_state(state, intent_id, checkpoint["assignment_id"])
    if not history or history[-1][0] != checkpoint_ref:
        raise OutcomeValidationError("resume checkpoint is no longer latest")
    owner, owner_generation = _attempt_lease_at(
        state, intent_id, attempt_id, checkpoint_record.seq)
    if checkpoint["worker_id"] != owner or checkpoint["lease_generation"] != owner_generation:
        raise OutcomeValidationError("resume checkpoint has the wrong lease owner")
    if any(effect.intent_id == intent_id and effect.payload.get("attempt_id") == attempt_id
           and effect.seq > checkpoint_record.seq for effect in state.effects.values()):
        raise OutcomeTransitionError("effect recorded after checkpoint; newer checkpoint required")
    if _unresolved_attempt_effects(state, intent_id, attempt_id):
        raise OutcomeTransitionError("resume attempt has an unresolved effect")
    if _pending_attempt_cancellations(state, intent_id, attempt_id):
        raise OutcomeTransitionError(
            "resume attempt has a pending cancellation request")
    replacement = next((record for record in reversed(state.records)
                        if record.intent_id == intent_id
                        and record.event == R.EVENT_APPENDED
                        and record.payload.get("kind") == REPLACEMENT_EVENT
                        and record.payload.get("data", {}).get("attempt_id") == attempt_id
                        and record.payload.get("data", {}).get("lease_generation") == generation), None)
    if replacement is None:
        raise OutcomeValidationError("resume lease has no replacement event")
    replacement_data = replacement.payload["data"]
    for field in ("scope_link_id", "scope_ref", "scope_epoch", "principal"):
        if data.get(field) != replacement_data.get(field):
            raise OutcomeValidationError("resume admission scope differs from replacement")
    if work.project_ref is not None:
        link_id = data.get("scope_link_id")
        scope = state.project_scopes.get(link_id)
        if (scope is None or scope.payload.get("project_id") != work.project_ref
                or scope.payload.get("scope_ref") != data.get("scope_ref")
                or scope.payload.get("epoch") != data.get("scope_epoch")
                or scope.payload.get("principal") != data.get("principal")
                or "write" not in scope.payload.get("capabilities", ())):
            raise OutcomeStaleError("resume project write scope is no longer current")
    return {"attempt_id": attempt_id, "lease_generation": generation,
            "checkpoint_ref": checkpoint_ref}


def project_checkpoints_from_state(state: Any, intent_id: str,
                                   assignment_id: str) -> list[tuple[str, dict[str, Any]]]:
    rows: list[tuple[str, dict[str, Any]]] = []
    for record in state.records:
        if (record.intent_id != intent_id or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != CHECKPOINT_EVENT):
            continue
        checked = validate_checkpoint(record.payload.get("data", {}).get("checkpoint"))
        if checked["assignment_id"] == assignment_id:
            if record.idempotency_key != (f"assignment-checkpoint:{assignment_id}:"
                                          f"{checked['checkpoint_seq']}"):
                raise OutcomeValidationError("checkpoint idempotency key is invalid")
            expected = len(rows) + 1
            if checked["checkpoint_seq"] != expected:
                raise OutcomeValidationError("checkpoint sequence is not consecutive")
            rows.append((record.record_id, checked))
    return rows


def _unresolved_attempt_effects(state: Any, intent_id: str,
                                attempt_id: str) -> list[Any]:
    latest: dict[str, Any] = {}
    for effect in state.effects.values():
        if effect.intent_id == intent_id and effect.payload.get("attempt_id") == attempt_id:
            key = effect.payload.get("effect_key")
            if isinstance(key, str):
                latest[key] = effect
    return [row for row in latest.values()
            if row.payload.get("state") in {"intended", "uncertain"}]


def _pending_attempt_cancellations(state: Any, intent_id: str,
                                   attempt_id: str) -> list[Any]:
    return [request for request in state.cancellation_requests.values()
            if request.intent_id == intent_id
            and request.payload.get("attempt_id") == attempt_id
            and request.payload.get("status") == "pending"]


def _attempt_lease_at(state: Any, intent_id: str, attempt_id: str,
                      before_seq: int) -> tuple[str | None, int | str]:
    started = next((record for record in state.records
                    if record.intent_id == intent_id
                    and record.event == R.ATTEMPT_STARTED
                    and record.payload.get("attempt_id") == attempt_id
                    and record.seq < before_seq), None)
    if started is None:
        raise OutcomeValidationError("checkpoint precedes its attempt start")
    worker = started.payload.get("worker_ref")
    generation = R.lease_generation(started.payload.get("lease_generation"))
    for record in state.records:
        if record.seq >= before_seq:
            break
        if (record.intent_id == intent_id
                and record.event == R.EVENT_APPENDED
                and record.payload.get("kind") == REPLACEMENT_EVENT
                and record.payload.get("data", {}).get("attempt_id") == attempt_id):
            data = record.payload["data"]
            worker = data.get("worker_ref")
            generation = R.lease_generation(data.get("lease_generation"))
    if not isinstance(worker, str):
        raise OutcomeValidationError("checkpoint assignment worker is missing")
    return worker, generation


__all__ = ["CHECKPOINT_EVENT", "REPLACEMENT_EVENT", "REPLACEMENT_SCHEMA",
           "SCHEMA", "create_checkpoint",
           "validate_checkpoint", "replacement_recovery_decision",
           "record_checkpoint", "project_checkpoints", "replace_attempt_worker",
           "validate_checkpoint_event", "validate_worker_replacement"]
