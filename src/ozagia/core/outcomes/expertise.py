"""Versioned, locally authored expertise bound to outcomes attempts.

Definitions and scope actions are facts in the canonical outcomes journal.
This module makes no model or network calls. Attempt pins are resolved and
validated as part of ``start_attempt`` while the journal writer lock is held.
"""
from __future__ import annotations

import hashlib
from typing import Any, Mapping

from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from .store import OutcomeStore

EXPERTISE_SCHEMA = "ozagia.outcomes.expertise.v1"
ACTION_SCHEMA = "ozagia.outcomes.expertise_action.v1"
DEFINED = "expertise.defined"
ACTIVATED = "expertise.activated"
REVOKED = "expertise.revoked"
MAX_CONTENT_CHARS = 8_000


def define_expertise(
    store: OutcomeStore,
    intent_id: str,
    expertise_id: str,
    version: int,
    content: str,
    *,
    scope_ref: str,
    provenance_refs: Any = (),
    applicability: Mapping[str, Any] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Append an immutable manual expertise version to the intent journal."""
    intent = R.identifier(intent_id, "intent_id")
    identifier = R.identifier(expertise_id, "expertise_id")
    version_value = R.integer(version, "version", minimum=1)
    text = R.multiline_text(content, "content", limit=MAX_CONTENT_CHARS)
    scope = R.identifier(scope_ref, "scope_ref")
    refs = R.ref_list(provenance_refs, "provenance_refs")
    if applicability is None:
        applicability = {}
    if not isinstance(applicability, Mapping):
        raise OutcomeValidationError("applicability must be an object")
    normalized_applicability = R.canonical_payload(
        dict(applicability), "applicability")
    _required_expertise(normalized_applicability)
    state = store.materialize()
    current = state.intent(intent)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    data = {
        "schema": EXPERTISE_SCHEMA,
        "revision_hash": current.revision_hash,
        "expertise_id": identifier,
        "version": version_value,
        "scope_ref": scope,
        "content": text,
        "content_sha256": digest,
        "provenance_refs": refs,
        "applicability": normalized_applicability,
    }
    existing = _definition(state, intent, identifier, version_value)
    if existing is not None:
        if existing.payload != data:
            raise OutcomeConflictError(
                "expertise version already exists with different content")
        return _existing_event_result(state, intent, existing.record_id)
    else:
        latest = max((item.payload["version"] for item in _definitions(state, intent, identifier)),
                     default=0)
        if version_value != latest + 1:
            raise OutcomeStaleError(
                "expertise versions must be appended in sequence")
    return store.append_event(
        intent, DEFINED, data, expected_revision_hash=current.revision_hash,
        actor=actor,
        idempotency_key=(
            f"expertise:{_idempotency_identity(intent, identifier)}:"
            f"v{version_value}:defined"))


def activate_expertise(
    store: OutcomeStore,
    intent_id: str,
    expertise_id: str,
    version: int,
    *,
    scope_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Activate one exact version for the current intent revision and scope."""
    return _change_activation(
        store, intent_id, expertise_id, version, scope_ref=scope_ref,
        action="activate", actor=actor)


def revoke_expertise(
    store: OutcomeStore,
    intent_id: str,
    expertise_id: str,
    version: int,
    *,
    scope_ref: str,
    actor: str | None = None,
) -> dict[str, Any]:
    """Revoke an exact version for the current revision and scope."""
    return _change_activation(
        store, intent_id, expertise_id, version, scope_ref=scope_ref,
        action="revoke", actor=actor)


def project_expertise(store: OutcomeStore, intent_id: str) -> list[dict[str, Any]]:
    """Return the current revision's expertise definitions and activation state."""
    intent = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    current = state.intent(intent)
    activations = _activation_map(state, intent)
    result = []
    for definition in _definitions(state, intent):
        key = (definition.payload["expertise_id"], definition.payload["version"])
        activation = activations.get(key)
        active = bool(activation and activation.payload["action"] == "activate"
                      and activation.payload["revision_hash"] == current.revision_hash)
        result.append({**definition.payload,
                       "definition_ref": definition.record_id,
                       "active": active,
                       "activation_ref": activation.record_id if active else None})
    return result


def check_expertise_readiness(
        store: OutcomeStore, intent_id: str, work_id: str,
        expertise_ids: Any) -> dict[str, Any]:
    """Report missing/inactive expertise and resolve active dependency closure.

    Dependencies are declared as ``applicability.requires_expertise`` IDs.
    This is a read-only projection; attempt start repeats resolution under the
    journal writer lock and pins the exact closure.
    """
    roots = R.ref_list(expertise_ids, "expertise_ids")
    if not roots:
        raise OutcomeValidationError("expertise_ids must be nonempty")
    return _readiness_from_state(
        store.materialize(), intent_id, work_id, roots)


def _readiness_from_state(state: Any, intent_id: str, work_id: str,
                          expertise_ids: Any) -> dict[str, Any]:
    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    roots = R.ref_list(expertise_ids, "expertise_ids")
    if len(roots) != len(set(roots)):
        raise OutcomeValidationError("expertise_ids must be unique")
    intent = state.intent(intent_value)
    work = state.work.get(work_value)
    if work is None or work.intent_id != intent_value:
        raise OutcomeNotFoundError("work item does not exist")
    allowed_scopes = {intent_value}
    if work.project_ref:
        allowed_scopes.add(work.project_ref)
    active = _activation_map(state, intent_value)
    pins: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    visited: set[str] = set()
    visiting: list[str] = []

    def resolve(identifier: str, required_by: str | None = None) -> None:
        if identifier in visiting:
            cycle = visiting[visiting.index(identifier):] + [identifier]
            gaps.append({"code": "dependency_cycle", "expertise_id": identifier,
                         "required_by": required_by, "cycle": cycle})
            return
        if identifier in visited:
            return
        definitions = _definitions(state, intent_value, identifier)
        if not definitions:
            gaps.append({"code": "not_defined", "expertise_id": identifier,
                         "required_by": required_by})
            visited.add(identifier)
            return
        definition = definitions[-1]
        version = definition.payload["version"]
        scope = definition.payload["scope_ref"]
        if scope not in allowed_scopes:
            gaps.append({"code": "out_of_scope", "expertise_id": identifier,
                         "required_by": required_by, "scope_ref": scope})
            visited.add(identifier)
            return
        activation = active.get((identifier, version))
        is_active = bool(
            activation and activation.payload.get("action") == "activate"
            and activation.payload.get("revision_hash") == intent.revision_hash)
        if not is_active:
            gaps.append({"code": "inactive", "expertise_id": identifier,
                         "required_by": required_by, "version": version})
        visiting.append(identifier)
        dependencies = _required_expertise(definition.payload.get("applicability"))
        for dependency in dependencies:
            resolve(dependency, identifier)
        visiting.pop()
        visited.add(identifier)
        if is_active:
            pins.append({
                "expertise_id": identifier,
                "version": version,
                "scope_ref": scope,
                "content_sha256": definition.payload["content_sha256"],
                "definition_ref": definition.record_id,
                "activation_ref": activation.record_id,
            })

    for root in roots:
        resolve(root)
    # A later root may already have been visited as another root's dependency.
    # Deduplicate gap rows and pins while preserving deterministic traversal.
    unique_gaps = list({
        (row["code"], row["expertise_id"], row.get("required_by"),
         tuple(row.get("cycle", ()))): row for row in gaps
    }.values())
    return {
        "schema": "ozagia.outcomes.expertise_readiness.v1",
        "intent_id": intent_value,
        "work_id": work_value,
        "revision_hash": intent.revision_hash,
        "requested_expertise_ids": roots,
        "ready": not unique_gaps,
        "resolved_pins": pins,
        "gaps": unique_gaps,
    }


def resolve_attempt_pins(state: Any, intent_id: str, work_id: str,
                         expertise_ids: Any) -> list[dict[str, Any]]:
    """Resolve requested IDs to exact active versions while holding the writer lock."""
    readiness = _readiness_from_state(
        state, intent_id, work_id, expertise_ids)
    if readiness["gaps"]:
        gap = readiness["gaps"][0]
        expertise_id = gap["expertise_id"]
        if gap["code"] == "not_defined":
            raise OutcomeNotFoundError(
                f"required expertise {expertise_id!r} is not defined")
        if gap["code"] == "dependency_cycle":
            raise OutcomeValidationError(
                f"expertise dependency cycle: {' -> '.join(gap['cycle'])}")
        if gap["code"] == "out_of_scope":
            raise OutcomeStaleError(
                f"expertise {expertise_id!r} is outside this work item's scope")
        raise OutcomeStaleError(f"expertise {expertise_id!r} is not active")
    return readiness["resolved_pins"]


def validate_attempt_pins(state: Any, record: Any, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Replay-check the pinned versions against active journal facts at this sequence."""
    requested = payload.get("expertise_pins", [])
    if not isinstance(requested, list):
        raise OutcomeValidationError("expertise_pins must be an array")
    attempt = state.attempts.get(payload.get("attempt_id"))
    work_id = payload.get("work_id")
    # Temporarily validate directly from prior facts; state has not yet applied
    # the current attempt-start record.
    intent_id = record.intent_id
    expected = []
    allowed_scopes = {intent_id}
    work = state.work.get(work_id)
    if work and work.project_ref:
        allowed_scopes.add(work.project_ref)
    activations = _activation_map(state, intent_id)
    seen: set[str] = set()
    for pin in requested:
        if not isinstance(pin, Mapping) or set(pin) != {
                "expertise_id", "version", "scope_ref", "content_sha256",
                "definition_ref", "activation_ref"}:
            raise OutcomeValidationError("expertise attempt pin is invalid")
        expertise_id = R.identifier(pin.get("expertise_id"), "expertise_id")
        version = R.integer(pin.get("version"), "version", minimum=1)
        if expertise_id in seen:
            raise OutcomeValidationError("expertise attempt pins must be unique")
        seen.add(expertise_id)
        definition = _definition(state, intent_id, expertise_id, version)
        activation = activations.get((expertise_id, version))
        if definition is None or definition.record_id != pin.get("definition_ref"):
            raise OutcomeStaleError("expertise definition pin is stale")
        if (activation is None or activation.payload.get("action") != "activate"
                or activation.payload.get("revision_hash") != payload.get("revision_hash")
                or activation.record_id != pin.get("activation_ref")):
            raise OutcomeStaleError("expertise activation is stale or revoked")
        if (definition.payload["scope_ref"] not in allowed_scopes
                or pin.get("scope_ref") != definition.payload["scope_ref"]):
            raise OutcomeStaleError("expertise pin scope does not match this work")
        if pin.get("content_sha256") != definition.payload["content_sha256"]:
            raise OutcomeStaleError("expertise content digest pin is stale")
        expected.append(dict(pin))
    if attempt is not None and attempt.expertise_pins != expected:
        raise OutcomeStaleError("queued attempt expertise pins changed before start")
    _validate_dependency_closure(state, intent_id, expected)
    return expected


def worker_context(store: OutcomeStore, intent_id: str,
                   attempt_id: str) -> dict[str, Any]:
    """Resolve currently authorized, pinned expertise for a local worker.

    The attempt retains its historical pins after revocation, but context
    delivery is suppressed unless the exact activation is still current. This
    keeps replay/audit history intact while stopping revoked material from
    entering a subsequently prepared worker context.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    attempt_value = R.identifier(attempt_id, "attempt_id")
    state = store.materialize()
    intent = state.intent(intent_value)
    attempt = state.attempts.get(attempt_value)
    if attempt is None or attempt.intent_id != intent_value:
        raise OutcomeNotFoundError("attempt does not exist")
    if attempt.state != "running":
        raise OutcomeStaleError("attempt is not running")
    work = state.work.get(attempt.work_id)
    allowed_scopes = {intent_value}
    if work is not None and work.project_ref:
        allowed_scopes.add(work.project_ref)
    definitions = {record.record_id: record
                   for record in state.expertise_definitions.values()}
    activations = _activation_map(state, intent_value)
    available: list[dict[str, Any]] = []
    if attempt.revision_hash == intent.revision_hash:
        for pin in attempt.expertise_pins:
            definition = definitions.get(pin["definition_ref"])
            activation = activations.get((pin["expertise_id"], pin["version"]))
            if (definition is None or activation is None
                    or activation.record_id != pin["activation_ref"]
                    or activation.payload.get("action") != "activate"
                    or activation.payload.get("revision_hash") != intent.revision_hash
                    or definition.payload.get("scope_ref") not in allowed_scopes
                    or definition.payload.get("scope_ref") != pin["scope_ref"]
                    or definition.payload.get("content_sha256") != pin["content_sha256"]):
                continue
            data = definition.payload
            available.append({
                "expertise_id": pin["expertise_id"],
                "version": pin["version"],
                "scope_ref": pin["scope_ref"],
                "content_sha256": pin["content_sha256"],
                "definition_ref": pin["definition_ref"],
                "activation_ref": pin["activation_ref"],
                "content": data["content"],
                "provenance_refs": list(data["provenance_refs"]),
                "applicability": dict(data["applicability"]),
            })
    return {"attempt_id": attempt_value,
            "revision_hash": attempt.revision_hash,
            "expertise": available}


def apply_journal_event(state: Any, record: Any, kind: str,
                        data: Mapping[str, Any]) -> None:
    """Validate and materialize expertise facts during journal replay."""
    intent = state.intent(record.intent_id)
    if kind == DEFINED:
        expected = {"schema", "revision_hash", "expertise_id", "version", "scope_ref", "content",
                    "content_sha256", "provenance_refs", "applicability"}
        if set(data) != expected or data.get("schema") != EXPERTISE_SCHEMA:
            raise OutcomeValidationError("expertise definition fields are invalid")
        identifier = R.identifier(data.get("expertise_id"), "expertise_id")
        version = R.integer(data.get("version"), "version", minimum=1)
        scope = R.identifier(data.get("scope_ref"), "scope_ref")
        revision_hash = R._hash(data.get("revision_hash"), "revision_hash")
        if revision_hash != intent.revision_hash:
            raise OutcomeStaleError("expertise definition must target the current intent revision")
        content = R.multiline_text(data.get("content"), "content",
                                   limit=MAX_CONTENT_CHARS)
        digest = R._hash(data.get("content_sha256"), "content_sha256")
        if hashlib.sha256(content.encode("utf-8")).hexdigest() != digest:
            raise OutcomeValidationError("expertise content digest is invalid")
        R.ref_list(data.get("provenance_refs"), "provenance_refs")
        applicability = R.canonical_payload(
            data.get("applicability"), "applicability")
        _required_expertise(applicability)
        existing = _definition(state, intent.intent_id, identifier, version)
        if existing is not None:
            raise OutcomeConflictError("expertise version already exists")
        latest = max((item.payload["version"] for item in _definitions(state, intent.intent_id, identifier)), default=0)
        if version != latest + 1:
            raise OutcomeValidationError("expertise versions are not sequential")
        if scope != intent.intent_id and scope not in {
                item.payload.get("project_id") for item in state.project_links.values()
                if item.intent_id == intent.intent_id}:
            # Work may refer to a project without a journal link in lightweight
            # local fixtures; accept only if an existing work item names it.
            if not any(item.intent_id == intent.intent_id and item.project_ref == scope
                       for item in state.work.values()):
                raise OutcomeValidationError("expertise scope is not linked to this intent")
        state.expertise_definitions[(intent.intent_id, identifier, version)] = _reserved(record, data)
        return
    if kind not in {ACTIVATED, REVOKED}:
        raise OutcomeValidationError("unknown expertise event kind")
    expected = {"schema", "expertise_id", "version", "scope_ref", "revision_hash",
                "definition_ref", "reason"}
    if kind == REVOKED:
        expected.add("affected_attempt_ids")
    if set(data) != expected or data.get("schema") != ACTION_SCHEMA:
        raise OutcomeValidationError("expertise action fields are invalid")
    identifier = R.identifier(data.get("expertise_id"), "expertise_id")
    version = R.integer(data.get("version"), "version", minimum=1)
    scope = R.identifier(data.get("scope_ref"), "scope_ref")
    revision_hash = R._hash(data.get("revision_hash"), "revision_hash")
    if revision_hash != intent.revision_hash:
        raise OutcomeStaleError("expertise action must target the current intent revision")
    definition = _definition(state, intent.intent_id, identifier, version)
    if definition is None or definition.record_id != data.get("definition_ref"):
        raise OutcomeNotFoundError("expertise definition reference is invalid")
    if definition.payload["scope_ref"] != scope:
        raise OutcomeStaleError("expertise action scope differs from its definition")
    key = (intent.intent_id, identifier, version)
    current = state.expertise_activation_latest.get(key)
    if kind == ACTIVATED:
        if (current is not None
                and current.payload.get("action") == "activate"
                and current.payload.get("revision_hash") == intent.revision_hash):
            raise OutcomeConflictError("expertise version is already active")
        action = "activate"
    else:
        if current is None or current.payload.get("action") != "activate":
            raise OutcomeStaleError("expertise version is not currently active")
        affected = sorted(
            attempt.attempt_id for attempt in state.attempts.values()
            if attempt.intent_id == intent.intent_id
            and attempt.state == "running"
            and any(pin.get("expertise_id") == identifier
                    and pin.get("version") == version
                    for pin in attempt.expertise_pins))
        declared = R.ref_list(
            data.get("affected_attempt_ids"), "affected_attempt_ids")
        if declared != affected:
            raise OutcomeStaleError(
                "expertise revocation does not match currently affected attempts")
        for attempt_id in affected:
            attempt = state.attempts[attempt_id]
            if _attempt_has_unresolved_effect(state, intent.intent_id, attempt_id):
                raise OutcomeTransitionError(
                    "expertise revocation cannot stop an attempt with an "
                    "unresolved effect; reconcile it first")
            work = state.work.get(attempt.work_id)
            if work is None or work.intent_id != intent.intent_id:
                raise OutcomeIntegrityError(
                    "expertise-pinned attempt has no work item")
            if work.state not in {"queued", "running", "waiting"}:
                raise OutcomeIntegrityError(
                    "expertise-pinned attempt belongs to inactive work")
            work.state = "cancelled"
            work.closed_at = record.timestamp
            work.last_seq = record.seq
            attempt.state = "terminal"
            attempt.outcome = "cancelled"
            attempt.detail = "expertise version revoked"
            attempt.finished_at = record.timestamp
            attempt.finish_record_id = record.record_id
            attempt.evidence_refs = []
            attempt.last_seq = record.seq
        action = "revoke"
    R.detail_text(data.get("reason"), "reason")
    normalized = {**data, "action": action}
    state.expertise_activation_latest[key] = _reserved(record, normalized)


def _required_expertise(applicability: Any) -> list[str]:
    if not isinstance(applicability, Mapping):
        raise OutcomeValidationError("expertise applicability must be an object")
    dependencies = R.ref_list(
        applicability.get("requires_expertise", []),
        "applicability.requires_expertise")
    if len(dependencies) != len(set(dependencies)):
        raise OutcomeValidationError(
            "applicability.requires_expertise must be unique")
    return dependencies


def _validate_dependency_closure(
        state: Any, intent_id: str,
        pins: list[dict[str, Any]]) -> None:
    by_id = {pin["expertise_id"]: pin for pin in pins}
    graph: dict[str, list[str]] = {}
    for identifier, pin in by_id.items():
        definition = _definition(
            state, intent_id, identifier, pin["version"])
        if definition is None:
            raise OutcomeStaleError("expertise dependency definition is stale")
        dependencies = _required_expertise(
            definition.payload.get("applicability"))
        missing = [dependency for dependency in dependencies
                   if dependency not in by_id]
        if missing:
            raise OutcomeStaleError(
                f"attempt expertise pins omit dependencies for {identifier!r}: "
                + ", ".join(missing))
        graph[identifier] = dependencies
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(identifier: str) -> None:
        if identifier in visiting:
            raise OutcomeValidationError(
                "expertise dependency graph contains a cycle")
        if identifier in visited:
            return
        visiting.add(identifier)
        for dependency in graph.get(identifier, []):
            visit(dependency)
        visiting.remove(identifier)
        visited.add(identifier)

    for identifier in graph:
        visit(identifier)


def _change_activation(store: OutcomeStore, intent_id: str, expertise_id: str,
                       version: int, *, scope_ref: str, action: str,
                       actor: str | None) -> dict[str, Any]:
    intent = R.identifier(intent_id, "intent_id")
    identifier = R.identifier(expertise_id, "expertise_id")
    version_value = R.integer(version, "version", minimum=1)
    scope = R.identifier(scope_ref, "scope_ref")
    state = store.materialize()
    current = state.intent(intent)
    definition = _definition(state, intent, identifier, version_value)
    if definition is None:
        raise OutcomeNotFoundError("expertise definition does not exist")
    if definition.payload["scope_ref"] != scope:
        raise OutcomeStaleError("expertise scope differs from its definition")
    event_kind = ACTIVATED if action == "activate" else REVOKED
    data = {"schema": ACTION_SCHEMA, "expertise_id": identifier,
            "version": version_value, "scope_ref": scope,
            "revision_hash": current.revision_hash,
            "definition_ref": definition.record_id, "reason": "operator_action"}
    if action == "revoke":
        data["affected_attempt_ids"] = sorted(
            attempt.attempt_id for attempt in state.attempts.values()
            if attempt.intent_id == intent
            and attempt.state == "running"
            and any(pin.get("expertise_id") == identifier
                    and pin.get("version") == version_value
                    for pin in attempt.expertise_pins))
    latest = _activation_map(state, intent).get((identifier, version_value))
    if (latest is not None and latest.payload.get("action") == action
            and latest.payload.get("revision_hash") == current.revision_hash):
        return _existing_event_result(state, intent, latest.record_id)
    result = store.append_event(
        intent, event_kind, data, expected_revision_hash=current.revision_hash,
        actor=actor,
        idempotency_key=(
            f"expertise:{_idempotency_identity(intent, identifier)}:"
            f"v{version_value}:{action}:"
            f"{current.revision_hash}"))
    if action == "revoke":
        from .worker import signal_attempt_cancel

        for attempt_id in data["affected_attempt_ids"]:
            signal_attempt_cancel(store, attempt_id)
    return result


def _attempt_has_unresolved_effect(state: Any, intent_id: str,
                                   attempt_id: str) -> bool:
    latest: dict[str, Any] = {}
    for record in state.effects.values():
        if (record.intent_id != intent_id
                or record.payload.get("attempt_id") != attempt_id):
            continue
        effect_key = record.payload.get("effect_key")
        if not isinstance(effect_key, str):
            continue
        previous = latest.get(effect_key)
        if previous is None or record.seq > previous.seq:
            latest[effect_key] = record
    return any(record.payload.get("state") in {"intended", "uncertain"}
               for record in latest.values())


def _definitions(state: Any, intent_id: str,
                 expertise_id: str | None = None) -> list[Any]:
    return sorted((item for (owner, identifier, _), item in state.expertise_definitions.items()
                   if owner == intent_id and (expertise_id is None or identifier == expertise_id)),
                  key=lambda item: (item.payload["expertise_id"], item.payload["version"]))


def _definition(state: Any, intent_id: str, expertise_id: str,
                version: int) -> Any | None:
    return state.expertise_definitions.get((intent_id, expertise_id, version))


def _activation_map(state: Any, intent_id: str) -> dict[tuple[str, int], Any]:
    return {(identifier, version): item
            for (owner, identifier, version), item in state.expertise_activation_latest.items()
            if owner == intent_id}


def _reserved(record: Any, payload: Mapping[str, Any]) -> Any:
    from .state import ReservedRecord
    return ReservedRecord(
        record_id=record.record_id, seq=record.seq, timestamp=record.timestamp,
        actor=record.actor, intent_id=record.intent_id, payload=dict(payload))


def _existing_event_result(state: Any, intent_id: str,
                           record_id: str) -> dict[str, Any]:
    """Return the normal append-event receipt for an already recorded fact."""
    record = next((item for item in state.records
                   if item.record_id == record_id), None)
    if record is None:
        raise OutcomeIntegrityError(
            "expertise projection references a missing journal record")
    return {
        "intent_id": intent_id,
        "event_ref": record.record_id,
        "seq": record.seq,
        "cursor": record.seq,
        "duplicate": True,
        "record": record.to_dict(),
    }


def _idempotency_identity(intent_id: str, expertise_id: str) -> str:
    """Compact stable key namespace for an intent-scoped expertise identity."""
    return hashlib.sha256(
        f"{intent_id}\0{expertise_id}".encode("utf-8")).hexdigest()


__all__ = ["activate_expertise", "define_expertise", "project_expertise",
           "revoke_expertise", "resolve_attempt_pins", "validate_attempt_pins",
           "worker_context"]
