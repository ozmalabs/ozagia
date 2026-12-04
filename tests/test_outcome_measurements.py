from __future__ import annotations

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.measurements import (
    EVENT_TYPE,
    derive_forecast_observations,
    record_measurement,
    summarize_measurements,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.outcomes_cli import main as outcomes_main


def setup_store(tmp_path):
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent("Complete the planned work", intent_id="plan-1")
    return store, intent["revision_hash"]


def record(store, revision, kind, measurement_id, **kwargs):
    run_id = kwargs.pop("run_id", "run-1")
    observed_at_ms = kwargs.pop("observed_at_ms", 100)
    return record_measurement(
        store, "plan-1", kind=kind, measurement_id=measurement_id,
        revision_hash=revision, run_id=run_id, observed_at_ms=observed_at_ms,
        **kwargs,
    )


def test_measurements_are_journal_events_and_summary_is_replayed(tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "run_started", "m-start")
    record(store, revision, "decision_requested", "m-request", related_id="decision-1")
    record(store, revision, "decision_recorded", "m-decision", related_id="decision-1")
    record(store, revision, "interruption", "m-interrupt")
    record(store, revision, "resume", "m-resume")
    record(store, revision, "rescue_steering", "m-rescue", related_id="decision-1")
    record(store, revision, "run_finished", "m-finish", duration_ms=1250,
           input_tokens=20, output_tokens=30, cost_microusd=7)

    restarted = OutcomeStore(tmp_path)
    summary = summarize_measurements(restarted, "plan-1")
    assert summary["counts"]["run_started"] == 1
    assert summary["counts"]["run_finished"] == 1
    assert summary["counts"]["rescue_steering"] == 1
    assert summary["totals"] == {
        "duration_ms": 1250, "input_tokens": 20,
        "output_tokens": 30, "cost_microusd": 7,
    }
    records = restarted.follow(intent_id="plan-1", event_type="event.appended")["records"]
    assert sum(row["payload"]["kind"] == EVENT_TYPE for row in records) == 7


def test_operator_attention_is_separate_from_elapsed_run_time(tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "run_finished", "elapsed", duration_ms=12_000)
    record(store, revision, "operator_attention", "attention-a",
           duration_ms=3_000)
    record(store, revision, "operator_attention", "attention-b",
           duration_ms=1_500)

    summary = summarize_measurements(OutcomeStore(tmp_path), "plan-1")
    assert summary["counts"]["operator_attention"] == 2
    assert summary["operator_attention_ms"] == 4_500
    assert summary["totals"]["duration_ms"] == 12_000


def test_operator_attention_requires_direct_duration(tmp_path):
    store, revision = setup_store(tmp_path)
    with pytest.raises(OutcomeValidationError, match="directly observed"):
        record(store, revision, "operator_attention", "attention-missing")
    with pytest.raises(OutcomeValidationError, match="24 hours"):
        record(store, revision, "operator_attention", "attention-too-long",
               duration_ms=24 * 60 * 60 * 1000 + 1)


def test_resume_to_first_useful_action_is_derived_from_linked_timestamps(
        tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "interruption", "interrupt-1",
           observed_at_ms=900)
    record(store, revision, "resume", "resume-1", observed_at_ms=1_000)
    record(store, revision, "first_useful_action", "useful-1",
           observed_at_ms=2_750, related_id="resume-1")
    record(store, revision, "operator_attention", "attention-1",
           observed_at_ms=2_800, duration_ms=500)

    summary = summarize_measurements(OutcomeStore(tmp_path), "plan-1")
    assert summary["resume_to_first_useful_action"] == {
        "count": 1,
        "observations": [{
            "run_id": "run-1", "resume_measurement_id": "resume-1",
            "first_useful_action_measurement_id": "useful-1",
            "elapsed_ms": 1_750,
        }],
        "interpretation": (
            "elapsed wall time from operator-recorded resume to first "
            "useful action; not active attention time"),
    }
    assert summary["operator_attention_ms"] == 500


@pytest.mark.parametrize("kwargs,expected_error", [
    ({"run_id": "other-run", "observed_at_ms": 120,
      "related_id": "resume-1"}, OutcomeNotFoundError),
    ({"run_id": "run-1", "observed_at_ms": 90,
      "related_id": "resume-1"}, OutcomeValidationError),
    ({"run_id": "run-1", "observed_at_ms": 120,
      "related_id": "missing-resume"}, OutcomeNotFoundError),
    ({"run_id": "run-1", "observed_at_ms": 120,
      "related_id": "resume-1", "duration_ms": 30}, OutcomeValidationError),
])
def test_first_useful_action_requires_valid_resume_link_and_timestamp(
        tmp_path, kwargs, expected_error):
    store, revision = setup_store(tmp_path)
    record(store, revision, "resume", "resume-1", run_id="run-1",
           observed_at_ms=100)
    with pytest.raises(expected_error):
        record(store, revision, "first_useful_action", "useful-invalid",
               **kwargs)


def test_resume_has_at_most_one_first_useful_action_but_retry_is_idempotent(
        tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "resume", "resume-1", observed_at_ms=100)
    first = record(store, revision, "first_useful_action", "useful-1",
                   observed_at_ms=120, related_id="resume-1")
    duplicate = record(store, revision, "first_useful_action", "useful-1",
                       observed_at_ms=120, related_id="resume-1")
    assert first["duplicate"] is False
    assert duplicate["duplicate"] is True
    with pytest.raises(OutcomeConflictError, match="already has"):
        record(store, revision, "first_useful_action", "useful-2",
               observed_at_ms=130, related_id="resume-1")


def test_first_useful_action_cannot_cross_revision(tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "resume", "resume-old", observed_at_ms=100)
    revised = store.revise_intent("plan-1", "Complete revised work")
    with pytest.raises(OutcomeNotFoundError, match="same run and revision"):
        record(store, revised["revision_hash"], "first_useful_action", "useful-new",
               observed_at_ms=130, related_id="resume-old")


def test_measurement_summary_cli_displays_resumption_interval(
        tmp_path, capsys):
    store, revision = setup_store(tmp_path)
    record(store, revision, "resume", "resume-cli", observed_at_ms=100)
    record(store, revision, "first_useful_action", "useful-cli",
           observed_at_ms=175, related_id="resume-cli")

    exit_code = outcomes_main([
        "measurement", "summary", "--intent", "plan-1",
        "--root", str(tmp_path),
    ])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "resume-cli → useful-cli: 75 ms elapsed wall time" in output


def test_perceived_cognitive_load_is_context_linked_and_descriptive(tmp_path):
    store, revision = setup_store(tmp_path)
    store.add_work("plan-1", "Review the change", work_id="review-work")
    record(
        store, revision, "perceived_cognitive_load", "load-review",
        run_id="run-1", observed_at_ms=120, related_id="review-work",
        rating=6, work_context="review")
    record(
        store, revision, "perceived_cognitive_load", "load-recovery",
        run_id="run-1", observed_at_ms=140, related_id="review-work",
        rating=4, work_context="recovery")
    record(store, revision, "operator_attention", "attention-review",
           duration_ms=500, observed_at_ms=150)

    summary = summarize_measurements(OutcomeStore(tmp_path), "plan-1")
    assert summary["counts"]["perceived_cognitive_load"] == 2
    assert summary["operator_attention_ms"] == 500
    assert summary["perceived_cognitive_load"] == {
        "count": 2,
        "rating_distribution": {
            "1": 0, "2": 0, "3": 0, "4": 1, "5": 0, "6": 1, "7": 0,
        },
        "context_counts": {
            "implementation": 0, "other": 0, "planning": 0,
            "recovery": 1, "review": 1,
        },
        "observations": [
            {"measurement_id": "load-review", "run_id": "run-1",
             "related_id": "review-work", "observed_at_ms": 120,
             "work_context": "review", "rating": 6},
            {"measurement_id": "load-recovery", "run_id": "run-1",
             "related_id": "review-work", "observed_at_ms": 140,
             "work_context": "recovery", "rating": 4},
        ],
        "interpretation": (
            "descriptive self-ratings linked to work context; no mean, "
            "causal or productivity estimate is implied"),
    }


@pytest.mark.parametrize("kwargs", [
    {"rating": 0, "work_context": "review", "related_id": "work"},
    {"rating": 8, "work_context": "review", "related_id": "work"},
    {"rating": True, "work_context": "review", "related_id": "work"},
    {"rating": 4, "work_context": "other text", "related_id": "work"},
    {"rating": 4, "work_context": "review"},
])
def test_perceived_cognitive_load_rejects_invalid_capture_context(
        tmp_path, kwargs):
    store, revision = setup_store(tmp_path)
    store.add_work("plan-1", "Review the change", work_id="work")
    with pytest.raises(OutcomeValidationError):
        record(store, revision, "perceived_cognitive_load", "load-invalid",
               **kwargs)


def test_perceived_cognitive_load_requires_related_same_intent_work_or_attempt(
        tmp_path):
    store, revision = setup_store(tmp_path)
    with pytest.raises(OutcomeNotFoundError, match="work or an attempt"):
        record(store, revision, "perceived_cognitive_load", "load-wrong-intent",
               related_id="missing-work", rating=3, work_context="planning")


def test_perceived_cognitive_load_can_reference_same_intent_attempt(tmp_path):
    store, revision = setup_store(tmp_path)
    store.add_work("plan-1", "Review the change", work_id="review-work")
    attempt = store.start_attempt(
        "plan-1", "review-work", attempt_id="review-attempt")
    record(store, revision, "perceived_cognitive_load", "load-attempt",
           related_id=attempt["attempt_id"], rating=5,
           work_context="implementation")
    summary = summarize_measurements(OutcomeStore(tmp_path), "plan-1")
    assert summary["perceived_cognitive_load"]["observations"] == [{
        "measurement_id": "load-attempt", "run_id": "run-1",
        "related_id": "review-attempt", "observed_at_ms": 100,
        "work_context": "implementation", "rating": 5,
    }]


def test_perceived_cognitive_load_rejects_other_measurement_kind_fields(
        tmp_path):
    store, revision = setup_store(tmp_path)
    with pytest.raises(OutcomeValidationError, match="only to"):
        record(store, revision, "run_started", "load-misapplied",
               rating=3, work_context="planning")


def test_stable_idempotency_and_revision_pin(tmp_path):
    store, revision = setup_store(tmp_path)
    first = record(store, revision, "run_started", "same-id")
    duplicate = record(store, revision, "run_started", "same-id")
    assert first["event_ref"] == duplicate["event_ref"]
    assert duplicate["duplicate"] is True

    revised = store.revise_intent("plan-1", "Complete the revised work")
    with pytest.raises(OutcomeStaleError):
        record(store, revision, "run_started", "stale-id")
    assert revised["revision_hash"] != revision


@pytest.mark.parametrize("kwargs", [
    {"duration_ms": True},
    {"input_tokens": -1},
    {"cost_microusd": 10_000_000_001},
])
def test_rejects_malformed_or_out_of_bound_numbers(tmp_path, kwargs):
    store, revision = setup_store(tmp_path)
    metrics = {"duration_ms": 1, **kwargs}
    with pytest.raises(OutcomeValidationError):
        record(store, revision, "run_finished", "bad", **metrics)


@pytest.mark.parametrize("data", [
    {"schema": "unknown", "kind": "run_started",
     "measurement_id": "bad-schema", "run_id": "run-1",
     "observed_at_ms": 100},
    {"schema": "ozagia.outcomes.operator_measurement.v1",
     "kind": "unknown", "measurement_id": "bad-kind",
     "run_id": "run-1", "observed_at_ms": 100},
])
def test_summary_rejects_unknown_measurement_schema_or_kind(tmp_path, data):
    store, revision = setup_store(tmp_path)
    store.append_event(
        "plan-1", EVENT_TYPE, data, expected_revision_hash=revision,
        idempotency_key="raw-measurement")

    with pytest.raises(OutcomeValidationError, match="journaled measurement"):
        summarize_measurements(store, "plan-1")


def test_summary_rejects_duplicate_raw_measurement_ids(tmp_path):
    store, revision = setup_store(tmp_path)
    data = {
        "schema": "ozagia.outcomes.operator_measurement.v1",
        "kind": "run_started", "measurement_id": "duplicate-measurement",
        "run_id": "run-1", "observed_at_ms": 100,
    }
    store.append_event(
        "plan-1", EVENT_TYPE, data, expected_revision_hash=revision,
        idempotency_key="raw-measurement-one")
    store.append_event(
        "plan-1", EVENT_TYPE, {**data, "observed_at_ms": 101},
        expected_revision_hash=revision,
        idempotency_key="raw-measurement-two")

    with pytest.raises(OutcomeConflictError, match="duplicate measurement_id"):
        summarize_measurements(store, "plan-1")


def test_summary_accepts_legacy_measurement_without_revision_hash(tmp_path):
    store, revision = setup_store(tmp_path)
    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "run_started", "measurement_id": "legacy-start",
            "run_id": "legacy-run", "observed_at_ms": 100,
        }, expected_revision_hash=revision,
        idempotency_key="legacy-measurement")

    assert summarize_measurements(store, "plan-1")["counts"]["run_started"] == 1


@pytest.mark.parametrize("measurement_data", [
    {"revision_hash": "f" * 64},
    {"unexpected_field": "unsupported"},
])
def test_summary_rejects_invalid_revision_ref_or_write_contract_field(
        tmp_path, measurement_data):
    store, revision = setup_store(tmp_path)
    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "run_started", "measurement_id": "raw-start",
            "run_id": "raw-run", "observed_at_ms": 100,
            **measurement_data,
        }, expected_revision_hash=revision,
        idempotency_key="raw-measurement")

    with pytest.raises(OutcomeValidationError, match="revision_hash|unsupported"):
        summarize_measurements(store, "plan-1")


def test_summary_rejects_known_but_wrong_revision_interval(tmp_path):
    store, original_revision = setup_store(tmp_path)
    revised = store.revise_intent("plan-1", "Complete revised work")
    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "run_started", "measurement_id": "misbound-start",
            "run_id": "raw-run", "observed_at_ms": 100,
            "revision_hash": original_revision,
        }, expected_revision_hash=revised["revision_hash"],
        idempotency_key="misbound-measurement")

    with pytest.raises(OutcomeValidationError, match="revision_hash.*interval"):
        summarize_measurements(store, "plan-1")


def test_legacy_decision_request_links_only_within_its_revision_interval(
        tmp_path):
    store, revision = setup_store(tmp_path)
    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "decision_requested", "measurement_id": "legacy-request",
            "run_id": "decision-run", "related_id": "gate-1",
            "observed_at_ms": 100,
        }, expected_revision_hash=revision,
        idempotency_key="legacy-request")
    revised = store.revise_intent("plan-1", "Complete revised work")

    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "decision_recorded", "measurement_id": "new-decision",
            "run_id": "decision-run", "related_id": "gate-1",
            "observed_at_ms": 200,
            "revision_hash": revised["revision_hash"],
        }, expected_revision_hash=revised["revision_hash"],
        idempotency_key="new-decision")

    with pytest.raises(OutcomeValidationError, match="matching earlier"):
        summarize_measurements(store, "plan-1")


def test_append_accepts_legacy_decision_request_in_same_revision(
        tmp_path):
    store, revision = setup_store(tmp_path)
    store.append_event(
        "plan-1", EVENT_TYPE, {
            "schema": "ozagia.outcomes.operator_measurement.v1",
            "kind": "decision_requested", "measurement_id": "legacy-request",
            "run_id": "decision-run", "related_id": "gate-1",
            "observed_at_ms": 100,
        }, expected_revision_hash=revision,
        idempotency_key="legacy-request")

    record(store, revision, "decision_recorded", "new-decision",
           run_id="decision-run", related_id="gate-1")

    summary = summarize_measurements(store, "plan-1")
    assert summary["counts"]["decision_requested"] == 1
    assert summary["counts"]["decision_recorded"] == 1


def test_rejects_missing_relationship_and_freeform_kind(tmp_path):
    store, revision = setup_store(tmp_path)
    with pytest.raises(OutcomeValidationError):
        record(store, revision, "decision_recorded", "missing-link")
    with pytest.raises(OutcomeValidationError):
        record(store, revision, "freeform", "bad-kind")
    with pytest.raises(OutcomeValidationError):
        record(store, revision, [], "unhashable-kind")


@pytest.mark.parametrize("kind,run_id,related_id", [
    ("decision_recorded", "other-run", "gate-1"),
    ("decision_recorded", "run-1", "gate-2"),
    ("rescue_steering", "other-run", "gate-1"),
])
def test_decision_measurements_require_same_run_journaled_request(
        tmp_path, kind, run_id, related_id):
    store, revision = setup_store(tmp_path)
    record(store, revision, "decision_requested", "request-gate-1",
           related_id="gate-1")
    before = store.materialize().cursor

    with pytest.raises(OutcomeNotFoundError, match="earlier decision_requested"):
        record(store, revision, kind, f"unlinked-{kind}", run_id=run_id,
               related_id=related_id)

    assert store.materialize().cursor == before


def test_decision_measurement_request_must_match_revision(tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "decision_requested", "request-gate-1",
           related_id="gate-1")
    revised = store.revise_intent(
        "plan-1", "A new revision after the decision request")
    before = store.materialize().cursor

    with pytest.raises(OutcomeNotFoundError, match="earlier decision_requested"):
        record(store, revised["revision_hash"], "decision_recorded",
               "unlinked-new-revision", related_id="gate-1")

    assert store.materialize().cursor == before


def test_forecast_observations_derive_verified_status_and_elapsed_from_journal(
        tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "run_started", "start-verified",
           run_id="verified-run", observed_at_ms=100)
    record(store, revision, "run_started", "start-pending",
           run_id="pending-run", observed_at_ms=110)
    record(store, revision, "run_finished", "finish-pending",
           run_id="pending-run", observed_at_ms=150, duration_ms=40)
    finished = record(store, revision, "run_finished", "finish-verified",
                      run_id="verified-run", observed_at_ms=140,
                      duration_ms=40)
    evidence = store.record_evidence(
        "plan-1", evidence_id="verified-result", source="operator-review",
        method="acceptance-check", artifact_digest="a" * 64,
        refs=[finished["event_ref"]],
        revision_hash=revision, require_current_revision=True)
    verified = record(
        store, revision, "run_verified", "verify-result",
        run_id="verified-run", observed_at_ms=160,
        related_id=evidence["evidence_ref"])
    retried = record(
        store, revision, "run_verified", "verify-result",
        run_id="verified-run", observed_at_ms=160,
        related_id=evidence["evidence_ref"])

    cohort = derive_forecast_observations(
        OutcomeStore(tmp_path), "plan-1", ["verified-run", "pending-run"],
        followup_at_ms=200)

    assert verified["duplicate"] is False
    assert retried["duplicate"] is True
    assert cohort["revision_hash"] == revision
    assert cohort["observations"] == [
        {"run_id": "verified-run", "status": "verified", "elapsed_ms": 60},
        {"run_id": "pending-run", "status": "in_progress", "elapsed_ms": 90},
    ]
    assert evidence["evidence_ref"] in cohort["evidence_refs"]
    assert len(cohort["measurement_refs"]) == 5
    assert summarize_measurements(OutcomeStore(tmp_path), "plan-1")[
        "counts"]["run_verified"] == 1


def test_verified_measurement_requires_current_evidence_and_current_run(
        tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "run_started", "start-before-revision")
    revised = store.revise_intent("plan-1", "Complete revised work")
    evidence = store.record_evidence(
        "plan-1", evidence_id="new-evidence", source="operator-review",
        method="acceptance-check", artifact_digest="b" * 64,
        revision_hash=revised["revision_hash"], require_current_revision=True)
    with pytest.raises(OutcomeValidationError, match="exactly one run_started"):
        record(store, revised["revision_hash"], "run_verified", "verify-stale-run",
               related_id=evidence["evidence_ref"])

    with pytest.raises(OutcomeNotFoundError, match="evidence reference"):
        record(store, revised["revision_hash"], "run_verified", "verify-no-evidence",
               run_id="fresh-run", related_id="missing-evidence")


def test_verified_measurement_evidence_must_reference_run_completion(tmp_path):
    store, revision = setup_store(tmp_path)
    record(store, revision, "run_started", "start-unlinked", run_id="unlinked")
    record(store, revision, "run_finished", "finish-unlinked", run_id="unlinked",
           observed_at_ms=120, duration_ms=20)
    evidence = store.record_evidence(
        "plan-1", evidence_id="unlinked-evidence", source="operator-review",
        method="acceptance-check", artifact_digest="c" * 64,
        revision_hash=revision, require_current_revision=True)

    with pytest.raises(OutcomeValidationError, match="reference this run's"):
        record(store, revision, "run_verified", "verify-unlinked",
               run_id="unlinked", observed_at_ms=130,
               related_id=evidence["evidence_ref"])
