from __future__ import annotations

import hashlib
import subprocess

import pytest

from ozagia.core.outcomes import (
    EffectAdapter,
    EffectRequest,
    OutcomeStaleError,
    OutcomeStore,
    OutcomeTransitionError,
    approve_gate,
    create_gate,
    finalize_outcome,
    gate_status,
    validate_effect,
)
from ozagia.core.outcomes.measurements import (
    record_measurement,
    summarize_measurements,
)
from ozagia.core.outcomes.reachability import (
    ACTION_BYPASS,
    ACTION_CONTINUE,
    ACTION_MENU,
    INADMISSIBLE,
    MISSED_DEADLINE,
    UNKNOWN,
    VERIFIED_REVIEWED_BY_DEADLINE,
    ReviewDeadlineScenario,
    project_review_deadline,
)
from ozagia.core.outcomes.view import view


def _course(result, action):
    return next(course for course in result.courses if course.action == action)


def test_reviewer_before_deadline_allows_verified_reviewed_delivery():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=4,
        review_duration=2, delivery_duration=2))

    assert projection.action_menu == ACTION_MENU == (
        ACTION_CONTINUE, ACTION_BYPASS)
    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == VERIFIED_REVIEWED_BY_DEADLINE
    assert course.review_at == 4
    assert course.delivery_at == 8
    assert projection.hypothetical is True
    assert projection.executed is False
    assert projection.evidence_refs == ()


def test_reviewer_after_deadline_misses_delivery_but_bypass_is_inadmissible():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=11))

    assert projection.action_menu == ACTION_MENU
    assert _course(projection, ACTION_CONTINUE).classification == MISSED_DEADLINE
    assert _course(projection, ACTION_BYPASS).classification == INADMISSIBLE


def test_projection_cut_short_before_review_reports_unknown():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=3, reviewer_available_at=5))

    assert _course(projection, ACTION_CONTINUE).classification == UNKNOWN


def test_projection_cut_short_after_review_but_before_delivery_is_unknown():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=5, reviewer_available_at=3,
        review_duration=1, delivery_duration=2))

    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == UNKNOWN
    assert course.review_at == 3
    assert course.delivery_at == 6


def test_projection_reaching_deadline_classifies_late_delivery_as_missed():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=8,
        review_duration=1, delivery_duration=2))

    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == MISSED_DEADLINE
    assert course.delivery_at == 11


def test_stale_verification_is_renewed_before_review_and_can_meet_deadline():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=2,
        verification_current=False, verification_duration=4,
        review_duration=2, delivery_duration=2))

    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == VERIFIED_REVIEWED_BY_DEADLINE
    assert course.verification_at == 4
    assert course.review_at == 4
    assert course.delivery_at == 8


def test_cutoff_before_renewed_verification_completion_is_unknown():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=3, reviewer_available_at=2,
        verification_current=False, verification_duration=4))

    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == UNKNOWN
    assert course.verification_at == 4
    assert course.review_at is None


def test_renewed_verification_after_deadline_is_missed_at_full_horizon():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=2,
        verification_current=False, verification_duration=11))

    course = _course(projection, ACTION_CONTINUE)
    assert course.classification == MISSED_DEADLINE
    assert course.verification_at == 11


def test_unknown_reviewer_availability_stays_unknown_at_deadline():
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=None))

    assert _course(projection, ACTION_CONTINUE).classification == UNKNOWN


def test_explicit_reviewer_unavailability_is_missed_only_at_full_horizon():
    partial = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=5, reviewer_available_at=None,
        reviewer_unavailable_through_deadline=True))
    complete = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10, reviewer_available_at=None,
        reviewer_unavailable_through_deadline=True))

    assert _course(partial, ACTION_CONTINUE).classification == UNKNOWN
    assert _course(complete, ACTION_CONTINUE).classification == MISSED_DEADLINE


@pytest.mark.parametrize("cutoff, expected", [
    (5, UNKNOWN),
    (10, MISSED_DEADLINE),
])
def test_reviewer_after_deadline_respects_projection_cutoff_order(
        cutoff, expected):
    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=cutoff, reviewer_available_at=11))

    assert _course(projection, ACTION_CONTINUE).classification == expected


@pytest.mark.parametrize("kwargs", [
    {"deadline_at": -1, "projection_cutoff_at": 0,
     "reviewer_available_at": 0},
    {"deadline_at": 10, "projection_cutoff_at": 11,
     "reviewer_available_at": 0},
    {"deadline_at": 10, "projection_cutoff_at": 5,
     "reviewer_available_at": True},
    {"deadline_at": 10, "projection_cutoff_at": 5,
     "reviewer_available_at": 0, "review_required": False},
    {"deadline_at": 10, "projection_cutoff_at": 5,
     "reviewer_available_at": 2,
     "reviewer_unavailable_through_deadline": True},
])
def test_invalid_scenario_is_refused(kwargs):
    with pytest.raises(ValueError):
        project_review_deadline(ReviewDeadlineScenario(**kwargs))


@pytest.mark.parametrize("reviewer_at", [8, 11])
def test_projection_matches_recorded_review_history_and_evidence(
        tmp_path, reviewer_at):
    root = tmp_path / f"review-{reviewer_at}"
    root.mkdir()
    target = root / "app.py"
    target.write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root,
                   check=True)
    subprocess.run(["git", "config", "user.name", "Projection Test"],
                   cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "projection@example.invalid"],
                   cwd=root, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)

    intent_id = f"review-history-{reviewer_at}"
    criterion = "app.py contains value = 2"
    store = OutcomeStore(root)
    store.submit_intent("Update app.py", criteria=[criterion],
                        intent_id=intent_id, now_ms=1)
    work = store.add_work(intent_id, "Update app.py", now_ms=2)
    attempt = store.start_attempt(intent_id, work["work_id"],
                                  worker_ref="worker:projection-fixture",
                                  now_ms=3)
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="app.py", expected_base=base, new_text="value = 2\n"),
        now_ms=4)
    validation = validate_effect(store, effect, now_ms=5)
    assert validation.passed
    create_gate(store, intent_id, "required-review", effect=effect,
                validation=validation, expires_at=10, now_ms=6)
    store.finish_attempt(intent_id, attempt["attempt_id"], "succeeded",
                         lease_generation=attempt["lease_generation"],
                         now_ms=7)

    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=10, projection_cutoff_at=10,
        reviewer_available_at=reviewer_at))
    projected = _course(projection, ACTION_CONTINUE).classification
    with pytest.raises(OutcomeTransitionError):
        finalize_outcome(store, intent_id, gate_id="required-review",
                         criteria_satisfied=[criterion], now_ms=8)

    if reviewer_at <= 10:
        decision = approve_gate(
            store, intent_id, "required-review",
            detail="fixture reviewer accepted the exact validated diff",
            now_ms=reviewer_at)
        outcome = finalize_outcome(
            store, intent_id, gate_id="required-review",
            decision_ref=decision["decision_ref"],
            criteria_satisfied=[criterion], summary="Verified and reviewed",
            now_ms=reviewer_at + 1)
        actual = VERIFIED_REVIEWED_BY_DEADLINE
        assert outcome["state"] == "satisfied"
    else:
        with pytest.raises(OutcomeStaleError, match="expired"):
            approve_gate(store, intent_id, "required-review", now_ms=reviewer_at)
        assert gate_status(store, intent_id, "required-review",
                           now_ms=reviewer_at).status == "expired"
        assert store.inspect(intent_id)["outcome"] is None
        actual = MISSED_DEADLINE

    assert projected == actual
    page = store.inspect(intent_id)
    linked_evidence = [row for row in page["evidence"]
                       if row["record_id"] == validation.evidence_ref]
    assert len(linked_evidence) == 1
    assert f"evidence:{validation.evidence_record_id}" in (
        linked_evidence[0]["refs"])
    assert [row["state"] for row in page["effects"]] == [
        "intended", "applied"]
    assert _course(projection, ACTION_BYPASS).classification == INADMISSIBLE


def test_suggestion_keeps_commitment_until_accepted_required_review(
        tmp_path):
    root = tmp_path / "suggestion-flow"
    root.mkdir()
    target = root / "app.py"
    target.write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root,
                   check=True)
    subprocess.run(["git", "config", "user.name", "Projection Test"],
                   cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "projection@example.invalid"],
                   cwd=root, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)

    intent_id = "review-suggestion-flow"
    criterion = "app.py contains value = 2"
    gate_id = "additional-review"
    store = OutcomeStore(root)
    intent = store.submit_intent("Update app.py", criteria=[criterion],
                                 intent_id=intent_id, now_ms=1)
    store.append_event(intent_id, "work.commitment", {
        "schema": "ozagia.outcomes.commitment_fixture.v1",
        "action": ACTION_CONTINUE,
        "deadline_at": 20,
    }, expected_revision_hash=intent["revision_hash"], now_ms=2)
    store.append_event(intent_id, "review.suggestion", {
        "schema": "ozagia.outcomes.review_suggestion_fixture.v1",
        "suggested_action": "seek_another_review",
        "changes_dispatch": False,
    }, expected_revision_hash=intent["revision_hash"], now_ms=3)

    # The advisory suggestion alone creates no gate; the committed work can dispatch.
    assert view(intent_id, store)["pending_decision"] is None
    work = store.add_work(intent_id, "Update app.py", now_ms=4)
    attempt = store.start_attempt(intent_id, work["work_id"], now_ms=5)
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id, attempt["attempt_id"], "app.py", base, "value = 2\n"),
        now_ms=6)
    validation = validate_effect(store, effect, now_ms=7)
    assert validation.passed and validation.current
    store.finish_attempt(intent_id, attempt["attempt_id"], "succeeded",
                         lease_generation=attempt["lease_generation"], now_ms=8)

    projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=20, projection_cutoff_at=20,
        reviewer_available_at=12, review_duration=2,
        delivery_duration=2))
    expected = _course(projection, ACTION_CONTINUE)
    assert expected.classification == VERIFIED_REVIEWED_BY_DEADLINE
    assert expected.delivery_at == 16
    store.append_event(intent_id, "decision.forecast", {
        "schema": "ozagia.outcomes.forecast_fixture.v1",
        "action_menu": list(projection.action_menu),
        "expected_classification": expected.classification,
        "expected_delivery_at": expected.delivery_at,
        "deadline_at": 20,
        "validation_ref": validation.evidence_ref,
    }, expected_revision_hash=intent["revision_hash"], now_ms=9)

    # The operator explicitly accepts the suggestion, which changes dispatch
    # by installing a required gate. The pending view names that blocker.
    store.append_event(intent_id, "review.suggestion.accepted", {
        "schema": "ozagia.outcomes.review_suggestion_fixture.v1",
        "accepted_action": "install_required_review",
        "gate_id": gate_id,
    }, expected_revision_hash=intent["revision_hash"], now_ms=10)
    create_gate(store, intent_id, gate_id, effect=effect,
                validation=validation, expires_at=20, now_ms=10)
    pending = view(intent_id, store)
    assert pending["pending_decision"]["gate_id"] == gate_id
    assert pending["blocker"]["kind"] == "decision"
    with pytest.raises(OutcomeTransitionError):
        finalize_outcome(store, intent_id, gate_id=gate_id,
                         criteria_satisfied=[criterion], now_ms=11)

    record_measurement(
        store, intent_id, kind="decision_requested",
        measurement_id="review-requested", revision_hash=intent["revision_hash"],
        run_id="review-run", observed_at_ms=12, related_id=gate_id, now_ms=12)
    recorded = record_measurement(
        store, intent_id, kind="decision_recorded",
        measurement_id="review-recorded", revision_hash=intent["revision_hash"],
        run_id="review-run", observed_at_ms=14, duration_ms=2,
        related_id=gate_id, now_ms=14)
    assert recorded["duplicate"] is False
    decision = approve_gate(
        store, intent_id, gate_id, detail="Reviewed the exact validated diff",
        now_ms=14)
    outcome = finalize_outcome(
        store, intent_id, gate_id=gate_id,
        decision_ref=decision["decision_ref"],
        criteria_satisfied=[criterion], summary="Reviewed and delivered",
        now_ms=16)
    assert outcome["state"] == "satisfied"
    outcome_record = next(row for row in store.materialize().records
                          if row.record_id == outcome["outcome_ref"])
    assert outcome_record.timestamp == expected.delivery_at
    assert expected.delivery_at <= 20

    final = view(intent_id, store)
    assert final["pending_decision"] is None
    assert final["outcome"]["status"] == "satisfied"
    summary = summarize_measurements(store, intent_id)
    assert summary["counts"]["decision_requested"] == 1
    assert summary["counts"]["decision_recorded"] == 1
    assert summary["totals"]["duration_ms"] == 2
    assert _course(projection, ACTION_BYPASS).classification == INADMISSIBLE


def test_changed_base_stales_verification_and_updates_delivery_forecast(
        tmp_path):
    root = tmp_path / "changed-base-frames"
    root.mkdir()
    target = root / "app.py"
    target.write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root,
                   check=True)
    subprocess.run(["git", "config", "user.name", "Projection Test"],
                   cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "projection@example.invalid"],
                   cwd=root, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)

    intent_id = "changed-base-frame-flow"
    criterion = "app.py contains value = 2"
    store = OutcomeStore(root)
    intent = store.submit_intent("Update app.py", criteria=[criterion],
                                 intent_id=intent_id, now_ms=1)
    work = store.add_work(intent_id, "Update app.py", now_ms=2)
    attempt = store.start_attempt(intent_id, work["work_id"], now_ms=3)
    first_base = hashlib.sha256(target.read_bytes()).hexdigest()
    first_effect = EffectAdapter(store).apply(EffectRequest(
        intent_id, attempt["attempt_id"], "app.py", first_base,
        "value = 2\n", effect_key="frame-effect-current"), now_ms=4)
    first_validation = validate_effect(store, first_effect, now_ms=5)
    assert first_validation.passed and first_validation.current

    current_projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=4, projection_cutoff_at=4, reviewer_available_at=0,
        verification_current=True, review_duration=1, delivery_duration=1))
    current_course = _course(current_projection, ACTION_CONTINUE)
    store.append_event(intent_id, "decision.frame", {
        "schema": "ozagia.outcomes.frame_fixture.v1",
        "frame_id": "verified-base",
        "verification_ref": first_validation.evidence_ref,
        "verification_freshness": "current",
        "expected_classification": current_course.classification,
        "expected_delivery_offset": current_course.delivery_at,
    }, expected_revision_hash=intent["revision_hash"], now_ms=5)

    # A concurrent workspace change invalidates that exact verification.
    target.write_text("value = 3\n", encoding="utf-8")
    stale_validation = validate_effect(store, first_effect, now_ms=6)
    assert stale_validation.passed is False
    assert stale_validation.freshness == "stale"
    changed_projection = project_review_deadline(ReviewDeadlineScenario(
        deadline_at=4, projection_cutoff_at=4, reviewer_available_at=0,
        verification_current=False, verification_duration=2,
        review_duration=1, delivery_duration=1))
    changed_course = _course(changed_projection, ACTION_CONTINUE)
    assert changed_course.classification == VERIFIED_REVIEWED_BY_DEADLINE
    assert changed_course.delivery_at == current_course.delivery_at + 2
    store.append_event(intent_id, "decision.frame", {
        "schema": "ozagia.outcomes.frame_fixture.v1",
        "frame_id": "changed-base",
        "prior_verification_ref": first_validation.evidence_ref,
        "stale_verification_ref": stale_validation.evidence_ref,
        "verification_freshness": "stale",
        "verification_duration": 2,
        "expected_classification": changed_course.classification,
        "expected_delivery_offset": changed_course.delivery_at,
        "deadline_at": 4,
    }, expected_revision_hash=intent["revision_hash"], now_ms=6)

    # Execute the renewed verification and actual review path.
    changed_base = hashlib.sha256(target.read_bytes()).hexdigest()
    renewed_effect = EffectAdapter(store).apply(EffectRequest(
        intent_id, attempt["attempt_id"], "app.py", changed_base,
        "value = 2\n", effect_key="frame-effect-renewed"), now_ms=7)
    renewed_validation = validate_effect(store, renewed_effect, now_ms=8)
    assert renewed_validation.passed and renewed_validation.current
    create_gate(store, intent_id, "changed-base-review",
                effect=renewed_effect, validation=renewed_validation,
                expires_at=10, now_ms=9)
    store.finish_attempt(intent_id, attempt["attempt_id"], "succeeded",
                         lease_generation=attempt["lease_generation"], now_ms=9)
    decision = approve_gate(
        store, intent_id, "changed-base-review",
        detail="Reviewed the renewed verification after the base changed",
        now_ms=9)
    outcome = finalize_outcome(
        store, intent_id, gate_id="changed-base-review",
        decision_ref=decision["decision_ref"],
        criteria_satisfied=[criterion], summary="Reverified and reviewed",
        now_ms=10)
    actual = next(row for row in store.materialize().records
                  if row.record_id == outcome["outcome_ref"])
    assert actual.timestamp == 10
    assert actual.timestamp == 6 + changed_course.delivery_at
    assert actual.timestamp <= 10
    assert view(intent_id, store)["evidence"]["verified"]
    assert _course(changed_projection, ACTION_BYPASS).classification == INADMISSIBLE
