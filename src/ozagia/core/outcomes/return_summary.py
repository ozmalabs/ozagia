"""Read-only return-to-work summary from canonical outcome history.

The summary is a projection only: it adds no workflow state and does not
interpret an absent or truncated event as proof that nothing happened.
"""
from __future__ import annotations

from typing import Any

from . import records as R
from .errors import OutcomeValidationError
from .store import MAX_FOLLOW, OutcomeStore
from .view import view

SCHEMA = "ozagia.outcomes.return_to_work.v1"
DEFAULT_LIMIT = 100


def return_to_work_summary(
    store: OutcomeStore,
    intent_id: str,
    *,
    after_seq: int = 0,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Summarize recorded progress since an exclusive journal cursor.

    ``milestones`` retains event references and concise event facts;
    ``decisions`` and ``blocked_steps`` are filtered views over those same
    records. A caller can continue with ``next_cursor``. Journal gaps and
    truncated tails are surfaced explicitly.
    """
    intent = R.identifier(intent_id, "intent_id")
    cursor = R.integer(after_seq, "after_seq", minimum=0)
    bound = R.integer(limit, "limit", minimum=1)
    if bound > MAX_FOLLOW:
        raise OutcomeValidationError(
            f"limit must be between 1 and {MAX_FOLLOW}")
    page = store.follow(after_seq=cursor, intent_id=intent, limit=bound)
    milestones: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    approval_requests: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for record in page["records"]:
        event = record.get("event")
        payload = record.get("payload", {})
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        detail = payload if isinstance(payload, dict) else {}
        ref = {"seq": record.get("seq"), "record_id": record.get("record_id"),
               "event": event, "timestamp": record.get("timestamp")}
        row: dict[str, Any] = {**ref, "summary": _summary(event, detail, data)}
        milestones.append(row)
        if event == R.DECISION_RECORDED:
            decisions.append({**row, "decision": detail.get("decision")})
        elif event == R.GATE_CREATED:
            approval_requests.append({
                **row,
                "gate_id": detail.get("gate_id"),
                "target": detail.get("target"),
                "required": detail.get("required"),
            })
        is_blocked_work = (
            event == R.WORK_TRANSITIONED and detail.get("to_state") in
            {"blocked", "waiting", "failed", "stale"}
            and not (record.get("actor") == "local-project-runner"
                     and detail.get("reason") == "Pinned candidate awaiting verification"))
        is_blocked_intent = (
            event == R.INTENT_TRANSITIONED and detail.get("to_state") in
            {"failed", "cancelled"})
        unsuccessful_attempt = (event == R.ATTEMPT_FINISHED
                                and detail.get("outcome") in {"failed", "uncertain"})
        if (event in {R.WORK_STALE, R.WORK_INTERRUPTED}
                or is_blocked_work or is_blocked_intent or unsuccessful_attempt):
            blocked.append({**row, "state": detail.get("outcome") if unsuccessful_attempt else
                            detail.get("to_state") or detail.get("state")})
    current = view(intent, store, events_limit=1)
    return {
        "schema": SCHEMA,
        "intent_id": intent,
        "current": {
            "status": current.get("status"),
            "current_work": current.get("current_work"),
            "current_attempt": current.get("current_attempt"),
            "active_attempts": current.get("active_attempts"),
            "work_summary": current.get("work_summary"),
            "blocker": current.get("blocker"),
            "pending_decision": current.get("pending_decision"),
            "outcome": current.get("outcome"),
        },
        "milestones": milestones,
        "decisions": decisions,
        "approval_requests": approval_requests,
        "blocked_steps": blocked,
        "cursor": cursor,
        "next_cursor": page["next_cursor"],
        "more": page["more"],
        "gap": page["gap"],
        "tail_truncated": page["tail_truncated"],
    }


def _summary(event: Any, payload: dict[str, Any], data: Any) -> str:
    if event == R.WORK_ADDED:
        return f"Work added: {payload.get('title') or payload.get('work_id') or 'untitled'}"
    if event == R.WORK_TRANSITIONED:
        return (f"Work {payload.get('work_id', '?')} moved to "
                f"{payload.get('to_state', 'an unknown state')}")
    if event == R.ATTEMPT_STARTED:
        return f"Work {payload.get('work_id', '?')}: attempt {payload.get('attempt_id', '?')} started"
    if event == R.ATTEMPT_FINISHED:
        summary = (f"Work {payload.get('work_id', '?')}: attempt {payload.get('attempt_id', '?')} finished: "
                   f"{payload.get('outcome', 'unknown outcome')}")
        detail = payload.get("detail")
        return f"{summary} — {detail}" if isinstance(detail, str) and detail else summary
    if event == R.DECISION_RECORDED:
        return f"Decision recorded: {payload.get('decision', 'unspecified')}"
    if event == R.GATE_CREATED:
        gate = payload.get("gate_id") or "unnamed"
        target = payload.get("target")
        return f"Approval gate {gate} recorded" + (f" for {target}" if target else "")
    if event == R.EVIDENCE_RECORDED:
        identity = payload.get("evidence_id") or payload.get("method") or "reference available"
        return f"Evidence recorded: {identity}"
    if event == R.WORK_STALE:
        return f"Work {payload.get('work_id', '?')} became stale"
    if event == R.WORK_INTERRUPTED:
        return (f"Work {payload.get('work_id', '?')} interrupted: "
                f"{payload.get('cause', 'unknown cause')} -> "
                f"{payload.get('to_state', 'unknown state')}")
    if event == R.EVENT_APPENDED and isinstance(data, dict):
        kind = payload.get("kind", "event")
        if kind == "project.runner.status":
            return f"Project runner: {data.get('status') or 'status unavailable'}"
        if kind == "project.runner.control":
            action = data.get("action")
            if action == "retry":
                return f"Operator requested retry for {data.get('work_id') or 'unknown work'}"
            if action in {"pause", "resume"}:
                return f"Operator requested runner {action}"
        if kind == "calendar.occurrence":
            return (f"Scheduled occurrence {data.get('occurrence_id', '?')} "
                    f"{data.get('action', 'updated')} (revision "
                    f"{data.get('revision', '?')}, policy "
                    f"{data.get('policy', 'unknown')})")
        if kind == "calendar.reevaluation":
            trigger = data.get("trigger", "scheduled")
            return (f"Scheduled occurrence {data.get('occurrence_id', '?')} "
                    f"reevaluated: {data.get('decision', 'recorded')} "
                    f"({trigger})")
        if kind == "calendar.execution_started":
            return (f"Scheduled occurrence {data.get('occurrence_id', '?')} "
                    f"started work {data.get('work_id', '?')} "
                    f"(attempt {data.get('attempt_id', '?')})")
        if kind == "calendar.execution_result":
            return (f"Scheduled occurrence {data.get('occurrence_id', '?')} "
                    f"finished work {data.get('work_id', '?')}: "
                    f"{data.get('outcome', 'unknown outcome')}")
        if kind == "calendar.occurrence_cancelled":
            return (f"Scheduled occurrence {data.get('occurrence_id', '?')} "
                    f"cancelled (revision {data.get('revision', '?')})")
        if kind == "calendar.notification_intended":
            return (f"Notification intent recorded for occurrence "
                    f"{data.get('occurrence_id', '?')} "
                    f"(revision {data.get('schedule_revision', '?')})")
        if kind == "calendar.notification_result":
            state = data.get("state", "unknown")
            if state == "sent":
                return (f"Notification sent for occurrence receipt "
                        f"{data.get('message_id', '?')}")
            if state == "uncertain":
                return "Notification delivery uncertain; automatic retry refused"
            return f"Notification result recorded: {state}"
        if kind == "calendar.notification_reconciled":
            return (f"Local ntfy cache confirmed notification "
                    f"{data.get('message_id', '?')}; subscriber receipt is unknown")
        return f"{kind} recorded"
    return str(event or "Journal event recorded").replace("_", " ").capitalize()
