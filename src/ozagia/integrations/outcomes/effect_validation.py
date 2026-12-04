"""Shared deterministic validation for journaled Python effects."""
from __future__ import annotations

import hashlib

from ozagia.core import evidence_store
from ozagia.core.outcomes import records
from ozagia.core.outcomes.effects import recorded_effect_result
from ozagia.core.outcomes.errors import (
    OutcomeNotFoundError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.validation import validate_effect


def validate_python_effect(
    store: OutcomeStore, intent_id: str, effect_key: str, *,
    idempotency_key: str, actor: str,
):
    """Validate one applied journaled effect with Ozagia's fixed checks.

    The supplied key is namespaced by actor and effect identity, and the
    original observation time is recovered from persisted validation evidence
    on retries. No caller-selected command or external execution is involved.
    """
    intent_id = records.identifier(intent_id, "intent_id")
    effect_key = records.text(
        effect_key, "effect_key", limit=records.MAX_REF)
    if effect_key is None:
        raise OutcomeValidationError("effect_key is required")
    client_key = records.idempotency_key(idempotency_key)
    actor = records.text(actor, "actor", limit=records.MAX_REF)
    if actor is None:
        raise OutcomeValidationError("actor is required")

    effect = recorded_effect_result(store, intent_id, effect_key)
    if effect is None:
        raise OutcomeNotFoundError("applied effect receipt was not found")
    if not effect.applied:
        raise OutcomeTransitionError(
            "validation requires an applied or reconciled-applied effect")

    validation_key = f"{actor}-validation-" + hashlib.sha256(
        f"{intent_id}\0{effect_key}\0{client_key}".encode("utf-8")
    ).hexdigest()[:40]
    evidence = evidence_store.read_store(
        store.root, kind="validation", limit=evidence_store.MAX_RECORDS)
    observed_at = None
    for record in reversed(evidence.get("records", [])):
        if record.get("idempotency_key") == validation_key:
            observed_at = records.timestamp(
                record.get("observed_at"), "stored observed_at")
            break
    if observed_at is None:
        observed_at = records.timestamp(store._now(None), "server time")
    return validate_effect(
        store, effect, actor=actor, idempotency_key=validation_key,
        observed_at=observed_at, require_current_revision=True)
