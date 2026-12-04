"""Preview-first, journaled repository settings transactions.

Raw preimages and typed proposed values live only in a protected artifact under
OutcomeStore.directory. The canonical outcomes journal records hashes,
references, revision and approval facts, never configuration contents.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping

from ozagia.core import contracts as C
from ozagia.core import settings as S
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore

SCHEMA = "ozagia.outcomes.settings_transaction.v1"
# This policy is deliberately code-owned. Repository settings proposals cannot
# supply or edit the authority that governs their own apply/rollback. Every
# settings transaction requires a separate exact journal decision.
TRUSTED_SETTINGS_POLICY_REF = "ozagia.settings.operator-approval.v1"
EVENT_PREVIEW = "settings.preview"
EVENT_APPLY_STARTED = "settings.apply_started"
EVENT_APPLIED = "settings.applied"
EVENT_ROLLBACK_STARTED = "settings.rollback_started"
EVENT_ROLLED_BACK = "settings.rolled_back"
EVENT_CONFLICT = "settings.conflict"
EVENT_ARTIFACT_CLEANUP_STARTED = "settings.artifact_cleanup_started"
EVENT_ARTIFACT_CLEANUP_COMPLETED = "settings.artifact_cleanup_completed"
RETENTION_SCHEMA = "ozagia.outcomes.settings_artifact_retention.v1"
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
DEFAULT_ARTIFACT_RETENTION_MS = 30 * 24 * 60 * 60 * 1000


def preview_settings(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    values: Mapping[str, Any],
    *,
    policy_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Validate/render a repository-scope proposal and journal its digests."""
    intent = R.identifier(intent_id, "intent_id")
    tx = R.identifier(transaction_id, "transaction_id")
    policy = _trusted_policy_ref(policy_ref)
    if not isinstance(values, Mapping) or not values:
        raise OutcomeValidationError("settings values must be a non-empty object")
    normalized = {key: S.validate_value(key, value)
                  for key, value in values.items()}
    prior = _transaction_events(store, intent, tx)
    if prior:
        existing = _require_preview(store, intent, tx)
        artifact = _load_artifact(store, existing["artifact_ref"])
        if (existing["policy_ref"] != policy
                or _values_hash(normalized) != existing["proposal_values_sha256"]
                or artifact["values"] != normalized):
            raise OutcomeConflictError("transaction_id already identifies another preview")
        return {"transaction_id": tx, "duplicate": True, **existing, "diff": ""}
    preview = S.preview_values(store.root, normalized, scope="repo")
    path = S.repo_config_path(store.root)
    preimage = path.read_bytes() if path.is_file() else b""
    preimage_hash = hashlib.sha256(preimage).hexdigest()
    if (preimage_hash != preview["preimage_sha256"]
            or path.is_file() != preview["preimage_exists"]):
        raise OutcomeStaleError("settings changed while preview was being prepared")
    proposal_hash = preview["proposal_sha256"]
    proposal_values_hash = _values_hash(normalized)
    state = store.materialize()
    current = state.intent(intent)
    action_digests = {
        operation: C.content_hash({
            "schema": SCHEMA,
            "intent_id": intent,
            "transaction_id": tx,
            "revision_hash": current.revision_hash,
            "operation": operation,
            "scope": "repo",
            "config_ref": "ozagia/config.toml",
            "preimage_exists": preview["preimage_exists"],
            "proposal_exists": preview["proposal_exists"],
            "preimage_sha256": preimage_hash,
            "proposal_sha256": proposal_hash,
            "policy_ref": policy,
        })
        for operation in ("apply", "rollback")
    }
    artifact = {
        "schema": SCHEMA,
        "transaction_id": tx,
        "intent_id": intent,
        "revision_hash": current.revision_hash,
        "policy_ref": policy,
        "scope": "repo",
        "preimage_exists": preview["preimage_exists"],
        "proposal_exists": preview["proposal_exists"],
        "preimage_sha256": preimage_hash,
        "proposal_sha256": proposal_hash,
        "proposal_values_sha256": proposal_values_hash,
        "preimage_b64": base64.b64encode(preimage).decode("ascii"),
        "values": normalized,
    }
    artifact_ref = f"settings/{tx}.json"
    _write_artifact(store, artifact_ref, artifact)
    payload = {
        "schema": SCHEMA,
        "transaction_id": tx,
        "intent_id": intent,
        "revision_hash": current.revision_hash,
        "scope": "repo",
        "config_ref": "ozagia/config.toml",
        "preimage_exists": preview["preimage_exists"],
        "proposal_exists": preview["proposal_exists"],
        "preimage_sha256": preimage_hash,
        "proposal_sha256": proposal_hash,
        "proposal_values_sha256": proposal_values_hash,
        "artifact_ref": artifact_ref,
        "policy_ref": policy,
        "action_digests": action_digests,
        "changed": preview["changed"],
    }
    appended = store.append_event(
        intent, EVENT_PREVIEW, payload,
        expected_revision_hash=current.revision_hash,
        actor=actor, idempotency_key=f"settings:{tx}:preview")
    return {"transaction_id": tx, "duplicate": appended["duplicate"],
            **payload, "diff": preview["diff"]}


def create_settings_gate(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    gate_id: str,
    *,
    operation: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Create an exact gate; a separate decision-record action approves it."""
    tx = R.identifier(transaction_id, "transaction_id")
    with _artifact_transaction_lock(store, tx):
        return _create_settings_gate_locked(
            store, intent_id, tx, gate_id, operation=operation, actor=actor)


def _create_settings_gate_locked(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    gate_id: str,
    *,
    operation: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Create a gate while serialized with artifact cleanup and rollback."""
    intent = R.identifier(intent_id, "intent_id")
    tx = R.identifier(transaction_id, "transaction_id")
    gate = R.identifier(gate_id, "gate_id")
    if operation not in {"apply", "rollback"}:
        raise OutcomeValidationError("operation must be apply or rollback")
    preview = _require_preview(store, intent, tx)
    state = store.materialize()
    current = state.intent(intent)
    if current.revision_hash != preview["revision_hash"]:
        raise OutcomeStaleError("settings preview is bound to an old intent revision")
    expected_base = (preview["preimage_sha256"] if operation == "apply"
                     else preview["proposal_sha256"])
    action = C.content_hash({
        "schema": SCHEMA, "intent_id": intent, "transaction_id": tx,
        "revision_hash": preview["revision_hash"], "operation": operation,
        "scope": "repo", "config_ref": "ozagia/config.toml",
        "preimage_exists": preview["preimage_exists"],
        "proposal_exists": preview["proposal_exists"],
        "preimage_sha256": preview["preimage_sha256"],
        "proposal_sha256": preview["proposal_sha256"],
        "policy_ref": preview["policy_ref"],
    })
    if action != preview["action_digests"][operation]:
        raise OutcomeStaleError("settings action digest differs from preview")
    result = store.record_gate(
        intent, gate, required=True,
        revision_hash=preview["revision_hash"], action_digest=action,
        target=f"settings:{tx}:{operation}", expected_base=expected_base,
        policy_version=preview["policy_ref"],
        detail=f"Approve repository settings {operation} for transaction {tx}",
        actor=actor, idempotency_key=f"settings:{tx}:{operation}:gate:{gate}")
    return {"intent_id": intent, "transaction_id": tx,
            "operation": operation, "action_digest": action,
            "expected_base": expected_base, "policy_ref": preview["policy_ref"],
            **result}


def apply_settings(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    decision_ref: str,
    *,
    policy_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Apply an exact approved preview, or reconcile an admitted write."""
    intent = R.identifier(intent_id, "intent_id")
    tx = R.identifier(transaction_id, "transaction_id")
    preview = _require_preview(store, intent, tx)
    events = _transaction_events(store, intent, tx)
    if any(item["kind"] == EVENT_APPLIED for item in events):
        return {"transaction_id": tx, "state": "applied", "duplicate": True,
                "after_sha256": preview["proposal_sha256"]}
    current, current_exists = _settings_state(store)
    start = next((item for item in events
                  if item["kind"] == EVENT_APPLY_STARTED), None)
    if (start is not None and current == preview["proposal_sha256"]
            and current_exists == preview["proposal_exists"]):
        # The write completed before a crash. Finalize its journal receipt even
        # if a later decision or intent revision now supersedes the approval.
        recovery = {**preview, "decision_ref": start["data"]["decision_ref"]}
        _append_operation_event(store, intent, tx, EVENT_APPLIED,
                                recovery, actor=actor, recovered=True,
                                after_sha256=current,
                                after_exists=current_exists)
        return {"transaction_id": tx, "state": "applied", "duplicate": True,
                "after_sha256": current}

    if _trusted_policy_ref(policy_ref) != preview["policy_ref"]:
        raise OutcomeStaleError("settings policy changed since preview")
    approval = _approved_decision(store, intent, tx, decision_ref, "apply")
    artifact = _load_artifact(store, approval["artifact_ref"])
    if store.materialize().intent(intent).revision_hash != approval["revision_hash"]:
        raise OutcomeStaleError("settings transaction belongs to an old intent revision")
    if start is None:
        _append_operation_event(store, intent, tx, EVENT_APPLY_STARTED,
                                approval, actor=actor)
    if (current != approval["preimage_sha256"]
            or current_exists != approval["preimage_exists"]):
        _append_operation_event(store, intent, tx, EVENT_CONFLICT,
                                approval, actor=actor,
                                observed_sha256=current,
                                observed_exists=current_exists,
                                operation="apply")
        raise OutcomeStaleError("settings changed after preview; apply refused")
    try:
        result = S.set_values_if_digest(
            store.root, artifact["values"], approval["preimage_sha256"],
            scope="repo", expected_proposal_sha256=approval["proposal_sha256"],
            expected_exists=approval["preimage_exists"])
    except S.SettingsError as exc:
        observed = _settings_digest(store)
        _append_operation_event(store, intent, tx, EVENT_CONFLICT,
                                approval, actor=actor,
                                observed_sha256=observed,
                                observed_exists=_settings_state(store)[1],
                                operation="apply")
        raise OutcomeStaleError(f"settings apply refused: {exc}") from None
    _append_operation_event(store, intent, tx, EVENT_APPLIED,
                            approval, actor=actor,
                            after_sha256=result["after_digest"],
                            after_exists=approval["proposal_exists"])
    return {"transaction_id": tx, "state": "applied", "duplicate": False,
            "after_sha256": result["after_digest"], "changed": result["changed"]}

def rollback_settings(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    decision_ref: str,
    *,
    policy_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Restore the exact preview preimage under the artifact lifecycle lock."""
    tx = R.identifier(transaction_id, "transaction_id")
    with _artifact_transaction_lock(store, tx):
        return _rollback_settings_locked(
            store, intent_id, tx, decision_ref,
            policy_ref=policy_ref, actor=actor)


def _rollback_settings_locked(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    decision_ref: str,
    *,
    policy_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Restore the exact preview preimage after an approved rollback gate."""
    intent = R.identifier(intent_id, "intent_id")
    tx = R.identifier(transaction_id, "transaction_id")
    preview = _require_preview(store, intent, tx)
    events = _transaction_events(store, intent, tx)
    if not any(item["kind"] == EVENT_APPLIED for item in events):
        raise OutcomeConflictError("settings transaction has not been applied")
    if any(item["kind"] == EVENT_ROLLED_BACK for item in events):
        return {"transaction_id": tx, "state": "rolled_back", "duplicate": True,
                "after_sha256": preview["preimage_sha256"]}
    current, current_exists = _settings_state(store)
    start = next((item for item in events
                  if item["kind"] == EVENT_ROLLBACK_STARTED), None)
    if (start is not None and current == preview["preimage_sha256"]
            and current_exists == preview["preimage_exists"]):
        recovery = {**preview, "decision_ref": start["data"]["decision_ref"]}
        _append_operation_event(store, intent, tx, EVENT_ROLLED_BACK,
                                recovery, actor=actor, recovered=True,
                                after_sha256=current,
                                after_exists=current_exists)
        return {"transaction_id": tx, "state": "rolled_back", "duplicate": True,
                "after_sha256": current}

    if _trusted_policy_ref(policy_ref) != preview["policy_ref"]:
        raise OutcomeStaleError("settings policy changed since preview")
    approval = _approved_decision(store, intent, tx, decision_ref, "rollback")
    artifact = _load_artifact(store, approval["artifact_ref"])
    if store.materialize().intent(intent).revision_hash != approval["revision_hash"]:
        raise OutcomeStaleError("settings transaction belongs to an old intent revision")
    if start is None:
        _append_operation_event(store, intent, tx, EVENT_ROLLBACK_STARTED,
                                approval, actor=actor)
    if (current != approval["proposal_sha256"]
            or current_exists != approval["proposal_exists"]):
        _append_operation_event(store, intent, tx, EVENT_CONFLICT,
                                approval, actor=actor,
                                observed_sha256=current,
                                observed_exists=current_exists,
                                operation="rollback")
        raise OutcomeStaleError("settings changed after apply; rollback refused")
    preimage = base64.b64decode(artifact["preimage_b64"], validate=True)
    try:
        result = S.restore_repo_bytes_if_digest(
            store.root, preimage, approval["proposal_sha256"],
            expected_restored_sha256=approval["preimage_sha256"],
            restore_exists=artifact["preimage_exists"],
            expected_exists=approval["proposal_exists"])
    except S.SettingsError as exc:
        observed = _settings_digest(store)
        _append_operation_event(store, intent, tx, EVENT_CONFLICT,
                                approval, actor=actor,
                                observed_sha256=observed,
                                observed_exists=_settings_state(store)[1],
                                operation="rollback")
        raise OutcomeStaleError(f"settings rollback refused: {exc}") from None
    _append_operation_event(store, intent, tx, EVENT_ROLLED_BACK,
                            approval, actor=actor,
                            after_sha256=result["after_digest"],
                            after_exists=approval["preimage_exists"])
    return {"transaction_id": tx, "state": "rolled_back", "duplicate": False,
            "after_sha256": result["after_digest"]}


def cleanup_settings_artifact(
    store: OutcomeStore,
    intent_id: str,
    transaction_id: str,
    *,
    now_ms: int,
    retention_ms: int = DEFAULT_ARTIFACT_RETENTION_MS,
    actor: str | None = None,
) -> dict[str, Any]:
    """Delete a resolved settings artifact after an explicit retention window.

    Cleanup is opt-in and local. It records a durable start marker before
    unlinking, then fsyncs the artifact directory and records completion. A
    retry after a crash either finishes the unlink or certifies that the
    already-removed artifact is gone. Unresolved effects and rollback-started
    transactions are retained.
    """
    intent = R.identifier(intent_id, "intent_id")
    tx = R.identifier(transaction_id, "transaction_id")
    now = R.timestamp(now_ms, "now_ms")
    retention = R.integer(retention_ms, "retention_ms", minimum=1)
    if retention > 10 * 365 * 24 * 60 * 60 * 1000:
        raise OutcomeValidationError("retention_ms exceeds the supported bound")

    with _artifact_transaction_lock(store, tx):
        events = _transaction_events(store, intent, tx)
        if not events:
            raise OutcomeNotFoundError("settings preview does not exist")
        cleanup = _artifact_cleanup_events(store, intent, tx)
        start = cleanup.get("start")
        completed = cleanup.get("completed")
        if completed is not None:
            path = _artifact_path(store, completed["data"]["artifact_ref"])
            return {
                "intent_id": intent, "transaction_id": tx,
                "state": "cleaned", "duplicate": True,
                "artifact_present": path.exists() or path.is_symlink(),
                "cleanup_ref": completed["record_id"],
                "eligible_at_ms": completed["data"]["eligible_at_ms"],
            }

        if start is None:
            preview = _require_preview(store, intent, tx)
            terminal = _settings_terminal(events)
            if terminal is None:
                return {"intent_id": intent, "transaction_id": tx,
                        "state": "retained", "duplicate": False,
                        "reason": "transaction is unresolved"}
            resolution, terminal_ms = terminal
            eligible_at = terminal_ms + retention
            if now < eligible_at:
                return {"intent_id": intent, "transaction_id": tx,
                        "state": "retained", "duplicate": False,
                        "reason": "rollback retention has not expired",
                        "eligible_at_ms": eligible_at}
            if _rollback_remains_eligible(
                    store, intent, tx, preview, now_ms=now):
                return {"intent_id": intent, "transaction_id": tx,
                        "state": "retained", "duplicate": False,
                        "reason": "a rollback gate remains open",
                        "eligible_at_ms": eligible_at}
            # _require_preview has verified both the artifact identity and its
            # owner-only mode before the irreversible cleanup marker is added.
            data = {
                "schema": RETENTION_SCHEMA,
                "transaction_id": tx,
                "intent_id": intent,
                "artifact_ref": preview["artifact_ref"],
                "resolution_ref": resolution["record_id"],
                "retention_ms": retention,
                "eligible_at_ms": eligible_at,
            }
            result = store.append_event(
                intent, EVENT_ARTIFACT_CLEANUP_STARTED, data,
                actor=actor, now_ms=now,
                idempotency_key=f"settings:{tx}:artifact-cleanup-started")
            start = {"data": data, "record_id": result["event_ref"]}
        else:
            data = start["data"]
            if data["retention_ms"] != retention:
                raise OutcomeConflictError(
                    "cleanup retry must use the journaled retention window")

        artifact_ref = start["data"]["artifact_ref"]
        path = _artifact_path(store, artifact_ref)
        if path.exists() or path.is_symlink():
            # Revalidate protected permissions and bytes before deleting. A
            # symlink or tampered artifact is never followed or removed.
            _load_artifact(store, artifact_ref)
            path.unlink()
            _fsync_directory(path.parent)
        completion_data = dict(start["data"])
        result = store.append_event(
            intent, EVENT_ARTIFACT_CLEANUP_COMPLETED, completion_data,
            actor=actor, now_ms=now,
            idempotency_key=f"settings:{tx}:artifact-cleanup-completed")
        return {"intent_id": intent, "transaction_id": tx,
                "state": "cleaned", "duplicate": result["duplicate"],
                "artifact_present": False,
                "cleanup_ref": result["event_ref"],
                "eligible_at_ms": start["data"]["eligible_at_ms"]}

def _approved_decision(store: OutcomeStore, intent: str, tx: str,
                       decision_ref: str, operation: str) -> dict[str, Any]:
    decision_id = R.ref(decision_ref, "decision_ref")
    preview = _require_preview(store, intent, tx)
    state = store.materialize()
    state.intent(intent)
    decision = state.decisions.get(decision_id)
    if decision is None or decision.intent_id != intent:
        raise OutcomeNotFoundError("settings decision does not exist")
    gate_id = decision.payload.get("gate_id")
    latest = max((item for item in state.decisions.values()
                  if item.intent_id == intent
                  and item.payload.get("gate_id") == gate_id),
                 key=lambda item: item.seq, default=None)
    if latest is None or latest.record_id != decision_id:
        raise OutcomeStaleError("settings approval was superseded by a later decision")
    if decision.payload.get("decision") != "approved":
        raise OutcomeStaleError("settings transaction requires an approved decision")
    gate = state.gates.get(gate_id)
    expected_target = f"settings:{tx}:{operation}"
    expected_base = (preview["preimage_sha256"] if operation == "apply"
                     else preview["proposal_sha256"])
    expected_action = preview["action_digests"][operation]
    if (gate is None or gate.intent_id != intent
            or gate.payload.get("target") != expected_target
            or gate.payload.get("revision_hash") != preview["revision_hash"]
            or gate.payload.get("required") is not True
            or gate.payload.get("action_digest") != expected_action
            or gate.payload.get("expected_base") != expected_base
            or gate.payload.get("policy_version") != preview["policy_ref"]
            or decision.payload.get("action_digest") != expected_action
            or decision.payload.get("expected_base") != expected_base
            or decision.payload.get("policy_version") != preview["policy_ref"]):
        raise OutcomeStaleError("settings decision does not approve this exact transaction")
    expiry = gate.payload.get("expires_at")
    if expiry is not None and expiry <= store._now(None):
        raise OutcomeStaleError("settings approval has expired")
    return {**preview, "decision_ref": decision_id,
            "gate_id": gate_id, "operation": operation}


def _require_preview(store: OutcomeStore, intent: str,
                     tx: str) -> dict[str, Any]:
    events = _transaction_events(store, intent, tx)
    if _artifact_cleanup_events(store, intent, tx).get("start") is not None:
        raise OutcomeConflictError(
            "settings artifact cleanup has started for this transaction")
    matches = [item["data"] for item in events
               if item["kind"] == EVENT_PREVIEW]
    if not matches:
        raise OutcomeNotFoundError("settings preview does not exist")
    first = matches[0]
    if any(item != first for item in matches):
        raise OutcomeConflictError("settings transaction has conflicting previews")
    expected = {
        "schema", "transaction_id", "intent_id", "revision_hash", "scope", "config_ref",
        "preimage_exists", "proposal_exists", "preimage_sha256", "proposal_sha256",
        "proposal_values_sha256", "artifact_ref", "policy_ref", "action_digests", "changed",
    }
    if set(first) != expected or first.get("schema") != SCHEMA:
        raise OutcomeValidationError("journaled settings preview is invalid")
    artifact = _load_artifact(store, first["artifact_ref"])
    for name in ("transaction_id", "intent_id", "revision_hash", "policy_ref",
                 "preimage_exists", "proposal_exists", "preimage_sha256", "proposal_sha256",
                 "proposal_values_sha256", "scope"):
        if artifact.get(name) != first.get(name):
            raise OutcomeValidationError("settings artifact differs from journal preview")
    state = store.materialize()
    _validate_preview_payload(first)
    _validate_transaction_order(
        _transaction_events(store, intent, tx), first, state)
    return first



def _validate_preview_payload(preview: Mapping[str, Any]) -> None:
    if preview.get("scope") != "repo" or preview.get("config_ref") != "ozagia/config.toml":
        raise OutcomeValidationError("settings preview target is unsupported")
    for name in ("revision_hash", "preimage_sha256", "proposal_sha256",
                 "proposal_values_sha256"):
        R._hash(preview.get(name), name)
    _trusted_policy_ref(preview.get("policy_ref"))
    if (not isinstance(preview.get("preimage_exists"), bool)
            or not isinstance(preview.get("proposal_exists"), bool)
            or not isinstance(preview.get("changed"), bool)):
        raise OutcomeValidationError("settings preview flags are invalid")
    if preview["proposal_exists"] != (preview["preimage_exists"] or preview["changed"]):
        raise OutcomeValidationError("settings proposal existence is inconsistent")
    digests = preview.get("action_digests")
    if not isinstance(digests, Mapping) or set(digests) != {"apply", "rollback"}:
        raise OutcomeValidationError("settings preview action digests are invalid")
    for operation in ("apply", "rollback"):
        expected = C.content_hash({
            "schema": SCHEMA,
            "intent_id": preview["intent_id"],
            "transaction_id": preview["transaction_id"],
            "revision_hash": preview["revision_hash"],
            "operation": operation,
            "scope": "repo",
            "config_ref": "ozagia/config.toml",
            "preimage_exists": preview["preimage_exists"],
            "proposal_exists": preview["proposal_exists"],
            "preimage_sha256": preview["preimage_sha256"],
            "proposal_sha256": preview["proposal_sha256"],
            "policy_ref": preview["policy_ref"],
        })
        if digests.get(operation) != expected:
            raise OutcomeValidationError("settings preview action digest is inconsistent")


def _trusted_policy_ref(value: Any) -> str:
    """Resolve the one locally trusted settings policy, failing closed.

    ``policy_ref`` used to be arbitrary caller metadata. That allowed a caller
    to label a proposal with a policy that did not actually govern it. Until
    Ozagia has a separate authenticated policy-administration workflow, this
    code-owned policy is intentionally immutable from repository settings.
    """
    ref = R.ref(value, "policy_ref")
    if ref != TRUSTED_SETTINGS_POLICY_REF:
        raise OutcomeValidationError(
            "settings policy_ref must name the trusted operator-approval policy")
    return ref


def _validate_transaction_order(
        events: list[dict[str, Any]], preview: Mapping[str, Any], state: Any) -> None:
    if not events or events[0]["kind"] != EVENT_PREVIEW:
        raise OutcomeValidationError("settings transaction has no leading preview")
    if sum(item["kind"] == EVENT_PREVIEW for item in events) != 1:
        raise OutcomeValidationError("settings transaction has duplicate previews")
    stage: dict[str, str] = {}
    start_count = {EVENT_APPLY_STARTED: 0, EVENT_ROLLBACK_STARTED: 0}
    terminal_count = {EVENT_APPLIED: 0, EVENT_ROLLED_BACK: 0}
    base_fields = {"schema", "transaction_id", "operation", "revision_hash",
                   "preimage_sha256", "proposal_sha256", "artifact_ref",
                   "decision_ref"}
    optional_fields = {
        EVENT_APPLIED: {"after_sha256", "after_exists", "recovered"},
        EVENT_ROLLED_BACK: {"after_sha256", "after_exists", "recovered"},
        EVENT_CONFLICT: {"observed_sha256", "observed_exists"},
        EVENT_APPLY_STARTED: set(),
        EVENT_ROLLBACK_STARTED: set(),
    }
    for item in events[1:]:
        kind, data = item["kind"], item["data"]
        if set(data) - (base_fields | optional_fields[kind]) or not base_fields <= set(data):
            raise OutcomeValidationError("settings operation event fields are invalid")
        if data.get("schema") != SCHEMA:
            raise OutcomeValidationError("settings operation event schema is invalid")
        for name in ("transaction_id", "revision_hash", "preimage_sha256",
                     "proposal_sha256", "artifact_ref"):
            if data.get(name) != preview.get(name):
                raise OutcomeValidationError("settings event differs from its preview")
        operation = data.get("operation")
        decision_ref = R.ref(data.get("decision_ref"), "decision_ref")
        if kind in {EVENT_APPLY_STARTED, EVENT_APPLIED}:
            if operation != "apply":
                raise OutcomeValidationError("settings apply event has wrong operation")
        elif kind in {EVENT_ROLLBACK_STARTED, EVENT_ROLLED_BACK}:
            if operation != "rollback":
                raise OutcomeValidationError("settings rollback event has wrong operation")
        elif kind == EVENT_CONFLICT and operation not in {"apply", "rollback"}:
            raise OutcomeValidationError("settings conflict event has wrong operation")
        if kind in {EVENT_APPLY_STARTED, EVENT_ROLLBACK_STARTED}:
            start_count[kind] += 1
            if start_count[kind] > 1:
                raise OutcomeValidationError("settings operation has duplicate start events")
            stage[operation] = decision_ref
            if operation == "rollback" and not terminal_count[EVENT_APPLIED]:
                raise OutcomeValidationError("settings rollback started before apply completed")
            _validate_start_approval(state, item, preview, operation, decision_ref)
        elif kind == EVENT_APPLIED:
            terminal_count[kind] += 1
            if (terminal_count[kind] > 1 or not start_count[EVENT_APPLY_STARTED]
                    or stage.get("apply") != decision_ref
                    or data.get("after_sha256") != preview["proposal_sha256"]
                    or data.get("after_exists") is not preview["proposal_exists"]):
                raise OutcomeValidationError("settings apply receipt has no matching start or digest")
        elif kind == EVENT_ROLLED_BACK:
            terminal_count[kind] += 1
            if (terminal_count[kind] > 1 or not start_count[EVENT_ROLLBACK_STARTED]
                    or stage.get("rollback") != decision_ref
                    or not terminal_count[EVENT_APPLIED]
                    or data.get("after_sha256") != preview["preimage_sha256"]
                    or data.get("after_exists") is not preview["preimage_exists"]):
                raise OutcomeValidationError("settings rollback receipt has no matching start or digest")
        elif kind == EVENT_CONFLICT:
            if stage.get(operation) != decision_ref:
                raise OutcomeValidationError("settings conflict has no matching operation start")
            R._hash(data.get("observed_sha256"), "observed_sha256")
            if not isinstance(data.get("observed_exists"), bool):
                raise OutcomeValidationError("settings conflict existence is invalid")


def _validate_start_approval(state: Any, event: Mapping[str, Any],
                             preview: Mapping[str, Any], operation: str,
                             decision_ref: str) -> None:
    decision = state.decisions.get(decision_ref)
    if (decision is None or decision.intent_id != event.get("intent_id")
            or decision.seq >= event["seq"]
            or decision.payload.get("decision") != "approved"):
        raise OutcomeValidationError("settings start lacks a prior approved decision")
    gate_id = decision.payload.get("gate_id")
    gate = state.gates.get(gate_id)
    expected_base = (preview["preimage_sha256"] if operation == "apply"
                     else preview["proposal_sha256"])
    target = f"settings:{preview['transaction_id']}:{operation}"
    digest = preview["action_digests"][operation]
    if (gate is None or gate.intent_id != decision.intent_id
            or gate.seq >= event["seq"]
            or gate.payload.get("required") is not True
            or gate.payload.get("target") != target
            or gate.payload.get("revision_hash") != preview["revision_hash"]
            or gate.payload.get("action_digest") != digest
            or gate.payload.get("expected_base") != expected_base
            or gate.payload.get("policy_version") != preview["policy_ref"]
            or decision.payload.get("action_digest") != digest
            or decision.payload.get("expected_base") != expected_base
            or decision.payload.get("policy_version") != preview["policy_ref"]):
        raise OutcomeValidationError("settings start approval does not match its exact gate")
    earlier = [item for item in state.decisions.values()
               if item.intent_id == decision.intent_id
               and item.payload.get("gate_id") == gate_id
               and item.seq < event["seq"]]
    if not earlier or max(earlier, key=lambda item: item.seq).record_id != decision_ref:
        raise OutcomeValidationError("settings start approval was superseded before the operation")

def _transaction_events(store: OutcomeStore, intent: str,
                        tx: str) -> list[dict[str, Any]]:
    state = store.materialize()
    state.intent(intent)
    result = []
    for record in state.records:
        if record.intent_id != intent or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        if not isinstance(payload, Mapping) or payload.get("kind") not in {
                EVENT_PREVIEW, EVENT_APPLY_STARTED, EVENT_APPLIED,
                EVENT_ROLLBACK_STARTED, EVENT_ROLLED_BACK, EVENT_CONFLICT}:
            continue
        data = payload.get("data")
        if (isinstance(data, Mapping) and data.get("schema") == SCHEMA
                and data.get("transaction_id") == tx):
            result.append({"kind": payload["kind"], "data": dict(data),
                           "record_id": record.record_id, "seq": record.seq,
                           "intent_id": record.intent_id,
                           "timestamp": record.timestamp})
    return result


def _settings_terminal(
        events: list[dict[str, Any]]) -> tuple[dict[str, Any], int] | None:
    """Return the last safely resolved event, excluding started rollbacks."""
    rollback_started = any(item["kind"] == EVENT_ROLLBACK_STARTED
                           for item in events)
    rollbacks = [item for item in events if item["kind"] == EVENT_ROLLED_BACK]
    if rollbacks:
        item = rollbacks[-1]
        return item, item["timestamp"]
    if rollback_started:
        return None
    applied = [item for item in events if item["kind"] == EVENT_APPLIED]
    if applied:
        item = applied[-1]
        return item, item["timestamp"]
    return None


def _rollback_remains_eligible(
        store: OutcomeStore, intent: str, tx: str,
        preview: Mapping[str, Any], *, now_ms: int) -> bool:
    """Keep the artifact while a rollback gate is pending or approved."""
    state = store.materialize()
    current = state.intent(intent)
    if current.revision_hash != preview["revision_hash"]:
        return False
    target = f"settings:{tx}:rollback"
    action = preview["action_digests"]["rollback"]
    expected_base = preview["proposal_sha256"]
    for gate_id, reserved in state.gates.items():
        gate = reserved.payload
        if (reserved.intent_id != intent or gate.get("target") != target
                or gate.get("required") is not True
                or gate.get("revision_hash") != preview["revision_hash"]
                or gate.get("action_digest") != action
                or gate.get("expected_base") != expected_base
                or gate.get("policy_version") != preview["policy_ref"]):
            continue
        decisions = [item for item in state.decisions.values()
                     if item.intent_id == intent
                     and item.payload.get("gate_id") == gate_id]
        latest = max(decisions, key=lambda item: item.seq, default=None)
        if latest is None:
            # A required rollback approval may still be recorded during its
            # retention window, so its preimage must remain available.
            return True
        decision = latest.payload
        if (decision.get("decision") == "approved"
                and decision.get("action_digest") == action
                and decision.get("target") == target
                and decision.get("expected_base") == expected_base
                and decision.get("policy_version") == preview["policy_ref"]):
            expiry = gate.get("expires_at")
            if expiry is None or expiry > now_ms:
                return True
    return False


def _artifact_cleanup_events(
        store: OutcomeStore, intent: str, tx: str) -> dict[str, Any]:
    """Load and strictly validate cleanup markers from canonical replay."""
    state = store.materialize()
    state.intent(intent)
    markers: list[dict[str, Any]] = []
    for record in state.records:
        if record.intent_id != intent or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        if not isinstance(payload, Mapping) or payload.get("kind") not in {
                EVENT_ARTIFACT_CLEANUP_STARTED,
                EVENT_ARTIFACT_CLEANUP_COMPLETED}:
            continue
        data = payload.get("data")
        if (not isinstance(data, Mapping) or data.get("schema") != RETENTION_SCHEMA
                or data.get("transaction_id") != tx):
            continue
        markers.append({"kind": payload["kind"], "data": dict(data),
                        "record_id": record.record_id, "seq": record.seq,
                        "timestamp": record.timestamp,
                        "idempotency_key": record.idempotency_key})
    starts = [item for item in markers
              if item["kind"] == EVENT_ARTIFACT_CLEANUP_STARTED]
    completes = [item for item in markers
                 if item["kind"] == EVENT_ARTIFACT_CLEANUP_COMPLETED]
    if len(starts) > 1 or len(completes) > 1:
        raise OutcomeValidationError("settings artifact cleanup has duplicate markers")
    if not starts:
        if completes:
            raise OutcomeValidationError("settings cleanup completed without starting")
        return {"start": None, "completed": None}
    start = starts[0]
    data = start["data"]
    expected = {"schema", "transaction_id", "intent_id", "artifact_ref",
                "resolution_ref", "retention_ms", "eligible_at_ms"}
    if (set(data) != expected or data.get("intent_id") != intent
            or start["idempotency_key"] !=
            f"settings:{tx}:artifact-cleanup-started"):
        raise OutcomeValidationError("settings cleanup start marker is invalid")
    retention = R.integer(data.get("retention_ms"), "retention_ms", minimum=1)
    if retention > 10 * 365 * 24 * 60 * 60 * 1000:
        raise OutcomeValidationError("settings cleanup retention is out of bounds")
    eligible = R.timestamp(data.get("eligible_at_ms"), "eligible_at_ms")
    resolution = R.ref(data.get("resolution_ref"), "resolution_ref")
    artifact_ref = data.get("artifact_ref")
    path = _artifact_path(store, artifact_ref)
    del path  # Structural path validation is sufficient for replay validation.
    transaction_events = _transaction_events(store, intent, tx)
    preview = next((item["data"] for item in transaction_events
                    if item["kind"] == EVENT_PREVIEW), None)
    terminal = _settings_terminal(transaction_events)
    if (preview is None or preview.get("artifact_ref") != artifact_ref
            or terminal is None or terminal[0]["record_id"] != resolution
            or eligible != terminal[1] + retention
            or start["timestamp"] < eligible):
        raise OutcomeValidationError(
            "settings cleanup marker is not backed by expired terminal retention")
    complete = completes[0] if completes else None
    if complete is not None:
        if (complete["data"] != data
                or complete["seq"] <= start["seq"]
                or complete["idempotency_key"] !=
                f"settings:{tx}:artifact-cleanup-completed"):
            raise OutcomeValidationError(
                "settings cleanup completion does not match its start")
    return {"start": start, "completed": complete}


def _append_operation_event(store: OutcomeStore, intent: str, tx: str,
                            kind: str, preview: Mapping[str, Any], *,
                            actor: str | None = None, **extra: Any) -> dict[str, Any]:
    data = {
        "schema": SCHEMA,
        "transaction_id": tx,
        "operation": "rollback" if "rollback" in kind or kind == EVENT_ROLLED_BACK else "apply",
        "revision_hash": preview["revision_hash"],
        "preimage_sha256": preview["preimage_sha256"],
        "proposal_sha256": preview["proposal_sha256"],
        "artifact_ref": preview["artifact_ref"],
        "decision_ref": preview["decision_ref"],
        **extra,
    }
    expected_revision = (preview["revision_hash"]
                         if kind in {EVENT_APPLY_STARTED, EVENT_ROLLBACK_STARTED}
                         else None)
    key_suffix = C.content_hash(data) if kind == EVENT_CONFLICT else kind
    return store.append_event(
        intent, kind, data, expected_revision_hash=expected_revision,
        actor=actor, idempotency_key=f"settings:{tx}:{key_suffix}")


def _artifact_path(store: OutcomeStore, artifact_ref: str) -> Path:
    if (not isinstance(artifact_ref, str) or not artifact_ref.startswith("settings/")
            or "/" in artifact_ref[len("settings/"):]
            or not artifact_ref.endswith(".json")):
        raise OutcomeValidationError("settings artifact reference is invalid")
    state_root = store.directory.resolve()
    directory = store.directory / "settings"
    if directory.is_symlink():
        raise OutcomeValidationError("settings artifact directory must not be a symlink")
    path = directory / artifact_ref[len("settings/"):]
    if not path.resolve(strict=False).is_relative_to(state_root):
        raise OutcomeValidationError("settings artifact path escapes the outcome state")
    return path


def _write_artifact(store: OutcomeStore, artifact_ref: str,
                    artifact: Mapping[str, Any]) -> None:
    path = _artifact_path(store, artifact_ref)
    state_root = store.directory.resolve()
    if path.parent.is_symlink():
        raise OutcomeValidationError("settings artifact directory must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.parent.resolve().is_relative_to(state_root):
        raise OutcomeValidationError("settings artifact directory escapes the outcome state")
    os.chmod(path.parent, 0o700)
    if path.is_symlink():
        raise OutcomeValidationError("settings artifact path must not be a symlink")
    encoded = json.dumps(artifact, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_ARTIFACT_BYTES:
        raise OutcomeValidationError("settings transaction artifact is too large")
    if path.exists():
        existing = _read_artifact(path)
        if existing != dict(artifact):
            raise OutcomeConflictError("settings artifact already exists with different content")
        return
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.",
                                               suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _load_artifact(store: OutcomeStore, artifact_ref: str) -> dict[str, Any]:
    path = _artifact_path(store, artifact_ref)
    try:
        if path.is_symlink():
            raise OutcomeValidationError("settings artifact must not be a symlink")
        stat = path.stat()
        if stat.st_mode & 0o077:
            raise OutcomeValidationError("settings artifact permissions are too broad")
        value = _read_artifact(path)
    except OSError as exc:
        raise OutcomeNotFoundError(f"settings artifact is unavailable: {exc}") from None
    if value.get("schema") != SCHEMA or value.get("transaction_id") != path.stem:
        raise OutcomeValidationError("settings artifact identity is invalid")
    try:
        preimage = base64.b64decode(value["preimage_b64"], validate=True)
    except (KeyError, ValueError):
        raise OutcomeValidationError("settings artifact preimage is invalid") from None
    if hashlib.sha256(preimage).hexdigest() != value.get("preimage_sha256"):
        raise OutcomeValidationError("settings artifact preimage digest is invalid")
    if not isinstance(value.get("preimage_exists"), bool):
        raise OutcomeValidationError("settings artifact preimage existence is invalid")
    if not value["preimage_exists"] and preimage:
        raise OutcomeValidationError("absent settings preimage contains bytes")
    if _values_hash(value.get("values")) != value.get("proposal_values_sha256"):
        raise OutcomeValidationError("settings artifact values digest is invalid")
    preimage_text = preimage.decode("utf-8")
    rendered = S._prepare_values(store.root, value["values"], "repo",
                                 old_text=preimage_text)
    if hashlib.sha256(rendered["new_text"].encode()).hexdigest() != value.get("proposal_sha256"):
        raise OutcomeValidationError("settings artifact proposal digest is invalid")
    if value.get("proposal_exists") != (value["preimage_exists"] or rendered["changed"]):
        raise OutcomeValidationError("settings artifact proposal existence is invalid")
    return value


def _read_artifact(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_ARTIFACT_BYTES:
        raise OutcomeValidationError("settings transaction artifact is too large")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise OutcomeValidationError("settings transaction artifact is invalid")
    return value


def _settings_state(store: OutcomeStore) -> tuple[str, bool]:
    path = S.repo_config_path(store.root)
    exists = path.is_file()
    return hashlib.sha256(path.read_bytes() if exists else b"").hexdigest(), exists


def _settings_digest(store: OutcomeStore) -> str:
    return _settings_state(store)[0]


def _values_hash(values: Any) -> str:
    """Hash validated registry values with deterministic finite-float JSON."""
    try:
        encoded = json.dumps(values, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise OutcomeValidationError("settings values are not finite JSON values") from None
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


@contextmanager
def _artifact_transaction_lock(store: OutcomeStore, transaction_id: str):
    """Serialize rollback and retention cleanup for one artifact lifecycle."""
    artifact = _artifact_path(store, f"settings/{transaction_id}.json")
    directory = artifact.parent
    if directory.is_symlink():
        raise OutcomeValidationError(
            "settings artifact directory must not be a symlink")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    state_root = store.directory.resolve()
    if not directory.resolve().is_relative_to(state_root):
        raise OutcomeValidationError(
            "settings artifact directory escapes the outcome state")
    os.chmod(directory, 0o700)
    lock_path = directory / f".{transaction_id}.lifecycle.lock"
    if lock_path.is_symlink():
        raise OutcomeValidationError("settings lifecycle lock must not be a symlink")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "r+b", closefd=False) as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                if not handle.read(1):
                    handle.seek(0)
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


__all__ = ["SCHEMA", "TRUSTED_SETTINGS_POLICY_REF", "apply_settings", "create_settings_gate",
           "DEFAULT_ARTIFACT_RETENTION_MS", "cleanup_settings_artifact",
           "preview_settings", "rollback_settings"]
