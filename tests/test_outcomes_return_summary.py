from __future__ import annotations

from ozagia.core.outcomes import OutcomeStore, return_to_work_summary
from ozagia.core.outcomes.calendar_events import (
    admit_occurrence,
    record_occurrence_reevaluation,
)
from ozagia.core.outcomes.calendar_notifications import (
    record_notification_intent,
    record_notification_result,
)


def test_return_summary_reports_blocker_milestones_and_continuation_cursor(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    submitted = store.submit_intent(
        "Complete the reviewed change", intent_id="intent-return")
    work = store.add_work(submitted["intent_id"], "Wait for review",
                          work_id="work-review")
    store.transition_work(submitted["intent_id"], work["work_id"], "running")
    store.transition_work(submitted["intent_id"], work["work_id"], "waiting",
                          reason="reviewer unavailable")

    first = return_to_work_summary(store, submitted["intent_id"], limit=2)
    assert first["schema"] == "ozagia.outcomes.return_to_work.v1"
    assert len(first["milestones"]) == 2
    assert first["more"] is True
    assert first["current"]["current_work"]["work_id"] == "work-review"

    remainder = return_to_work_summary(
        OutcomeStore(root), submitted["intent_id"],
        after_seq=first["next_cursor"])
    assert [item["state"] for item in remainder["blocked_steps"]] == ["waiting"]
    assert remainder["milestones"][-1]["summary"] == "Work work-review moved to waiting"


def test_return_summary_refuses_unbounded_or_invalid_cursor(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Inspect state", intent_id="intent-return")

    import pytest

    with pytest.raises(ValueError):
        return_to_work_summary(store, intent["intent_id"], after_seq=-1)
    with pytest.raises(ValueError):
        return_to_work_summary(store, intent["intent_id"], limit=1001)


def test_return_summary_reports_parallel_work_and_attempt_failures(tmp_path) -> None:
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent("Compare two trials")["intent_id"]
    first = store.add_work(intent, "Trial A")["work_id"]
    second = store.add_work(intent, "Trial B")["work_id"]
    attempt = store.start_attempt(intent, first)["attempt_id"]
    store.start_attempt(intent, second)
    before = return_to_work_summary(store, intent)
    assert {row["work_id"] for row in before["current"]["active_attempts"]} == {first, second}
    store.finish_attempt(intent, attempt, "failed", detail="Wall-time budget expired")
    after = return_to_work_summary(store, intent, after_seq=before["next_cursor"])
    assert [row["work_id"] for row in after["current"]["active_attempts"]] == [second]
    failure, = after["blocked_steps"]
    assert failure["state"] == "failed"
    assert first in failure["summary"] and "Wall-time budget expired" in failure["summary"]


def test_return_summary_names_runner_block_and_operator_retry(tmp_path) -> None:
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent("Verify milling edits")["intent_id"]
    store.append_event(intent, "project.runner.status", {"status": "blocked: posting: awaiting completion"})
    store.append_event(intent, "project.runner.control", {"action": "retry", "work_id": "completion"})
    rows = return_to_work_summary(store, intent)["milestones"]
    assert [row["summary"] for row in rows[-2:]] == [
        "Project runner: blocked: posting: awaiting completion", "Operator requested retry for completion",
    ]


def test_verifier_queue_is_progress_not_a_blocked_step(tmp_path) -> None:
    store = OutcomeStore(tmp_path, actor="local-project-runner")
    intent = store.submit_intent("Verify candidate")["intent_id"]
    work = store.add_work(intent, "Edit and verify")["work_id"]
    store.start_attempt(intent, work)
    store.transition_work(intent, work, "waiting", reason="Pinned candidate awaiting verification")
    summary = return_to_work_summary(store, intent)
    assert summary["milestones"][-1]["summary"].endswith("moved to waiting")
    assert summary["blocked_steps"] == []


def test_return_summary_separates_approval_requests_from_decisions(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Choose a route", intent_id="intent-return")
    revision = store.materialize().intent(intent["intent_id"]).revision_hash
    store.record_gate(
        intent["intent_id"], "gate-route", required=True,
        revision_hash=revision, action_digest="action-digest",
        target="branch:route", idempotency_key="gate-route")
    store.record_decision(
        intent["intent_id"], "gate-route", "approved",
        revision_hash=revision, idempotency_key="decision-route")

    summary = return_to_work_summary(store, intent["intent_id"])
    assert summary["approval_requests"][0]["gate_id"] == "gate-route"
    assert summary["approval_requests"][0]["required"] is True
    assert [row["decision"] for row in summary["decisions"]] == ["approved"]


def test_return_summary_names_unattended_calendar_and_notification_activity(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review the scheduled change", intent_id="intent-calendar-return"
    )["intent_id"]
    work = store.add_work(intent_id, "Review", work_id="review")
    admit_occurrence(
        store, intent_id, occurrence_id="review-slot", revision=1,
        scheduled_at_ms=100, policy="notify")
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="review-slot", schedule_revision=1,
        policy_outcome="notify", work_id=work["work_id"], decision="hold",
        evaluated_at_ms=101)
    notice = record_notification_intent(
        store, intent_id, occurrence_id="review-slot", schedule_revision=1,
        topic="local-review", content_sha256="a" * 64, now_ms=102)
    record_notification_result(
        store, intent_id, notification_id=notice["notification_id"],
        state_value="sent", topic="local-review", message_id="receipt-42",
        published_at=103)

    summary = return_to_work_summary(store, intent_id)
    summaries = [row["summary"] for row in summary["milestones"]]
    assert any("review-slot scheduled" in item and "policy notify" in item
               for item in summaries)
    assert any("review-slot reevaluated: hold (scheduled)" in item
               for item in summaries)
    assert any("Notification intent recorded for occurrence review-slot"
               in item for item in summaries)
    assert any("Notification sent for occurrence receipt receipt-42" in item
               for item in summaries)
    assert all(row["record_id"] for row in summary["milestones"])
    assert not any("a" * 64 in item for item in summaries)
