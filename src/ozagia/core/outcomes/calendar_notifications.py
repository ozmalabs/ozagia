"""Journal lifecycle for explicitly dispatched advisory calendar notices."""
from __future__ import annotations

import hashlib
from typing import Any

from . import records as R
from .errors import OutcomeConflictError, OutcomeStaleError, OutcomeValidationError
from .store import OutcomeStore, _Pending, _request_key

INTENT_KIND = "calendar.notification_intended"
RESULT_KIND = "calendar.notification_result"
RECONCILED_KIND = "calendar.notification_reconciled"
SCHEMA = "ozagia.outcomes.calendar_notification.v1"


def notification_id_for(intent_id: str, occurrence_id: str,
                        schedule_revision: int) -> str:
    """Return the deterministic identity for one schedule revision's notice."""
    intent_value = R.identifier(intent_id, "intent_id")
    occurrence_value = R.identifier(occurrence_id, "occurrence_id")
    revision_value = R.integer(
        schedule_revision, "schedule_revision", minimum=1)
    return hashlib.sha256(
        f"{intent_value}\0{occurrence_value}\0{revision_value}".encode()
    ).hexdigest()


def _notifications(state: Any, intent_id: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for record in state.records:
        if record.intent_id != intent_id or record.event != R.EVENT_APPENDED:
            continue
        payload = record.payload
        kind = payload.get("kind")
        if kind not in {INTENT_KIND, RESULT_KIND, RECONCILED_KIND}:
            continue
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise OutcomeValidationError("journaled notification schema is invalid")
        required = ({"schema", "notification_id", "occurrence_id", "schedule_revision",
                     "intent_revision_hash", "reevaluation_ref", "topic", "content_sha256",
                     "evaluated_at_ms"}
                    if kind == INTENT_KIND else
                    {"schema", "notification_id", "state", "topic", "message_id", "published_at"})
        if kind == RECONCILED_KIND:
            required = {"schema", "notification_id", "sequence_id", "topic", "message_id",
                        "published_at", "content_sha256", "observer_principal"}
        if set(data) != required:
            raise OutcomeValidationError("journaled notification fields are invalid")
        nid = R.identifier(data["notification_id"], "notification_id")
        if kind == INTENT_KIND:
            if nid in result:
                raise OutcomeValidationError("duplicate notification intent")
            revision = R.integer(data["schedule_revision"], "schedule_revision", minimum=1)
            occurrence = R.identifier(data["occurrence_id"], "occurrence_id")
            revision_hash = R._hash(data["intent_revision_hash"], "intent_revision_hash")
            reevaluation_ref = R.ref(data["reevaluation_ref"], "reevaluation_ref")
            R.text(data["topic"], "topic", limit=64)
            R._hash(data["content_sha256"], "content_sha256")
            evaluated_at = R.timestamp(data["evaluated_at_ms"], "evaluated_at_ms")
            from .calendar_events import _project_occurrences, _project_reevaluations
            # Validate eligibility against the schedule state at the intent
            # append, so a later reschedule/cancellation cannot invalidate a
            # historically valid notification receipt.
            schedules_at_intent = _project_occurrences(
                state, intent_id, through_seq=record.seq)
            reevaluations_at_intent = _project_reevaluations(
                state, intent_id, through_seq=record.seq)
            schedule = schedules_at_intent.get(occurrence)
            reevaluation = reevaluations_at_intent.get((occurrence, revision))
            if (schedule is None or schedule["revision"] != revision
                    or schedule["policy"] != "notify" or schedule.get("cancelled")
                    or reevaluation is None or reevaluation["decision"] != "hold"
                    or reevaluation["policy_outcome"] != "notify"
                    or reevaluation["event_ref"] != reevaluation_ref
                    or reevaluation["intent_revision_hash"] != revision_hash):
                raise OutcomeValidationError("notification eligibility binding is invalid")
            if evaluated_at > record.timestamp:
                raise OutcomeValidationError(
                    "notification evaluation timestamp is later than its journal record")
            if evaluated_at < schedule["scheduled_at_ms"]:
                raise OutcomeValidationError(
                    "notification evaluation predates the scheduled occurrence")
            expected_id = hashlib.sha256(
                f"{intent_id}\0{occurrence}\0{revision}".encode()).hexdigest()
            if nid != expected_id or record.idempotency_key != f"calendar-notification:{nid}":
                raise OutcomeValidationError("notification idempotency binding is invalid")
            result[nid] = {**data, "seq": record.seq, "event_ref": record.record_id,
                           "kind": kind}
        elif kind == RESULT_KIND:
            intent = result.get(nid)
            if intent is None or "result_ref" in intent:
                raise OutcomeValidationError("notification result has no unique intent")
            if data["state"] not in {"sent", "uncertain"}:
                raise OutcomeValidationError("notification result state is invalid")
            if data["topic"] != intent["topic"]:
                raise OutcomeValidationError("notification receipt topic differs from intent")
            if data["state"] == "sent":
                R.text(data["message_id"], "message_id", limit=256)
                R.timestamp(data["published_at"], "published_at")
            elif data["message_id"] is not None or data["published_at"] is not None:
                raise OutcomeValidationError("uncertain notification cannot claim a receipt")
            intent.update({"state": data["state"], "result_ref": record.record_id,
                           "result_seq": record.seq})
            if record.idempotency_key != f"calendar-notification-result:{nid}":
                raise OutcomeValidationError("notification result idempotency binding is invalid")
        else:
            intent = result.get(nid)
            if intent is None or "reconciliation" in intent:
                raise OutcomeValidationError(
                    "notification reconciliation has no unique unresolved intent")
            if (intent.get("state") not in {None, "uncertain"}
                    or data.get("sequence_id") != nid
                    or data.get("topic") != intent["topic"]
                    or data.get("content_sha256") != intent["content_sha256"]):
                raise OutcomeConflictError(
                    "notification reconciliation does not match the unresolved intent")
            if data.get("schema") != SCHEMA:
                raise OutcomeValidationError(
                    "notification reconciliation schema is invalid")
            R.text(data.get("message_id"), "message_id", limit=256)
            R.timestamp(data.get("published_at"), "published_at")
            R._hash(data.get("content_sha256"), "content_sha256")
            observer = R.text(data.get("observer_principal"),
                              "observer_principal", limit=128)
            if (observer is None or not observer.startswith("local-tty-")):
                raise OutcomeValidationError(
                    "notification reconciliation requires a local TTY observer")
            if record.idempotency_key != f"calendar-notification-reconcile:{nid}":
                raise OutcomeValidationError(
                    "notification reconciliation idempotency binding is invalid")
            if record.causation_id != intent["event_ref"]:
                raise OutcomeValidationError(
                    "notification reconciliation is not linked to its intent")
            intent.update({"reconciliation": dict(data),
                           "reconciliation_ref": record.record_id,
                           "reconciliation_seq": record.seq,
                           "effective_delivery": "server_observed"})
    return result


def record_notification_intent(store: OutcomeStore, intent_id: str, *,
                               occurrence_id: str, schedule_revision: int,
                               topic: str, content_sha256: str,
                               now_ms: int, actor: str | None = None) -> dict[str, Any]:
    intent_id = R.identifier(intent_id, "intent_id")
    occurrence_id = R.identifier(occurrence_id, "occurrence_id")
    schedule_revision = R.integer(schedule_revision, "schedule_revision", minimum=1)
    topic = R.text(topic, "topic", limit=64)
    content_sha256 = R._hash(content_sha256, "content_sha256")
    now_ms = R.timestamp(now_ms, "now_ms")
    if now_ms > store._now(None):
        raise OutcomeValidationError(
            "notification evaluation timestamp cannot be later than append time")
    actor = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor is not None
    notification_id = notification_id_for(
        intent_id, occurrence_id, schedule_revision)
    data: dict[str, Any] = {}

    def build(state: Any) -> _Pending:
        from .calendar_events import _project_occurrences, _project_reevaluations
        intent = state.intent(intent_id)
        schedule = _project_occurrences(state, intent_id).get(occurrence_id)
        if schedule is None or schedule["revision"] != schedule_revision or schedule.get("cancelled"):
            raise OutcomeStaleError("notification occurrence is stale or cancelled")
        if schedule["scheduled_at_ms"] > now_ms:
            raise OutcomeValidationError("notification occurrence is not due")
        if schedule["policy"] != "notify":
            raise OutcomeConflictError("only a notify occurrence can be dispatched")
        reevaluation = _project_reevaluations(state, intent_id).get((occurrence_id, schedule_revision))
        if reevaluation is None or reevaluation["decision"] != "hold" or reevaluation["policy_outcome"] != "notify":
            raise OutcomeConflictError("a recorded notify hold is required")
        if reevaluation["intent_revision_hash"] != intent.revision_hash:
            raise OutcomeStaleError("notify occurrence was evaluated under a stale intent revision")
        existing = _notifications(state, intent_id)
        if notification_id in existing:
            raise OutcomeConflictError("notification already has a durable intent; retry is forbidden")
        data.update(schema=SCHEMA, notification_id=notification_id,
                    occurrence_id=occurrence_id, schedule_revision=schedule_revision,
                    intent_revision_hash=intent.revision_hash,
                    reevaluation_ref=reevaluation["event_ref"], topic=topic,
                    content_sha256=content_sha256, evaluated_at_ms=now_ms)
        request = {"intent_id": intent_id, "kind": INTENT_KIND, "data": data,
                   "correlation_id": None, "causation_id": reevaluation["event_ref"]}
        fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
        payload = {"schema": R.EVENT_SCHEMA, "kind": INTENT_KIND,
                   "data": data, "request_hash": fingerprint}
        return _Pending(R.EVENT_APPENDED, intent_id, payload, actor, None, None,
                        reevaluation["event_ref"], fingerprint)

    try:
        result = store._execute(
            build, idempotency_key=f"calendar-notification:{notification_id}",
            request_hash=None)
    except OutcomeConflictError as exc:
        if notification_id in _notifications(store.materialize(), intent_id):
            raise OutcomeConflictError(
                "notification already has a durable intent; retry is forbidden") from exc
        raise
    record = result.records[0]
    return {**data, "event_ref": record.record_id, "duplicate": result.duplicate}


def record_notification_result(store: OutcomeStore, intent_id: str, *,
                              notification_id: str, state_value: str,
                              topic: str, message_id: str | None,
                              published_at: int | None,
                              actor: str | None = None) -> dict[str, Any]:
    intent_id = R.identifier(intent_id, "intent_id")
    notification_id = R.identifier(notification_id, "notification_id")
    if state_value not in {"sent", "uncertain"}:
        raise OutcomeValidationError("state must be sent or uncertain")
    topic = R.text(topic, "topic", limit=64)
    data = {"schema": SCHEMA, "notification_id": notification_id,
            "state": state_value, "topic": topic, "message_id": message_id,
            "published_at": published_at}
    actor = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor is not None
    key = f"calendar-notification-result:{notification_id}"
    def build(state: Any) -> _Pending:
        pending = _notifications(state, intent_id).get(notification_id)
        if pending is None:
            raise OutcomeConflictError("notification intent is missing")
        if pending.get("result_ref"):
            raise OutcomeConflictError("notification result already recorded")
        if pending["topic"] != topic:
            raise OutcomeValidationError("notification topic differs from intent")
        request = {"intent_id": intent_id, "kind": RESULT_KIND, "data": data,
                   "correlation_id": None, "causation_id": pending["event_ref"]}
        fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
        payload = {"schema": R.EVENT_SCHEMA, "kind": RESULT_KIND,
                   "data": data, "request_hash": fingerprint}
        return _Pending(R.EVENT_APPENDED, intent_id, payload, actor, key, None,
                        pending["event_ref"], fingerprint)
    result = store._execute(build)
    record = result.records[0]
    return {**data, "event_ref": record.record_id}


def record_notification_reconciliation(
        store: OutcomeStore, intent_id: str, *, notification_id: str,
        topic: str, message_id: str, published_at: int,
        content_sha256: str, observer_principal: str,
        actor: str | None = None) -> dict[str, Any]:
    """Resolve a pending/uncertain notice from an exact verified cache row.

    This records that the local ntfy server retained the exact message bytes.
    It does not establish subscriber receipt or human response and never
    authorizes another send.
    """
    intent_id = R.identifier(intent_id, "intent_id")
    notification_id = R._hash(notification_id, "notification_id")
    topic = R.text(topic, "topic", limit=64)
    message_id = R.text(message_id, "message_id", limit=256)
    published_at = R.timestamp(published_at, "published_at")
    content_sha256 = R._hash(content_sha256, "content_sha256")
    observer_principal = R.text(
        observer_principal, "observer_principal", limit=128)
    if (observer_principal is None
            or not observer_principal.startswith("local-tty-")):
        raise OutcomeValidationError(
            "notification reconciliation requires a local TTY observer")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    data = {"schema": SCHEMA, "notification_id": notification_id,
            "sequence_id": notification_id,
            "topic": topic, "message_id": message_id,
            "published_at": published_at,
            "content_sha256": content_sha256,
            "observer_principal": observer_principal}
    request = {"intent_id": intent_id, "kind": RECONCILED_KIND,
               "data": data, "correlation_id": None,
               "causation_id": None}
    fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
    idempotency_key = f"calendar-notification-reconcile:{notification_id}"

    def build(state: Any) -> _Pending:
        notifications = _notifications(state, intent_id)
        notification = notifications.get(notification_id)
        if notification is None:
            raise OutcomeConflictError("notification intent is missing")
        if notification.get("reconciliation_ref") is not None:
            raise OutcomeConflictError("notification was already reconciled")
        if notification.get("state") not in {None, "uncertain"}:
            raise OutcomeConflictError(
                "only a pending or uncertain notification can be reconciled")
        if (notification.get("topic") != topic
                or notification.get("content_sha256") != content_sha256):
            raise OutcomeConflictError(
                "verified ntfy message does not match the pending notification")
        request_payload = {"intent_id": intent_id, "kind": RECONCILED_KIND,
                           "data": data, "correlation_id": None,
                           "causation_id": notification["event_ref"]}
        pending_fingerprint = _request_key(
            R.EVENT_APPENDED, intent_id, request_payload)
        payload = {"schema": R.EVENT_SCHEMA, "kind": RECONCILED_KIND,
                   "data": data, "request_hash": pending_fingerprint}
        return _Pending(R.EVENT_APPENDED, intent_id, payload, actor_value,
                        idempotency_key, None, notification["event_ref"],
                        pending_fingerprint)

    # The canonical event request fingerprint includes the actual causation
    # ref, which is available from the journaled intent below; bind the stable
    # key before entering the serialized append path.
    state = store.materialize()
    notification = _notifications(state, intent_id).get(notification_id)
    if notification is None:
        raise OutcomeConflictError("notification intent is missing")
    request["causation_id"] = notification["event_ref"]
    fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
    result = store._execute(
        build, idempotency_key=idempotency_key, request_hash=fingerprint)
    record = result.records[0]
    return {"intent_id": intent_id, "notification_id": notification_id,
            "state": "server_observed", "topic": topic,
            "message_id": message_id, "sequence_id": notification_id,
            "published_at": published_at,
            "content_sha256": content_sha256,
            "observer_principal": observer_principal,
            "event_ref": record.record_id,
            "duplicate": result.duplicate}


def project_notifications(store: OutcomeStore, intent_id: str) -> dict[str, dict[str, Any]]:
    return _notifications(store.materialize(), R.identifier(intent_id, "intent_id"))


def validate_notification_event(state: Any, intent_id: str, kind: str,
                                data: dict[str, Any], record: Any) -> None:
    """Replay hook: validate full cross-record lifecycle after event append."""
    # The current record is already present in state.records during replay.
    _notifications(state, intent_id)


__all__ = ["INTENT_KIND", "RESULT_KIND", "RECONCILED_KIND", "SCHEMA", "project_notifications",
           "notification_id_for", "record_notification_intent",
           "record_notification_result", "record_notification_reconciliation",
           "validate_notification_event"]
