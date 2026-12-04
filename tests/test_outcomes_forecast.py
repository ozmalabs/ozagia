from __future__ import annotations

import pytest

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.forecast import (
    BACKTEST_SCHEMA,
    FORECAST_EVENT,
    SCHEMA,
    backtest_forecasts,
    empirical_forecast,
    project_forecasts,
    record_forecast,
    record_forecast_from_measurements,
    record_forecast_from_attempts,
)


def test_empirical_forecast_separates_verified_duration_and_deadline_rate():
    observations = [
        {"run_id": "r1", "status": "verified", "elapsed_ms": 20},
        {"run_id": "r2", "status": "verified", "elapsed_ms": 40},
        {"run_id": "r3", "status": "verified", "elapsed_ms": 60},
        {"run_id": "r4", "status": "verified", "elapsed_ms": 80},
        {"run_id": "r5", "status": "verified", "elapsed_ms": 120},
        {"run_id": "r6", "status": "failed", "elapsed_ms": 30},
        {"run_id": "r7", "status": "cancelled", "elapsed_ms": 50},
        {"run_id": "r8", "status": "partial", "elapsed_ms": 90},
        {"run_id": "r9", "status": "in_progress", "elapsed_ms": 100},
        {"run_id": "r10", "status": "in_progress", "elapsed_ms": 70},
    ]

    forecast = empirical_forecast(observations, deadline_ms=100, minimum_sample_size=5)

    assert forecast["schema"] == SCHEMA
    assert forecast["verified_duration_ms"] == {
        "median": 60,
        "p10": 20,
        "p90": 120,
        "observed_count": 5,
        "sufficient_evidence": True,
    }
    deadline = forecast["verification_by_deadline"]
    assert deadline["estimate"] == pytest.approx(4 / 9)
    assert deadline["observed_count"] == 9
    assert deadline["sufficient_evidence"] is True
    assert forecast["sample"]["censored_before_deadline"] == 1
    assert forecast["sample"]["coverage"] == pytest.approx(0.9)


def test_sparse_or_low_coverage_cohort_remains_descriptive():
    result = empirical_forecast([
        {"run_id": "known", "status": "verified", "elapsed_ms": 25},
        {"run_id": "open", "status": "in_progress", "elapsed_ms": 5},
    ], deadline_ms=50, minimum_sample_size=2)

    assert result["verified_duration_ms"]["median"] is None
    assert result["verification_by_deadline"]["estimate"] is None
    assert result["verification_by_deadline"]["descriptive_rate"] == 1.0
    assert result["sample"]["coverage"] == 0.5


def test_forecast_median_uses_midpoint_for_even_verified_cohort():
    result = empirical_forecast([
        {"run_id": "a", "status": "verified", "elapsed_ms": 10},
        {"run_id": "b", "status": "verified", "elapsed_ms": 20},
        {"run_id": "c", "status": "verified", "elapsed_ms": 30},
        {"run_id": "d", "status": "verified", "elapsed_ms": 40},
    ], deadline_ms=100, minimum_sample_size=4)

    assert result["verified_duration_ms"]["median"] == 25


def test_backtest_scores_duration_and_deadline_probability_separately():
    report = backtest_forecasts([
        {
            "run_id": "a", "actual_status": "verified",
            "predicted_duration_ms": 100, "actual_duration_ms": 120,
            "range_low_ms": 80, "range_high_ms": 130,
            "predicted_probability": 0.75,
        },
        {
            "run_id": "b", "actual_status": "failed",
            "predicted_duration_ms": 90, "actual_duration_ms": 90,
            "predicted_probability": 0.25,
        },
        {
            "run_id": "c", "actual_status": "cancelled",
            "predicted_probability": 0.4,
        },
        {
            "run_id": "d", "actual_status": "verified",
            "predicted_duration_ms": 80, "actual_duration_ms": 100,
        },
    ])

    assert report["schema"] == BACKTEST_SCHEMA
    assert report["duration"]["scored"] == 2
    assert report["duration"]["mean_error_ms"] == 20
    assert report["duration"]["mean_absolute_error_ms"] == 20
    assert report["duration"]["intervals_scored"] == 1
    assert report["duration"]["interval_coverage"] == 1
    assert report["deadline_probability"]["scored"] == 3
    assert report["deadline_probability"]["brier_score"] == pytest.approx(
        (0.25**2 + 0.25**2 + 0.4**2) / 3)


@pytest.mark.parametrize("observations", [
    [{"run_id": "same", "status": "verified", "elapsed_ms": 1},
     {"run_id": "same", "status": "failed", "elapsed_ms": 2}],
    [{"run_id": "r", "status": "unknown", "elapsed_ms": 1}],
    [{"run_id": "r", "status": "verified", "elapsed_ms": True}],
])
def test_empirical_forecast_rejects_ambiguous_or_malformed_observations(observations):
    with pytest.raises(OutcomeValidationError):
        empirical_forecast(observations, deadline_ms=10)


def test_backtest_rejects_duplicate_forecast_ids():
    row = {"run_id": "same", "actual_status": "failed"}
    with pytest.raises(OutcomeValidationError, match="unique"):
        backtest_forecasts([row, row])


def _journal(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Deliver a verified change",
                                 intent_id="intent-forecast")
    return root, store, intent["intent_id"], intent["revision_hash"]


def _cohort():
    return [
        {"run_id": f"run-{index}", "status": "verified",
         "elapsed_ms": index * 100}
        for index in range(1, 6)
    ]


def test_persisted_forecast_is_revision_pinned_and_replays_after_reopen(
        tmp_path):
    root, store, intent_id, revision = _journal(tmp_path)
    saved = record_forecast(
        store, intent_id, forecast_id="forecast-one", revision_hash=revision,
        observations=_cohort(), deadline_ms=1000,
        evidence_refs=["evidence:case-study"], now_ms=10)

    replayed = project_forecasts(OutcomeStore(root), intent_id)

    assert len(replayed) == 1
    assert replayed[0]["forecast_id"] == "forecast-one"
    assert replayed[0]["revision_hash"] == revision
    assert replayed[0]["forecast"] == saved["forecast"]
    assert replayed[0]["input_sha256"] == saved["input_sha256"]
    event = OutcomeStore(root).materialize().records[-1]
    assert event.payload["kind"] == FORECAST_EVENT
    assert event.payload["data"]["inputs"]["observations"] == _cohort()


def test_identical_forecast_retry_is_idempotent(tmp_path):
    _, store, intent_id, revision = _journal(tmp_path)
    args = {
        "forecast_id": "forecast-one", "revision_hash": revision,
        "observations": _cohort(), "deadline_ms": 1000,
    }

    first = record_forecast(store, intent_id, **args)
    duplicate = record_forecast(store, intent_id, **args)

    assert first["duplicate"] is False
    assert duplicate["duplicate"] is True
    assert duplicate["event_ref"] == first["event_ref"]
    assert len(project_forecasts(store, intent_id)) == 1


def test_forecast_append_rejects_stale_intent_revision(tmp_path):
    _, store, intent_id, old_revision = _journal(tmp_path)
    store.revise_intent(intent_id, "New outcome", reason="steering")

    with pytest.raises(OutcomeStaleError, match="revision"):
        record_forecast(
            store, intent_id, forecast_id="forecast-old",
            revision_hash=old_revision, observations=_cohort(),
            deadline_ms=1000)


def test_forecast_projector_rejects_tampered_persisted_output(tmp_path):
    _, store, intent_id, revision = _journal(tmp_path)
    record_forecast(
        store, intent_id, forecast_id="forecast-good", revision_hash=revision,
        observations=_cohort(), deadline_ms=1000)
    valid_data = store.materialize().records[-1].payload["data"]
    forged = {**valid_data, "forecast_id": "forecast-forged",
              "forecast_sha256": "0" * 64}
    store.append_event(
        intent_id, FORECAST_EVENT, forged,
        expected_revision_hash=revision,
        idempotency_key="forecast-snapshot:forecast-forged")

    with pytest.raises(OutcomeValidationError, match="output digest"):
        project_forecasts(store, intent_id)


def test_measurement_derived_forecast_persists_replayable_provenance(tmp_path):
    from ozagia.core.outcomes.measurements import record_measurement

    root, store, intent_id, revision = _journal(tmp_path)
    for index in range(1, 6):
        run_id = f"sample-{index}"
        record_measurement(
            store, intent_id, kind="run_started",
            measurement_id=f"start-{index}", revision_hash=revision,
            run_id=run_id, observed_at_ms=index * 100)
        finished = record_measurement(
            store, intent_id, kind="run_finished",
            measurement_id=f"finish-{index}", revision_hash=revision,
            run_id=run_id, observed_at_ms=index * 100 + 5,
            duration_ms=5)
        evidence = store.record_evidence(
            intent_id, evidence_id=f"verified-{index}",
            source="operator-verification", method="acceptance-check",
            artifact_digest=(str(index) * 64),
            refs=[finished["event_ref"]], revision_hash=revision,
            require_current_revision=True)
        record_measurement(
            store, intent_id, kind="run_verified",
            measurement_id=f"verify-{index}", revision_hash=revision,
            run_id=run_id, observed_at_ms=index * 100 + index * 10,
            related_id=evidence["evidence_ref"])

    saved = record_forecast_from_measurements(
        store, intent_id, forecast_id="derived-forecast",
        run_ids=[f"sample-{index}" for index in range(1, 6)],
        followup_at_ms=1000, deadline_ms=100)
    replayed = project_forecasts(OutcomeStore(root), intent_id)

    assert saved["forecast"]["verified_duration_ms"]["median"] == 30
    assert saved["cohort"]["revision_hash"] == revision
    assert len(saved["cohort"]["evidence_refs"]) == 5
    assert len(replayed) == 1
    assert replayed[0]["forecast_id"] == "derived-forecast"
    assert replayed[0]["forecast"] == saved["forecast"]
    event = OutcomeStore(root).materialize().records[-1]
    assert event.payload["data"]["evidence_refs"] == sorted(set(
        saved["cohort"]["measurement_refs"] + saved["cohort"]["evidence_refs"]))
    assert event.payload["data"]["inputs"]["measurement_refs"] == \
        saved["cohort"]["measurement_refs"]
    store.revise_intent(intent_id, "A later plan revision")
    historical = project_forecasts(OutcomeStore(root), intent_id)
    assert historical[0]["revision_hash"] == revision
    assert historical[0]["forecast"] == saved["forecast"]


def test_attempt_derived_forecast_uses_evidence_and_replays_after_revision(
        tmp_path):
    root, store, intent_id, revision = _journal(tmp_path)
    for work_id, attempt_id in (
            ("work-verified", "attempt-verified"),
            ("work-unverified", "attempt-unverified"),
            ("work-running", "attempt-running")):
        store.add_work(intent_id, work_id, work_id=work_id)
        started = store.start_attempt(
            intent_id, work_id, attempt_id=attempt_id, now_ms=100)
        if attempt_id == "attempt-verified":
            evidence = store.record_evidence(
                intent_id, evidence_id="attempt-evidence",
                source="operator-verification", method="acceptance-check",
                artifact_digest="d" * 64, refs=[started["record_id"]],
                revision_hash=revision, require_current_revision=True,
                now_ms=120)
            store.finish_attempt(
                intent_id, attempt_id, "succeeded",
                evidence_refs=[evidence["evidence_ref"]], now_ms=150)
        elif attempt_id == "attempt-unverified":
            store.finish_attempt(intent_id, attempt_id, "succeeded", now_ms=180)

    saved = record_forecast_from_attempts(
        store, intent_id, forecast_id="attempt-forecast",
        attempt_ids=["attempt-verified", "attempt-unverified", "attempt-running"],
        followup_at_ms=250, deadline_ms=100, minimum_sample_size=1)
    assert saved["cohort"]["observations"] == [
        {"run_id": "attempt-verified", "status": "verified", "elapsed_ms": 20},
        {"run_id": "attempt-unverified", "status": "partial", "elapsed_ms": 80},
        {"run_id": "attempt-running", "status": "in_progress", "elapsed_ms": 150},
    ]
    assert len(saved["cohort"]["attempt_refs"]) == 5
    store.revise_intent(intent_id, "A later plan revision")

    replayed = project_forecasts(OutcomeStore(root), intent_id)

    assert len(replayed) == 1
    assert replayed[0]["revision_hash"] == revision
    assert replayed[0]["forecast"] == saved["forecast"]
