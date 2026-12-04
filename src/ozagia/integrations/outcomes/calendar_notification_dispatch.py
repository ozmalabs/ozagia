"""One-shot explicit dispatch for a journal-eligible local advisory."""
from __future__ import annotations

import hashlib
from typing import Any

from ...core.outcomes.calendar_notifications import (
    project_notifications, record_notification_intent,
    record_notification_result,
)
from ...core.outcomes.errors import (
    OutcomeConflictError, OutcomeValidationError,
)
from ...core.outcomes.calendar_events import (
    project_occurrences, project_reevaluations,
    record_occurrence_reevaluation,
)
from ...core.outcomes.store import OutcomeStore
from .local_ntfy import LocalNtfyNotifier, NtfyReceipt, _text


def dispatch_local_notification(store: OutcomeStore, intent_id: str, *,
                                occurrence_id: str, schedule_revision: int,
                                notifier: LocalNtfyNotifier, title: str,
                                message: str, now_ms: int,
                                actor: str | None = None) -> dict[str, Any]:
    """Journal intent then make exactly one local send attempt.

    An unresolved or uncertain intent is never retried: ntfy has no safe
    reconciliation endpoint for determining whether a timed-out publish landed.
    """
    clean_title = _text(title, "title", 256, allow_newlines=False)
    clean_message = _text(message, "message", 4096, allow_newlines=True)
    digest = hashlib.sha256((clean_title + "\0" + clean_message).encode("utf-8")).hexdigest()
    intent = record_notification_intent(
        store, intent_id, occurrence_id=occurrence_id,
        schedule_revision=schedule_revision, topic=notifier.topic,
        content_sha256=digest, now_ms=now_ms, actor=actor)
    try:
        receipt = notifier.send(
            clean_title, clean_message,
            sequence_id=intent["notification_id"])
        if not isinstance(receipt, NtfyReceipt):
            raise TypeError("notifier returned an invalid receipt")
        result = record_notification_result(
            store, intent_id, notification_id=intent["notification_id"],
            state_value="sent", topic=receipt.topic,
            message_id=receipt.message_id, published_at=receipt.published_at,
            actor=actor)
    except Exception:
        try:
            record_notification_result(
                store, intent_id, notification_id=intent["notification_id"],
                state_value="uncertain", topic=notifier.topic,
                message_id=None, published_at=None, actor=actor)
        except Exception:
            pass  # The durable intent itself remains a replay-visible in-doubt claim.
        raise OutcomeConflictError(
            "notification outcome is uncertain; durable intent prevents retry") from None
    return {"status": "sent", "notification_id": intent["notification_id"],
            "intent_ref": intent["event_ref"], "result_ref": result["event_ref"],
            "receipt": {"topic": receipt.topic, "message_id": receipt.message_id,
                        "published_at": receipt.published_at}}


def dispatch_due_local_notification(
        store: OutcomeStore, intent_id: str, *, occurrence_id: str,
        schedule_revision: int, work_id: str,
        notifier: LocalNtfyNotifier, title: str, message: str,
        now_ms: int, actor: str | None = None) -> dict[str, Any]:
    """Hold and notify one due occurrence without entering its work.

    The explicit caller supplies exactly one occurrence and its mapped work.
    A missing reevaluation is recorded as a ``notify`` hold before delivery;
    an existing matching hold can be resumed after a crash. No attempt,
    decision or backend effect is created. The durable notification intent
    keeps retries fail-closed if delivery outcome becomes uncertain.
    """
    occurrence = project_occurrences(store, intent_id).get(occurrence_id)
    if (occurrence is None or occurrence["revision"] != schedule_revision
            or occurrence.get("cancelled")):
        raise OutcomeConflictError("notify schedule is missing, stale or cancelled")
    if occurrence["policy"] != "notify":
        raise OutcomeConflictError("only a notify schedule can use this operation")
    server_now_ms = store._now(None)
    if occurrence["scheduled_at_ms"] > server_now_ms:
        raise OutcomeConflictError("notify schedule is not due at server time")
    if now_ms > server_now_ms:
        raise OutcomeValidationError(
            "notification evaluation timestamp cannot be in the future")

    key = (occurrence_id, schedule_revision)
    existing = project_reevaluations(store, intent_id).get(key)
    if existing is None:
        reevaluation = record_occurrence_reevaluation(
            store, intent_id, occurrence_id=occurrence_id,
            schedule_revision=schedule_revision, policy_outcome="notify",
            work_id=work_id, decision="hold", evaluated_at_ms=now_ms,
            actor=actor, now_ms=now_ms,
        )
    else:
        if (existing["policy_outcome"] != "notify"
                or existing["decision"] != "hold"
                or existing["work_id"] != work_id):
            raise OutcomeConflictError(
                "notify schedule already has a different reevaluation")
        reevaluation = existing

    sent = dispatch_local_notification(
        store, intent_id, occurrence_id=occurrence_id,
        schedule_revision=schedule_revision, notifier=notifier,
        title=title, message=message, now_ms=now_ms, actor=actor,
    )
    notification = project_notifications(store, intent_id).get(
        sent["notification_id"])
    assert notification is not None
    return {
        "status": sent["status"],
        "occurrence_id": occurrence_id,
        "schedule_revision": schedule_revision,
        "decision": "hold",
        "reevaluation_ref": reevaluation.get("event_ref"),
        "notification_id": sent["notification_id"],
        "intent_ref": sent["intent_ref"],
        "result_ref": sent["result_ref"],
        "receipt": sent["receipt"],
        "attempts_created": 0,
        "notification_state": notification.get("state"),
    }


__all__ = ["dispatch_due_local_notification", "dispatch_local_notification"]
