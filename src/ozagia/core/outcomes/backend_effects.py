"""Durable fencing for project-backend effects.

This module intentionally stops at the effect-intent boundary.  A backend
adapter must not be called until :func:`prepare_backend_effect` has returned;
if the process dies after that point the journal records an unresolved effect
which must be reconciled explicitly.  There is no generic external write
adapter here because the outcome journal cannot make a remote call atomic.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any, Mapping

from ozagia.core import contracts as C

from . import records as R
from .effects import EffectUncertainError, effect_records
from .errors import (OutcomeConflictError, OutcomeNotFoundError,
                     OutcomeStaleError, OutcomeTransitionError,
                     OutcomeValidationError)
from .store import OutcomeStore


@dataclass(frozen=True)
class BackendEffectRequest:
    """A proposed external write bound to the current attempt and mapping."""

    intent_id: str
    attempt_id: str
    mapping_id: str
    backend_ref: str
    mapping_revision: int
    request: Mapping[str, Any]
    effect_key: str
    link_id: str
    lease_generation: int | str | None = None
    idempotency_key: str | None = None


def prepare_backend_effect(store: OutcomeStore,
                           request: BackendEffectRequest, *,
                           actor: str | None = None,
                           now_ms: int | None = None) -> dict[str, Any]:
    """Durably fence a backend write before an adapter is invoked.

    The mapping reference, mapping revision, intent revision and attempt lease
    are checked again inside ``record_effect`` while appending the intent.  This
    function does not perform any external I/O and does not imply backend
    authorization or capability; it only creates the durable pre-effect
    receipt.
    """
    if not isinstance(request, BackendEffectRequest):
        raise OutcomeValidationError("request must be a BackendEffectRequest")
    intent_id = R.identifier(request.intent_id, "intent_id")
    attempt_id = R.identifier(request.attempt_id, "attempt_id")
    mapping_id = R.identifier(request.mapping_id, "mapping_id")
    backend_ref = R.ref(request.backend_ref, "backend_ref")
    assert backend_ref is not None
    mapping_revision = R.integer(request.mapping_revision, "mapping_revision",
                                 minimum=1)
    effect_key = R.text(request.effect_key, "effect_key", limit=R.MAX_REF)
    assert effect_key is not None
    link_id = R.identifier(request.link_id, "link_id")
    state = store.materialize()
    attempt = state.attempts.get(attempt_id)
    work = (state.work.get(attempt.work_id) if attempt is not None else None)
    if work is None or attempt is None or work.project_link_id is None or attempt.project_link_id != work.project_link_id or link_id != work.project_link_id:
        raise OutcomeStaleError("backend effect link does not match the work's pinned project link")
    getuid = getattr(os, "getuid", None)
    if not callable(getuid):
        raise OutcomeValidationError("local project scope requires an OS UID backend")
    principal = f"local-user:{getuid()}"
    lease = (None if request.lease_generation is None else
             R.lease_generation(request.lease_generation))
    payload = R.canonical_payload(request.request, "request")
    request_digest = C.content_hash({"schema": "ozagia.backend-effect.v1",
                                     "mapping_id": mapping_id,
                                     "backend_ref": backend_ref,
                                     "mapping_revision": mapping_revision,
                                     "link_id": link_id,
                                     "request": payload})
    state = store.materialize()
    intent = state.intent(intent_id)
    attempt = state.attempts.get(attempt_id)
    if attempt is None or attempt.intent_id != intent_id:
        raise OutcomeNotFoundError(f"attempt {attempt_id!r} does not exist")
    if attempt.state != "running":
        raise OutcomeTransitionError("only a running attempt can prepare an effect")
    if attempt.revision_hash != intent.revision_hash:
        raise OutcomeStaleError("the attempt is bound to an old intent revision")
    if lease is not None and lease != attempt.lease_generation:
        raise OutcomeStaleError("the effect lease generation does not match the attempt")
    from .portable_checkpoint import remote_fence_pending
    if remote_fence_pending(state, intent_id, attempt_id):
        raise OutcomeTransitionError(
            "SSH effects are blocked until the pending remote fence is recorded and handed off")
    mapping = state.backend_mappings.get(mapping_id)
    if mapping is None or mapping.intent_id != intent_id:
        raise OutcomeNotFoundError(f"backend mapping {mapping_id!r} does not exist")
    if mapping.payload.get("backend_ref") != backend_ref:
        raise OutcomeConflictError("backend_ref does not match the mapping")
    if mapping.payload.get("mapping_revision") != mapping_revision:
        raise OutcomeStaleError("the backend mapping revision is no longer current")
    link = state.project_links.get(link_id)
    scope = state.project_scopes.get(link_id)
    if link is None or link.intent_id != intent_id or link.payload.get("project_id") != mapping.payload.get("project_id"):
        raise OutcomeStaleError("the selected project link is no longer active for this mapping")
    if scope is None or scope.payload.get("principal") != principal or "write" not in scope.payload.get("capabilities", ()):
        raise OutcomeStaleError("the selected project link has no active local write scope")
    existing = effect_records(store, intent_id, effect_key)
    if existing:
        latest = existing[-1]
        receipt = latest.get("observed_receipt", {})
        if receipt.get("request_digest") != request_digest:
            raise OutcomeConflictError("effect key is already used by another request")
        if latest.get("state") in ("intended", "uncertain"):
            raise EffectUncertainError(
                "backend effect is unresolved; reconcile it before retrying")
        return {"intent_id": intent_id, "attempt_id": attempt_id,
                "effect_key": effect_key, "state": latest["state"],
                "effect_ref": latest["record_id"], "duplicate": True,
                "fence": receipt.get("fence")}
    receipt = {
        "effect_kind": "project_backend",
        "backend_ref": backend_ref,
        "mapping_id": mapping_id,
        "mapping_revision": mapping_revision,
        "link_id": link_id,
        "scope_ref": scope.payload["scope_ref"],
        "scope_epoch": scope.payload["epoch"],
        "request_digest": request_digest,
        "fence": f"{intent.revision_hash}:{attempt.lease_generation}:{mapping_revision}",
    }
    result = store.record_effect(
        intent_id, attempt_id, effect_key, state_name="intended",
        target=backend_ref, expected_base=mapping.payload.get("backend_revision"),
        observed_receipt=receipt, lease_generation=attempt.lease_generation,
        backend_mapping_id=mapping_id,
        backend_link_id=link_id,
        backend_scope_ref=scope.payload["scope_ref"],
        backend_scope_epoch=scope.payload["epoch"],
        backend_principal=principal,
        expected_backend_mapping_revision=mapping_revision,
        backend_request_digest=request_digest,
        revision_hash=attempt.revision_hash, detail="backend effect intended; adapter call may begin",
        actor=actor,
        idempotency_key=(request.idempotency_key or
                         f"backend-effect-{request_digest[:40]}"),
        now_ms=now_ms)
    if result["duplicate"] and result["state"] in ("intended", "uncertain"):
        raise EffectUncertainError(
            "backend effect is unresolved; reconcile it before retrying")
    return {"intent_id": intent_id, "attempt_id": attempt_id,
            "effect_key": effect_key, "state": "intended",
            "effect_ref": result["effect_ref"], "duplicate": result["duplicate"],
            "fence": receipt["fence"], "record": result["record"]}


__all__ = ["BackendEffectRequest", "prepare_backend_effect"]


def reconcile_backend_effect(store: OutcomeStore, intent_id: str,
                             attempt_id: str, effect_key: str,
                             resolution: str, *,
                             observed_backend_ref: Any = None,
                             observed_backend_revision: Any = None,
                             note: Any = None, actor: str | None = None,
                             now_ms: int | None = None) -> dict[str, Any]:
    """Resolve a backend intent using an operator/provider observation.

    Reconciliation appends only a journal receipt and uses the exact mapping
    reference and base captured before the external call. The store prevents
    unlink, scope revocation and mapping updates while an affected effect is
    unresolved, so current writers cannot invalidate that receipt boundary.
    An ``applied`` resolution is accepted only when both the backend reference
    and revision match the captured values.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    attempt_value = R.identifier(attempt_id, "attempt_id")
    key_value = R.text(effect_key, "effect_key", limit=R.MAX_REF)
    assert key_value is not None
    if resolution not in ("applied", "failed"):
        raise OutcomeValidationError("resolution must be 'applied' or 'failed'")
    observed_ref = (None if observed_backend_ref is None else
                    R.ref(observed_backend_ref, "observed_backend_ref"))
    observed_revision = (None if observed_backend_revision is None else
                         R.ref(observed_backend_revision,
                               "observed_backend_revision"))
    note_value = R.detail_text(note, "note")
    all_records = effect_records(store, intent_value, key_value)
    if all_records and all_records[-1].get("attempt_id") != attempt_value:
        raise OutcomeConflictError("the backend effect belongs to another attempt")
    status = next((item for item in all_records
                   if item.get("state") in ("intended", "uncertain")), None)
    if status is None:
        latest = all_records
        if latest and latest[-1].get("state") == "reconciled":
            latest_resolution = ((latest[-1].get("observed_receipt") or {})
                                 .get("resolution"))
            if latest_resolution != resolution:
                raise OutcomeConflictError(
                    "the backend effect already has the opposite resolution")
            return {"duplicate": True, "record": latest[-1],
                    "state": "reconciled", "resolution": resolution,
                    "verification": "caller_reported_unverified"}
        raise OutcomeNotFoundError("no unresolved backend effect exists")
    payload = status
    if payload.get("attempt_id") != attempt_value:
        raise OutcomeConflictError("the backend effect belongs to another attempt")
    receipt = payload.get("observed_receipt") or {}
    if receipt.get("effect_kind") != "project_backend":
        raise OutcomeConflictError("effect key does not identify a backend effect")
    expected_ref = receipt.get("backend_ref")
    expected_revision = payload.get("expected_base")
    if resolution == "applied" and (observed_ref != expected_ref or
                                     observed_revision != expected_revision):
        raise OutcomeStaleError(
            "applied reconciliation must match the intended backend reference and revision")
    state = store.materialize()
    attempt = state.attempts.get(attempt_value)
    if attempt is None or attempt.intent_id != intent_value:
        raise OutcomeNotFoundError(f"attempt {attempt_value!r} does not exist")
    result = store.record_effect(
        intent_value, attempt_value, key_value, state_name="reconciled",
        target=payload.get("target"), expected_base=expected_revision,
        observed_receipt={**receipt, "resolution": resolution,
                          "observed_backend_ref": observed_ref,
                          "observed_backend_revision": observed_revision,
                          "verification": "caller_reported_unverified",
                          "note": note_value},
        lease_generation=payload.get("lease_generation"),
        revision_hash=payload.get("revision_hash"), detail=
        f"backend effect reconciled as {resolution}", actor=actor,
        backend_reconcile_resolution=resolution,
        backend_reconcile_attempt_id=attempt_value,
        idempotency_key=f"backend-reconcile-{key_value}-{resolution}",
        now_ms=now_ms)
    return {"intent_id": intent_value, "attempt_id": attempt_value,
            "effect_key": key_value, "state": "reconciled",
            "resolution": resolution, "duplicate": result["duplicate"],
            "verification": "caller_reported_unverified",
            "record": result["record"]}


__all__.append("reconcile_backend_effect")
