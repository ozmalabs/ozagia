"""Bounded restartable notification catch-up over a local ICS snapshot."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...core.outcomes.calendar_events import (
    due_notify_occurrences, project_occurrences, project_reevaluations,
)
from ...core.outcomes.calendar_notifications import (
    notification_id_for, project_notifications,
)
from ...core.outcomes.errors import OutcomeConflictError, OutcomeValidationError
from ...core.outcomes import records as R
from ...core.outcomes.store import OutcomeStore
from .calendar_file_source import ICSFileSource
from .calendar_url_source import HTTPSICSCalendarSource
from .calendar_notification_dispatch import dispatch_due_local_notification
from .local_ntfy import LocalNtfyNotifier, _text

MAX_NOTIFICATION_ROUTES = 500
MAX_NOTIFY_PAGE = 100


def supervise_ics_notifications(
        source: ICSFileSource | HTTPSICSCalendarSource,
        store: OutcomeStore,
        intent_id: str,
        *,
        routes: Mapping[str, Mapping[str, Any]],
        base_url: str,
        cache_mode: str = "disabled",
        limit: int = 50,
        after_occurrence_id: str | None = None,
        snapshot_seq: int | None = None,
        actor: str = "local-calendar-notifier") -> dict[str, Any]:
    """Import one local or allowlisted HTTPS ICS snapshot and handle notices.

    Routing is explicit per occurrence ID and consists only of its work ID,
    topic, title and message. The route file is configuration, not workflow
    state. All scheduling, holds, delivery intents and receipts live in the
    supplied canonical ``OutcomeStore``. This function never starts work,
    creates an attempt/effect, or resolves a gate.

    ``cache_mode="disabled"`` avoids retaining message bodies at the local
    ntfy service. ``server-default`` is an explicit privacy choice required
    when the operator wants to reconcile a lost publish response from the
    service's cached JSON API; retention duration is configured by that local
    service and must be set to a short window.

    Pass the returned ``snapshot_seq`` and ``next_after_occurrence_id`` to
    continue a large due set after a process restart. Delivery intents are
    deterministic per schedule revision, so a restarted scan reports a prior
    send as ``already_handled`` and an unresolved intent as ``uncertain``.
    """
    if not isinstance(source, (ICSFileSource, HTTPSICSCalendarSource)):
        raise TypeError("source must be an ICSFileSource or HTTPSICSCalendarSource")
    if source.policy != "notify":
        raise OutcomeValidationError(
            "notification supervisor requires a calendar source with policy=notify")
    intent_value = R.identifier(intent_id, "intent_id")
    page_limit = R.integer(limit, "limit", minimum=1)
    if page_limit > MAX_NOTIFY_PAGE:
        raise OutcomeValidationError(f"limit exceeds {MAX_NOTIFY_PAGE}")
    cursor = (None if after_occurrence_id is None else
              R.identifier(after_occurrence_id, "after_occurrence_id"))
    actor_value = R.text(actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    route_values = _normalize_routes(routes, base_url, cache_mode)

    imported = source.poll(store, intent_value)
    now_ms = store._now(None)
    notifications = project_notifications(store, intent_value)
    handled_revisions = {
        (notice["occurrence_id"], notice["schedule_revision"])
        for notice in notifications.values()
    }
    for key, reevaluation in project_reevaluations(
            store, intent_value).items():
        route = route_values.get(key[0])
        if route is not None and (
                reevaluation["policy_outcome"] != "notify"
                or reevaluation["decision"] != "hold"
                or reevaluation["work_id"] != route["work_id"]):
            handled_revisions.add(key)
    due = due_notify_occurrences(
        store, intent_value, now_ms=now_ms,
        after_occurrence_id=cursor, snapshot_seq=snapshot_seq,
        limit=page_limit, handled_revisions=handled_revisions,
        allowed_occurrence_ids=set(route_values))
    notification_by_revision = {
        (notice["occurrence_id"], notice["schedule_revision"]): notice
        for notice in notifications.values()
    }
    handled_counts = {"sent": 0, "uncertain": 0, "reevaluated": 0}
    for occurrence in due["handled_items"]:
        notice = notification_by_revision.get(
            (occurrence["occurrence_id"], occurrence["revision"]))
        if (notice is not None and (notice.get("state") == "sent"
                                    or notice.get("reconciliation") is not None)):
            handled_counts["sent"] += 1
        elif notice is not None:
            handled_counts["uncertain"] += 1
        else:
            handled_counts["reevaluated"] += 1
    results: list[dict[str, Any]] = []

    for occurrence in due["items"]:
        occurrence_id = occurrence["occurrence_id"]
        revision = occurrence["revision"]
        notification_id = notification_id_for(
            intent_value, occurrence_id, revision)
        previous = notifications.get(notification_id)
        if previous is not None:
            reconciliation = previous.get("reconciliation")
            if reconciliation is not None:
                results.append(_status_row(
                    occurrence, "already_handled", notification_id,
                    result_ref=previous.get("reconciliation_ref"),
                    receipt_state="server_observed"))
                continue
            if previous.get("state") == "sent":
                results.append(_status_row(
                    occurrence, "already_handled", notification_id,
                    result_ref=previous.get("result_ref"),
                    receipt_state="sent"))
            else:
                results.append(_status_row(
                    occurrence, "uncertain", notification_id,
                    intent_ref=previous.get("event_ref"),
                    receipt_state=previous.get("state", "pending")))
            continue

        route = route_values.get(occurrence_id)
        if route is None:
            results.append(_status_row(occurrence, "unmapped", notification_id))
            continue

        reevaluation = occurrence.get("reevaluation")
        if reevaluation is not None and (
                reevaluation["decision"] != "hold"
                or reevaluation["policy_outcome"] != "notify"
                or reevaluation["work_id"] != route["work_id"]):
            results.append(_status_row(
                occurrence, "already_handled", notification_id,
                reevaluation_ref=reevaluation.get("event_ref"),
                receipt_state="reevaluated"))
            continue

        try:
            sent = dispatch_due_local_notification(
                store, intent_value, occurrence_id=occurrence_id,
                schedule_revision=revision, work_id=route["work_id"],
                notifier=route["notifier"], title=route["title"],
                message=route["message"], now_ms=now_ms, actor=actor_value)
        except OutcomeConflictError:
            replayed = project_notifications(store, intent_value).get(
                notification_id)
            if replayed is not None:
                if replayed.get("state") == "sent":
                    results.append(_status_row(
                        occurrence, "already_handled", notification_id,
                        result_ref=replayed.get("result_ref"),
                        receipt_state="sent"))
                else:
                    results.append(_status_row(
                        occurrence, "uncertain", notification_id,
                        intent_ref=replayed.get("event_ref"),
                        receipt_state=replayed.get("state", "pending")))
                continue
            current = project_occurrences(store, intent_value).get(occurrence_id)
            if (current is None or current.get("cancelled")
                    or current["revision"] != revision):
                results.append(_status_row(
                    occurrence, "stale", notification_id))
                continue
            raise
        results.append({
            **_status_row(occurrence, "sent", notification_id,
                          reevaluation_ref=sent["reevaluation_ref"],
                          intent_ref=sent["intent_ref"],
                          result_ref=sent["result_ref"],
                          receipt_state=sent["notification_state"]),
            "receipt": sent["receipt"],
            "attempts_created": 0,
        })
        notifications[notification_id] = {
            "state": "sent", "event_ref": sent["intent_ref"],
            "result_ref": sent["result_ref"],
        }

    return {
        "schema": "ozagia.outcomes.calendar_notify_supervisor.v1",
        "intent_id": intent_value,
        "import": {
            "event_count": imported["event_count"],
            "scheduled_count": imported["scheduled_count"],
            "cancelled_count": imported["cancelled_count"],
            "duplicate": imported["duplicate"],
        },
        "as_of_ms": due["as_of_ms"],
        "snapshot_seq": due["snapshot_seq"],
        "scanned": len(due["items"]),
        "results": results,
        "handled": {
            "already_sent": handled_counts["sent"],
            "uncertain": handled_counts["uncertain"],
            "already_reevaluated": handled_counts["reevaluated"],
            "total": len(due["handled_items"]),
        },
        "unmapped_count": due["unmapped_count"],
        "has_more": due["has_more"],
        "next_after_occurrence_id": due["next_after_occurrence_id"],
    }


def _normalize_routes(
        routes: Mapping[str, Mapping[str, Any]],
        base_url: str, cache_mode: str) -> dict[str, dict[str, Any]]:
    if not isinstance(routes, Mapping):
        raise OutcomeValidationError("notification routes must be an object")
    if len(routes) > MAX_NOTIFICATION_ROUTES:
        raise OutcomeValidationError(
            f"notification routes exceed {MAX_NOTIFICATION_ROUTES}")
    # Validate the loopback-only origin even when this scan has no due rows.
    LocalNtfyNotifier(base_url, "ozagia_validation", cache_mode=cache_mode)
    normalized: dict[str, dict[str, Any]] = {}
    expected = {"work_id", "topic", "title", "message"}
    for raw_id, raw in routes.items():
        occurrence_id = R.identifier(raw_id, "route occurrence_id")
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise OutcomeValidationError(
                f"route {occurrence_id!r} must contain exactly work_id, topic, title, message")
        work_id = R.identifier(raw["work_id"], f"route {occurrence_id}.work_id")
        topic = raw["topic"]
        notifier = LocalNtfyNotifier(
            base_url, topic, cache_mode=cache_mode)
        title = _text(raw["title"], "notification title", 256,
                      allow_newlines=False)
        message = _text(raw["message"], "notification message", 4096,
                        allow_newlines=True)
        normalized[occurrence_id] = {
            "work_id": work_id, "topic": topic,
            "title": title, "message": message,
            "notifier": notifier,
        }
    return normalized


def _status_row(occurrence: Mapping[str, Any], status: str,
                notification_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "occurrence_id": occurrence["occurrence_id"],
        "schedule_revision": occurrence["revision"],
        "notification_id": notification_id,
        "status": status,
        **extra,
    }


__all__ = ["supervise_ics_notifications"]
