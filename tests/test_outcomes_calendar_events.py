from __future__ import annotations

import pytest
import time

from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.quota import admit_work
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA
from ozagia.core.outcomes.calendar_events import (
    EVENT_KIND,
    SCHEMA,
    apply_advisory_timeout_fallback,
    apply_due_advisory_timeout_fallbacks,
    admit_occurrence,
    due_occurrences,
    project_occurrences,
    project_reevaluations,
    recover_one_due_occurrence,
    record_occurrence_reevaluation,
    run_local_recovery_cycle,
    run_due_occurrence_once,
    supervise_local_occurrences,
)


def _store(root) -> tuple[OutcomeStore, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Coordinate a scheduled review", intent_id="intent-calendar")
    return store, intent["intent_id"]


def test_synthetic_occurrence_duplicate_is_idempotent_and_replays(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)

    first = admit_occurrence(
        store, intent_id, occurrence_id="review-2026-12-10", revision=1,
        scheduled_at_ms=1_800_000_000_000, policy="inspect")
    duplicate = admit_occurrence(
        store, intent_id, occurrence_id="review-2026-12-10", revision=1,
        scheduled_at_ms=1_800_000_000_000, policy="inspect")

    assert first["action"] == "scheduled"
    assert duplicate["duplicate"] is True
    assert duplicate["event_ref"] == first["event_ref"]
    reopened = OutcomeStore(root)
    projected = project_occurrences(reopened, intent_id)
    assert projected["review-2026-12-10"] == {
        "occurrence_id": "review-2026-12-10",
        "revision": 1,
        "scheduled_at_ms": 1_800_000_000_000,
        "policy": "inspect",
        "action": "scheduled",
        "event_ref": first["event_ref"],
        "seq": 2,
    }
    event = reopened.materialize().records[-1]
    assert event.payload["kind"] == EVENT_KIND
    assert event.payload["data"]["schema"] == SCHEMA


def test_reschedule_appends_revision_and_old_revision_cannot_replace_it(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    admit_occurrence(
        store, intent_id, occurrence_id="occurrence-a", revision=1,
        scheduled_at_ms=100, policy="inspect")
    rescheduled = admit_occurrence(
        store, intent_id, occurrence_id="occurrence-a", revision=2,
        scheduled_at_ms=200, policy="notify")

    assert rescheduled["action"] == "rescheduled"
    assert rescheduled["duplicate"] is False
    with pytest.raises(OutcomeStaleError, match="older than current"):
        admit_occurrence(
            store, intent_id, occurrence_id="occurrence-a", revision=1,
            scheduled_at_ms=100, policy="inspect")
    assert project_occurrences(store, intent_id)["occurrence-a"]["revision"] == 2


def test_same_revision_conflicting_payload_and_revision_gap_are_rejected(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    admit_occurrence(
        store, intent_id, occurrence_id="occurrence-b", revision=1,
        scheduled_at_ms=100, policy="inspect")
    with pytest.raises(OutcomeConflictError):
        admit_occurrence(
            store, intent_id, occurrence_id="occurrence-b", revision=1,
            scheduled_at_ms=101, policy="inspect")
    with pytest.raises(OutcomeValidationError, match="must be 2"):
        admit_occurrence(
            store, intent_id, occurrence_id="occurrence-b", revision=3,
            scheduled_at_ms=300, policy="proceed")


@pytest.mark.parametrize(("field", "value"), [
    ("occurrence_id", "bad id"),
    ("revision", True),
    ("revision", 0),
    ("scheduled_at_ms", -1),
    ("policy", "send-message"),
])
def test_occurrence_inputs_are_strictly_validated(
        tmp_path, field: str, value) -> None:
    store, intent_id = _store(tmp_path / field.replace("/", "_"))
    values = {
        "occurrence_id": "valid-id",
        "revision": 1,
        "scheduled_at_ms": 10,
        "policy": "inspect",
    }
    values[field] = value
    with pytest.raises(OutcomeValidationError):
        admit_occurrence(store, intent_id, **values)


def test_policy_only_records_intent_and_does_not_start_work(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    admit_occurrence(
        store, intent_id, occurrence_id="occurrence-c", revision=1,
        scheduled_at_ms=100, policy="proceed")

    state = store.materialize()
    assert state.work_for(intent_id) == []
    assert project_occurrences(store, intent_id)["occurrence-c"]["policy"] == (
        "proceed")


def test_advisory_timeout_is_durable_hold_after_restart(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review", work_id="review")
    admit_occurrence(store, intent_id, occurrence_id="advisory", revision=1,
                     scheduled_at_ms=100, policy="notify")
    with pytest.raises(OutcomeValidationError, match="requires timeout_ms"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="advisory", schedule_revision=1,
            policy_outcome="notify", work_id=work["work_id"],
            decision="hold", evaluated_at_ms=101,
            trigger="advisory_timeout")
    with pytest.raises(OutcomeValidationError, match="not elapsed"):
        apply_advisory_timeout_fallback(
            store, intent_id, occurrence_id="advisory", schedule_revision=1,
            work_id=work["work_id"], now_ms=109, timeout_ms=10)
    result = apply_advisory_timeout_fallback(
        store, intent_id, occurrence_id="advisory", schedule_revision=1,
        work_id=work["work_id"], now_ms=110, timeout_ms=10)
    retry = apply_advisory_timeout_fallback(
        OutcomeStore(root), intent_id, occurrence_id="advisory",
        schedule_revision=1, work_id=work["work_id"], now_ms=110,
        timeout_ms=10)
    assert result["fallback"] == "hold"
    assert result["trigger"] == "advisory_timeout"
    assert result["duplicate"] is False
    assert retry["duplicate"] is True
    with pytest.raises(OutcomeConflictError, match="different duration"):
        apply_advisory_timeout_fallback(
            OutcomeStore(root), intent_id, occurrence_id="advisory",
            schedule_revision=1, work_id=work["work_id"], now_ms=120,
            timeout_ms=11)
    admit_occurrence(store, intent_id, occurrence_id="already-held", revision=1,
                     scheduled_at_ms=100, policy="notify")
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="already-held", schedule_revision=1,
        policy_outcome="notify", work_id=work["work_id"], decision="hold",
        evaluated_at_ms=110)
    with pytest.raises(OutcomeConflictError, match="already has a reevaluation"):
        apply_advisory_timeout_fallback(
            OutcomeStore(root), intent_id, occurrence_id="already-held",
            schedule_revision=1, work_id=work["work_id"], now_ms=120,
            timeout_ms=10)
    replay = project_reevaluations(OutcomeStore(root), intent_id)
    assert replay[("advisory", 1)]["trigger"] == "advisory_timeout"
    assert replay[("advisory", 1)]["timeout_ms"] == 10
    assert store.materialize().attempts_for(intent_id) == []


def test_local_timeout_scan_catches_up_in_bounded_restartable_pages(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review", work_id="review")
    mapping = {}
    for occurrence in ("meeting-a", "meeting-b", "meeting-c"):
        admit_occurrence(store, intent_id, occurrence_id=occurrence,
                         revision=1, scheduled_at_ms=100, policy="notify")
        mapping[occurrence] = work["work_id"]

    first = apply_due_advisory_timeout_fallbacks(
        store, intent_id, work_by_occurrence=mapping,
        now_ms=200, timeout_ms=10, limit=2)
    assert first["scanned"] == 2
    assert first["has_more"] is True
    assert [hold["occurrence_id"] for hold in first["holds"]] == [
        "meeting-a", "meeting-b"]

    reopened = OutcomeStore(root)
    second = apply_due_advisory_timeout_fallbacks(
        reopened, intent_id, work_by_occurrence=mapping,
        now_ms=200, timeout_ms=10, limit=2)
    assert second["scanned"] == 1
    assert second["has_more"] is False
    assert [hold["occurrence_id"] for hold in second["holds"]] == [
        "meeting-c"]
    assert len(project_reevaluations(reopened, intent_id)) == 3
    assert reopened.materialize().attempts_for(intent_id) == []


def test_catch_up_lists_only_latest_due_revision_and_pages_stably(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    for occurrence_id, scheduled in (("event-c", 10), ("event-a", 10),
                                     ("event-b", 30)):
        admit_occurrence(store, intent_id, occurrence_id=occurrence_id,
                         revision=1, scheduled_at_ms=scheduled,
                         policy="inspect")
    admit_occurrence(store, intent_id, occurrence_id="event-a", revision=2,
                     scheduled_at_ms=20, policy="notify")

    first = due_occurrences(store, intent_id, now_ms=20, limit=1)
    assert [item["occurrence_id"] for item in first["items"]] == ["event-a"]
    assert first["items"][0]["revision"] == 2
    assert first["has_more"] is True
    admit_occurrence(store, intent_id, occurrence_id="event-aa", revision=1,
                     scheduled_at_ms=10, policy="inspect")
    second = due_occurrences(
        OutcomeStore(root), intent_id, now_ms=20, limit=1,
        after_occurrence_id=first["next_after_occurrence_id"],
        snapshot_seq=first["snapshot_seq"])
    assert [item["occurrence_id"] for item in second["items"]] == ["event-c"]
    assert second["has_more"] is False
    fresh = due_occurrences(
        store, intent_id, now_ms=20, after_occurrence_id="event-a", limit=1)
    assert [item["occurrence_id"] for item in fresh["items"]] == ["event-aa"]

    store.add_work(intent_id, "Inspect", work_id="work-a")
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="event-a", schedule_revision=2,
        policy_outcome="notify", work_id="work-a", decision="hold",
        evaluated_at_ms=20)
    assert "event-a" not in {
        item["occurrence_id"]
        for item in due_occurrences(store, intent_id, now_ms=20)["items"]}


def test_local_recovery_runs_at_most_one_proceed_item_and_replays_after_restart(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    for work_id in ("work-one", "work-two", "work-notify"):
        store.add_work(intent_id, f"Work {work_id}", work_id=work_id)
    for occurrence_id, policy in (
            ("01-inspect", "inspect"), ("02-proceed", "proceed"),
            ("03-proceed", "proceed"), ("04-notify", "notify")):
        admit_occurrence(
            store, intent_id, occurrence_id=occurrence_id, revision=1,
            scheduled_at_ms=10, policy=policy)

    calls = []

    def executor(context):
        calls.append(context["occurrence_id"])
        return WorkerResult("succeeded")

    assignments = {
        "02-proceed": "work-one",
        "03-proceed": "work-two",
        "04-notify": "work-notify",
    }
    first = recover_one_due_occurrence(
        store, intent_id, work_by_occurrence=assignments,
        worker_ref="local-supervisor", executor=executor, now_ms=20)
    assert first["status"] == "finished"
    assert first["execution"]["occurrence_id"] == "02-proceed"
    assert first["scanned"] == 2
    assert first["has_more"] is True
    assert calls == ["02-proceed"]

    # Replacement supervision starts from the canonical journal projection.
    reopened = OutcomeStore(root)
    second = recover_one_due_occurrence(
        reopened, intent_id, work_by_occurrence=assignments,
        worker_ref="local-supervisor-2", executor=executor, now_ms=20,
        after_occurrence_id=first["next_after_occurrence_id"],
        snapshot_seq=first["snapshot_seq"])
    assert second["status"] == "finished"
    assert second["execution"]["occurrence_id"] == "03-proceed"
    assert calls == ["02-proceed", "03-proceed"]
    idle = recover_one_due_occurrence(
        OutcomeStore(root), intent_id, work_by_occurrence=assignments,
        worker_ref="local-supervisor-3", executor=executor, now_ms=20)
    assert idle["status"] == "idle"
    assert idle["execution"] is None
    assert calls == ["02-proceed", "03-proceed"]


def test_local_recovery_resumes_admission_committed_before_attempt_start(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Run scheduled work", work_id="scheduled")
    admit_occurrence(
        store, intent_id, occurrence_id="restart-gap", revision=1,
        scheduled_at_ms=10, policy="proceed")
    admission = record_occurrence_reevaluation(
        store, intent_id, occurrence_id="restart-gap", schedule_revision=1,
        policy_outcome="proceed", work_id=work["work_id"], decision="admit",
        evaluated_at_ms=20)
    assert admission["duplicate"] is False

    calls = []
    reopened = OutcomeStore(root)
    recovered = recover_one_due_occurrence(
        reopened, intent_id, work_by_occurrence={"restart-gap": "scheduled"},
        worker_ref="replacement-supervisor",
        executor=lambda context: (
            calls.append(context["occurrence_id"]) or
            WorkerResult("succeeded")),
        now_ms=30)

    assert recovered["status"] == "finished"
    assert recovered["execution"]["occurrence_id"] == "restart-gap"
    assert recovered["execution"]["duplicate"] is False
    assert calls == ["restart-gap"]
    assert reopened.materialize().work["scheduled"].state == "completed"


def test_local_recovery_consumes_reserved_quota_before_executor_entry(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Run quota-bound scheduled work",
                          work_id="quota-scheduled")
    now = time.time_ns() // 1_000_000
    reservation = admit_work(
        store, intent_id, work["work_id"], "quota-reservation", 5,
        unit="test_units",
        windows=[{
            "window_id": "daily-test",
            "starts_at_ms": now - 1,
            "ends_at_ms": now + 60_000,
            "limit_units": 20,
            "consumed_units": 0,
            "uncertainty_units": 0,
            "settled_units_included": 0,
            "observed_at_ms": now,
            "source_ref": "meter:daily-test",
            "unit": "test_units",
            "mode": "hard",
            "enforcement": "local_admission",
        }],
        required_window_ids=["daily-test"], now_ms=now)
    admit_occurrence(
        store, intent_id, occurrence_id="quota-event", revision=1,
        scheduled_at_ms=now, policy="proceed")
    calls: list[str] = []

    result = recover_one_due_occurrence(
        store, intent_id, work_by_occurrence={
            "quota-event": work["work_id"],
        }, quota_reservation_by_occurrence={
            "quota-event": reservation["reservation_id"],
        }, worker_ref="quota-supervisor",
        executor=lambda context: (
            calls.append(context["attempt_id"]) or WorkerResult("failed")),
        now_ms=now)

    assert result["status"] == "finished"
    attempt_id = result["execution"]["attempt_id"]
    assert calls == [attempt_id]
    assert store.materialize().attempts[attempt_id].quota_reservation_id == (
        reservation["reservation_id"])


def test_rescheduled_occurrence_cannot_be_reevaluated_at_superseded_revision(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Review", work_id="review")
    admit_occurrence(store, intent_id, occurrence_id="event", revision=1,
                     scheduled_at_ms=1, policy="proceed")
    admit_occurrence(store, intent_id, occurrence_id="event", revision=2,
                     scheduled_at_ms=2, policy="proceed")
    with pytest.raises(OutcomeStaleError, match="superseded"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="event", schedule_revision=1,
            policy_outcome="proceed", work_id=work["work_id"],
            decision="admit", evaluated_at_ms=2)


def test_occurrence_reevaluation_is_bound_replayable_and_idempotent(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review package", work_id="review")
    admit_occurrence(
        store, intent_id, occurrence_id="review-event", revision=1,
        scheduled_at_ms=100, policy="proceed")

    result = record_occurrence_reevaluation(
        store, intent_id, occurrence_id="review-event", schedule_revision=1,
        policy_outcome="proceed", work_id=work["work_id"], decision="admit",
        evaluated_at_ms=100)
    retry = record_occurrence_reevaluation(
        store, intent_id, occurrence_id="review-event", schedule_revision=1,
        policy_outcome="proceed", work_id=work["work_id"], decision="admit",
        evaluated_at_ms=100)

    assert result["duplicate"] is False
    assert "trigger" not in result  # v1 scheduled payload remains unchanged
    assert retry["duplicate"] is True
    assert store.materialize().attempts_for(intent_id) == []
    reopened = OutcomeStore(root)
    replay = project_reevaluations(reopened, intent_id)
    assert replay[("review-event", 1)]["intent_revision_hash"] == (
        reopened.materialize().intent(intent_id).revision_hash)
    assert replay[("review-event", 1)]["trigger"] == "scheduled"
    assert replay[("review-event", 1)]["event_ref"] == result["event_ref"]


def test_rescheduled_occurrence_cannot_admit_work_already_admitted_before_restart(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review once", work_id="review-once")
    admit_occurrence(store, intent_id, occurrence_id="rescheduled-review",
                     revision=1, scheduled_at_ms=10, policy="proceed")
    first = record_occurrence_reevaluation(
        store, intent_id, occurrence_id="rescheduled-review",
        schedule_revision=1, policy_outcome="proceed",
        work_id=work["work_id"], decision="admit", evaluated_at_ms=10)
    assert first["duplicate"] is False

    reopened = OutcomeStore(root)
    admit_occurrence(reopened, intent_id, occurrence_id="rescheduled-review",
                     revision=2, scheduled_at_ms=20, policy="proceed")
    before_refusal = reopened.materialize().cursor
    with pytest.raises(OutcomeConflictError):
        record_occurrence_reevaluation(
            reopened, intent_id, occurrence_id="rescheduled-review",
            schedule_revision=2, policy_outcome="proceed",
            work_id=work["work_id"], decision="admit", evaluated_at_ms=20)

    final_store = OutcomeStore(root)
    assert final_store.materialize().cursor == before_refusal
    replay = project_reevaluations(final_store, intent_id)
    assert list(replay) == [("rescheduled-review", 1)]
    assert final_store.materialize().attempts_for(intent_id) == []


def test_reevaluation_requires_due_matching_policy_and_unique_work_admission(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Review package", work_id="review")
    admit_occurrence(
        store, intent_id, occurrence_id="event-a", revision=1,
        scheduled_at_ms=100, policy="proceed")
    admit_occurrence(
        store, intent_id, occurrence_id="event-b", revision=1,
        scheduled_at_ms=100, policy="proceed")

    args = dict(policy_outcome="proceed", work_id=work["work_id"],
                decision="admit")
    with pytest.raises(OutcomeValidationError, match="not yet eligible"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="event-a", schedule_revision=1,
            evaluated_at_ms=99, **args)
    with pytest.raises(OutcomeConflictError, match="does not match"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="event-a", schedule_revision=1,
            policy_outcome="inspect", work_id=work["work_id"], decision="hold",
            evaluated_at_ms=100)
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="event-a", schedule_revision=1,
        evaluated_at_ms=100, **args)
    first_admission = store.materialize().records[-1]
    assert first_admission.idempotency_key == "calendar-work-admit:review"
    with pytest.raises(OutcomeConflictError,
                       match="already admitted|different request"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="event-b", schedule_revision=1,
            evaluated_at_ms=100, **args)


def test_occurrence_admission_keeps_branch_approval_gate_through_reopen(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    branch = store.add_work(intent_id, "Choose review route", work_id="branch")
    review = store.add_work(intent_id, "Verify review", work_id="review")
    store.add_work(intent_id, "Revise package", work_id="revise")
    store.set_workflow_graph(
        intent_id,
        {
            "branch": {
                "schema": NODE_SCHEMA,
                "node_type": "branch",
                "branch_group": "review-route",
                "branch_outcomes": ["approve", "revise"],
                "children_by_outcome": {
                    "approve": ["review"], "revise": ["revise"],
                },
            },
            "review": {"schema": NODE_SCHEMA, "node_type": "task"},
            "revise": {"schema": NODE_SCHEMA, "node_type": "task"},
        },
        [
            {"schema": EDGE_SCHEMA, "parent_id": "branch",
             "child_id": "review", "edge_type": "branch_outcome",
             "branch_outcome": "approve"},
            {"schema": EDGE_SCHEMA, "parent_id": "branch",
             "child_id": "revise", "edge_type": "branch_outcome",
             "branch_outcome": "revise"},
        ],
    )
    revision = store.materialize().intent(intent_id).revision_hash
    action = R.workflow_branch_action_digest(
        intent_id, revision, branch["work_id"], "approve")
    store.record_gate(
        intent_id, "review-approval", required=True,
        revision_hash=revision, action_digest=action, target="branch",
        detail="Approval required before review work")
    admit_occurrence(
        store, intent_id, occurrence_id="notify-due", revision=1,
        scheduled_at_ms=10, policy="notify")
    admit_occurrence(
        store, intent_id, occurrence_id="proceed-due", revision=1,
        scheduled_at_ms=10, policy="proceed")

    # An advisory notification fallback records a hold and cannot route work.
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="notify-due", schedule_revision=1,
        policy_outcome="notify", work_id=review["work_id"], decision="hold",
        evaluated_at_ms=20)
    assert review["work_id"] not in {
        item["work_id"] for item in store.ready_work(intent_id)["items"]}
    with pytest.raises(OutcomeConflictError, match="not ready"):
        record_occurrence_reevaluation(
            store, intent_id, occurrence_id="proceed-due", schedule_revision=1,
            policy_outcome="proceed", work_id=review["work_id"],
            decision="admit", evaluated_at_ms=20)
    executor_calls = []
    executor = lambda attempt: (
        executor_calls.append(attempt["attempt_id"]) or WorkerResult("succeeded"))
    with pytest.raises(OutcomeConflictError, match="not ready"):
        recover_one_due_occurrence(
            store, intent_id,
            work_by_occurrence={"proceed-due": review["work_id"]},
            worker_ref="local-reviewer", executor=executor, now_ms=20)

    # Simulate downtime: replay the same journal before trying the due item.
    reopened = OutcomeStore(root)
    assert [item["occurrence_id"] for item in due_occurrences(
        reopened, intent_id, now_ms=20)["items"]] == ["proceed-due"]
    with pytest.raises(OutcomeConflictError, match="not ready"):
        record_occurrence_reevaluation(
            reopened, intent_id, occurrence_id="proceed-due", schedule_revision=1,
            policy_outcome="proceed", work_id=review["work_id"],
            decision="admit", evaluated_at_ms=20)
    with pytest.raises(OutcomeConflictError, match="not ready"):
        run_due_occurrence_once(
            reopened, intent_id, occurrence_id="proceed-due", schedule_revision=1,
            work_id=review["work_id"], worker_ref="local-reviewer",
            executor=executor, now_ms=20)
    assert reopened.materialize().attempts_for(intent_id) == []
    assert executor_calls == []

    # Only the exact gate decision and route selection make the child eligible.
    approved = reopened.record_decision(
        intent_id, "review-approval", "approved", revision_hash=revision,
        action_digest=action, target="branch")
    reopened.select_workflow_branch(
        intent_id, branch["work_id"], "approve",
        decision_ref=approved["decision_ref"])
    executed = run_due_occurrence_once(
        reopened, intent_id, occurrence_id="proceed-due", schedule_revision=1,
        work_id=review["work_id"], worker_ref="local-reviewer",
        executor=executor, now_ms=20)
    assert executed["status"] == "finished"
    assert executed["outcome"] == "succeeded"
    assert len(executor_calls) == 1
    replay = OutcomeStore(root)
    assert replay.materialize().attempts[executed["attempt_id"]].state == "terminal"


def test_due_occurrence_runs_one_local_attempt_and_replays_result(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    store.add_work(intent_id, "Run bounded local verification", work_id="verify")
    admit_occurrence(
        store, intent_id, occurrence_id="review-due", revision=1,
        scheduled_at_ms=10, policy="proceed")
    calls = []

    def execute(attempt):
        calls.append(attempt["attempt_id"])
        return WorkerResult("succeeded", evidence_refs=("local-check",),
                            detail="deterministic check passed")

    result = run_due_occurrence_once(
        store, intent_id, occurrence_id="review-due", schedule_revision=1,
        work_id="verify", worker_ref="local-worker", executor=execute,
        now_ms=20)

    assert result["status"] == "finished"
    assert result["outcome"] == "succeeded"
    assert len(calls) == 1
    replay = OutcomeStore(root)
    attempt = replay.materialize().attempts[result["attempt_id"]]
    assert attempt.state == "terminal"
    assert attempt.outcome == "succeeded"
    assert len(project_reevaluations(replay, intent_id)) == 1
    assert replay.materialize().records[-1].payload["kind"] == (
        "calendar.execution_result")

    duplicate = run_due_occurrence_once(
        replay, intent_id, occurrence_id="review-due", schedule_revision=1,
        work_id="verify", worker_ref="local-worker", executor=execute,
        now_ms=20)
    assert duplicate["status"] == "finished"
    assert duplicate["attempt_id"] == result["attempt_id"]
    assert duplicate["duplicate"] is True
    assert len(calls) == 1


def test_bounded_recovery_cycle_pages_backlog_over_restart(tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    for work_id in ("inspect-work", "work-b", "work-c"):
        store.add_work(intent_id, f"Run {work_id}", work_id=work_id)
    for occurrence_id, work_id, policy in (
        ("a-inspect", "inspect-work", "inspect"),
        ("b-proceed", "work-b", "proceed"),
        ("c-proceed", "work-c", "proceed"),
    ):
        admit_occurrence(
            store, intent_id, occurrence_id=occurrence_id, revision=1,
            scheduled_at_ms=10, policy=policy)

    calls: list[str] = []

    def execute(attempt):
        calls.append(attempt["work_id"])
        return WorkerResult("succeeded")

    first = run_local_recovery_cycle(
        store, intent_id,
        work_by_occurrence={
            "a-inspect": "inspect-work", "b-proceed": "work-b",
            "c-proceed": "work-c",
        },
        worker_ref="local-supervisor", executor=execute, now_ms=20,
        max_items=2, page_size=1)

    assert first["scanned"] == 2
    assert first["has_more"] is True
    assert first["next_after_occurrence_id"] == "b-proceed"
    assert len(first["executions"]) == 1
    assert calls == ["work-b"]

    reopened = OutcomeStore(root)
    second = run_local_recovery_cycle(
        reopened, intent_id,
        work_by_occurrence={
            "a-inspect": "inspect-work", "b-proceed": "work-b",
            "c-proceed": "work-c",
        },
        worker_ref="local-supervisor", executor=execute, now_ms=20,
        max_items=2, page_size=1,
        after_occurrence_id=first["next_after_occurrence_id"],
        snapshot_seq=first["snapshot_seq"],
    )

    assert second["scanned"] == 1
    assert second["has_more"] is False
    assert second["next_after_occurrence_id"] is None
    assert len(second["executions"]) == 1
    assert calls == ["work-b", "work-c"]


def test_local_supervisor_uses_injected_clock_and_stop_wait(tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Run at due time", work_id="verify")
    admit_occurrence(
        store, intent_id, occurrence_id="due-later", revision=1,
        scheduled_at_ms=15, policy="proceed")
    times = iter((10, 20))
    waits: list[int] = []
    calls: list[str] = []

    def wait(interval_ms: int) -> bool:
        waits.append(interval_ms)
        return len(waits) == 2

    result = supervise_local_occurrences(
        store, intent_id,
        work_by_occurrence={"due-later": work["work_id"]},
        worker_ref="test-supervisor",
        executor=lambda attempt: (
            calls.append(attempt["attempt_id"]) or WorkerResult("succeeded")),
        clock_ms=lambda: next(times),
        stop_requested=lambda: False,
        wait=wait,
        poll_interval_ms=25,
        max_cycles=5,
    )

    assert result["status"] == "stop_requested"
    assert result["cycles"] == 2
    assert len(result["executions"]) == 1
    assert waits == [25, 25]
    assert len(calls) == 1


def test_local_supervisor_cycle_limit_bounds_idle_polling(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    waits: list[int] = []
    ticks = iter((10, 20))
    result = supervise_local_occurrences(
        store, intent_id, work_by_occurrence={},
        worker_ref="test-supervisor", executor=lambda attempt: None,
        clock_ms=lambda: next(ticks), stop_requested=lambda: False,
        wait=lambda interval: waits.append(interval) or False,
        poll_interval_ms=5, max_cycles=2,
    )

    assert result["status"] == "cycle_limit"
    assert result["cycles"] == 2
    assert result["executions"] == []
    assert waits == [5]


def test_local_supervisor_stop_before_first_cycle_has_no_side_effects(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    injected: list[str] = []
    result = supervise_local_occurrences(
        store, intent_id, work_by_occurrence={},
        worker_ref="test-supervisor", executor=lambda attempt: injected.append("run"),
        clock_ms=lambda: injected.append("clock") or 10,
        stop_requested=lambda: True,
        wait=lambda interval: injected.append("wait") or False,
        max_cycles=3,
    )

    assert result["status"] == "stop_requested"
    assert result["cycles"] == 0
    assert result["executions"] == []
    assert injected == []


def test_local_supervisor_keeps_backlog_snapshot_across_cycles(tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    store, intent_id = _store(tmp_path / "repo")
    for work_id in ("first", "second", "new"):
        store.add_work(intent_id, f"Run {work_id}", work_id=work_id)
    for occurrence_id, work_id in (("a-first", "first"),
                                   ("b-second", "second")):
        admit_occurrence(
            store, intent_id, occurrence_id=occurrence_id, revision=1,
            scheduled_at_ms=1, policy="proceed")
    calls: list[str] = []

    def execute(attempt):
        calls.append(attempt["work_id"])
        if attempt["work_id"] == "first":
            admit_occurrence(
                store, intent_id, occurrence_id="aa-new", revision=1,
                scheduled_at_ms=1, policy="proceed")
        return WorkerResult("succeeded")

    result = supervise_local_occurrences(
        store, intent_id,
        work_by_occurrence={
            "a-first": "first", "aa-new": "new", "b-second": "second",
        },
        worker_ref="test-supervisor", executor=execute,
        clock_ms=lambda: 10, stop_requested=lambda: False,
        wait=lambda interval: False, max_cycles=2,
        max_items_per_cycle=1, page_size=1,
    )

    assert result["status"] == "cycle_limit"
    assert result["cycles"] == 2
    assert calls == ["first", "second"]


def test_local_supervisor_resumes_bounded_backlog_after_restart(tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    for work_id in ("first", "second"):
        store.add_work(intent_id, f"Run {work_id}", work_id=work_id)
        admit_occurrence(
            store, intent_id, occurrence_id=f"{work_id}-occurrence", revision=1,
            scheduled_at_ms=1, policy="proceed")
    calls: list[str] = []

    def execute(attempt):
        calls.append(attempt["work_id"])
        return WorkerResult("succeeded")

    first = supervise_local_occurrences(
        store, intent_id,
        work_by_occurrence={
            "first-occurrence": "first", "second-occurrence": "second"},
        worker_ref="first-supervisor", executor=execute,
        clock_ms=lambda: 10, stop_requested=lambda: False,
        wait=lambda interval: False, max_cycles=1,
        max_items_per_cycle=1, page_size=1,
    )

    assert first["status"] == "cycle_limit"
    assert first["next_after_occurrence_id"] == "first-occurrence"
    assert first["snapshot_seq"] is not None
    assert calls == ["first"]

    reopened = OutcomeStore(root)
    second = supervise_local_occurrences(
        reopened, intent_id,
        work_by_occurrence={
            "first-occurrence": "first", "second-occurrence": "second"},
        worker_ref="replacement-supervisor", executor=execute,
        clock_ms=lambda: 10, stop_requested=lambda: False,
        wait=lambda interval: False, max_cycles=1,
        max_items_per_cycle=1, page_size=1,
        after_occurrence_id=first["next_after_occurrence_id"],
        snapshot_seq=first["snapshot_seq"],
    )

    assert second["status"] == "cycle_limit"
    assert second["next_after_occurrence_id"] is None
    assert second["snapshot_seq"] is None
    assert calls == ["first", "second"]


def test_occurrence_runner_refuses_gates_non_proceed_and_superseded_schedule(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Review", work_id="review")
    admit_occurrence(
        store, intent_id, occurrence_id="notify-only", revision=1,
        scheduled_at_ms=1, policy="notify")
    admit_occurrence(
        store, intent_id, occurrence_id="rescheduled", revision=1,
        scheduled_at_ms=1, policy="proceed")
    admit_occurrence(
        store, intent_id, occurrence_id="rescheduled", revision=2,
        scheduled_at_ms=2, policy="proceed")
    invoked = []
    executor = lambda attempt: (invoked.append(attempt) or WorkerResult("succeeded"))

    with pytest.raises(OutcomeConflictError, match="only a proceed"):
        run_due_occurrence_once(
            store, intent_id, occurrence_id="notify-only", schedule_revision=1,
            work_id=work["work_id"], worker_ref="local-worker",
            executor=executor, now_ms=2)
    with pytest.raises(OutcomeStaleError, match="missing or superseded"):
        run_due_occurrence_once(
            store, intent_id, occurrence_id="rescheduled", schedule_revision=1,
            work_id=work["work_id"], worker_ref="local-worker",
            executor=executor, now_ms=2)
    assert invoked == []


def test_due_occurrence_executor_entry_is_single_claim_across_callers(
        tmp_path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    store.add_work(intent_id, "Run bounded local verification", work_id="verify")
    admit_occurrence(
        store, intent_id, occurrence_id="concurrent-due", revision=1,
        scheduled_at_ms=10, policy="proceed")
    entered = Event()
    release = Event()
    calls = []

    def execute(attempt):
        calls.append(attempt["attempt_id"])
        entered.set()
        assert release.wait(3)
        return WorkerResult("succeeded")

    args = dict(
        occurrence_id="concurrent-due", schedule_revision=1,
        work_id="verify", worker_ref="same-local-worker", executor=execute,
        now_ms=20)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run_due_occurrence_once, store, intent_id, **args)
        assert entered.wait(3)
        second = pool.submit(
            run_due_occurrence_once, OutcomeStore(root), intent_id, **args)
        second_result = second.result(timeout=3)
        assert second_result["status"] == "in_progress"
        release.set()
        first_result = first.result(timeout=3)

    assert first_result["status"] == "finished"
    assert len(calls) == 1


def test_claimed_executor_crash_window_reopens_as_in_progress_without_rerun(
        tmp_path) -> None:
    import hashlib

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    store.add_work(intent_id, "Run bounded local verification", work_id="verify")
    admit_occurrence(
        store, intent_id, occurrence_id="crash-window", revision=1,
        scheduled_at_ms=10, policy="proceed")
    admission = record_occurrence_reevaluation(
        store, intent_id, occurrence_id="crash-window", schedule_revision=1,
        policy_outcome="proceed", work_id="verify", decision="admit",
        evaluated_at_ms=20)
    revision_hash = store.materialize().intent(intent_id).revision_hash
    digest = hashlib.sha256(
        "\0".join((intent_id, "crash-window", "1", "verify")).encode()
    ).hexdigest()
    attempt = store.start_attempt(
        intent_id, "verify", worker_ref="local-worker",
        assignment_ref="calendar:crash-window:1",
        idempotency_key=f"calendar-attempt:{digest}")
    store.append_event(
        intent_id, "calendar.execution_started", {
            "schema": "ozagia.outcomes.calendar_execution_started.v1",
            "occurrence_id": "crash-window",
            "schedule_revision": 1,
            "intent_revision_hash": revision_hash,
            "work_id": "verify",
            "attempt_id": attempt["attempt_id"],
        }, causation_id=admission["event_ref"],
        expected_revision_hash=revision_hash,
        idempotency_key=f"calendar-executor-start:{digest}")

    from ozagia.core.outcomes.worker import WorkerResult
    calls = []
    reopened = OutcomeStore(root)
    resumed = run_due_occurrence_once(
        reopened, intent_id, occurrence_id="crash-window", schedule_revision=1,
        work_id="verify", worker_ref="local-worker",
        executor=lambda value: (calls.append(value) or WorkerResult("succeeded")),
        now_ms=20)

    assert resumed["status"] == "in_progress"
    assert resumed["attempt_id"] == attempt["attempt_id"]
    assert calls == []
    assert reopened.materialize().attempts[attempt["attempt_id"]].state == "running"


def test_injected_executor_failure_is_uncertain_and_not_reexecuted_after_reopen(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    store.add_work(intent_id, "Run bounded local verification", work_id="verify")
    admit_occurrence(
        store, intent_id, occurrence_id="failure-window", revision=1,
        scheduled_at_ms=10, policy="proceed")
    calls = []

    def fail(attempt):
        calls.append(attempt["attempt_id"])
        raise RuntimeError("injected local executor failure")

    failed = run_due_occurrence_once(
        store, intent_id, occurrence_id="failure-window", schedule_revision=1,
        work_id="verify", worker_ref="local-worker", executor=fail, now_ms=20)
    assert failed["outcome"] == "uncertain"
    assert len(calls) == 1
    replay = OutcomeStore(root)
    retry = run_due_occurrence_once(
        replay, intent_id, occurrence_id="failure-window", schedule_revision=1,
        work_id="verify", worker_ref="local-worker", executor=fail, now_ms=20)
    assert retry["status"] == "finished"
    assert retry["outcome"] == "uncertain"
    assert retry["attempt_id"] == failed["attempt_id"]
    assert len(calls) == 1
