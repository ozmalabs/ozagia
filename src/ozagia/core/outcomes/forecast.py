"""Deterministic empirical outcome forecasts from an explicit local cohort.

The calculator is pure: callers select the comparable cohort and provide its
observed outcomes. Optional journal helpers persist the exact cohort, its
revision pin, and the deterministic output in the canonical OutcomeStore.
Sparse cohorts remain descriptive and are labeled insufficient rather than
being treated as reliable estimates.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import ceil, sqrt
from typing import Any

from ozagia.core import contracts as C

from . import records as R
from .errors import OutcomeConflictError, OutcomeStaleError, OutcomeValidationError
from .store import OutcomeStore

SCHEMA = "ozagia.outcomes.empirical_forecast.v1"
BACKTEST_SCHEMA = "ozagia.outcomes.forecast_backtest.v1"
_STATUSES = frozenset({"verified", "failed", "cancelled", "partial", "in_progress"})
_MAX_RUNS = 10_000
_MAX_MS = 30 * 24 * 60 * 60 * 1000
FORECAST_EVENT = "forecast.snapshot"
PERSISTED_SCHEMA = "ozagia.outcomes.forecast_snapshot.v1"
_ALGORITHM = "empirical_comparable_cohort_v1"


def empirical_forecast(
    observations: Sequence[Mapping[str, Any]],
    *,
    deadline_ms: int,
    minimum_sample_size: int = 5,
) -> dict[str, Any]:
    """Estimate verified-run duration and deadline success for a chosen cohort.

    Each observation contains a unique ``run_id``, a ``status``, and
    ``elapsed_ms``. For terminal runs this is time to terminal observation; for
    ``in_progress`` it is the observed follow-up duration. Runs that have not
    reached the requested deadline are censored and excluded from the
    probability denominator. A run verified after the deadline counts as a
    deadline miss. The caller is responsible for choosing comparable runs and
    supplying complete status/follow-up evidence.
    """
    horizon = _integer(deadline_ms, "deadline_ms", minimum=1, maximum=_MAX_MS)
    minimum = _integer(minimum_sample_size, "minimum_sample_size", minimum=1,
                       maximum=_MAX_RUNS)
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
        raise OutcomeValidationError("observations must be a sequence")
    if len(observations) > _MAX_RUNS:
        raise OutcomeValidationError("observations exceed the supported run limit")

    normalized = [_observation(row, index) for index, row in enumerate(observations)]
    ids = [row["run_id"] for row in normalized]
    if len(set(ids)) != len(ids):
        raise OutcomeValidationError("run_id values must be unique")

    verified_durations = sorted(
        row["elapsed_ms"] for row in normalized if row["status"] == "verified")
    successes = 0
    known = 0
    censored = 0
    for row in normalized:
        status = row["status"]
        elapsed = row["elapsed_ms"]
        if status == "in_progress" and elapsed < horizon:
            censored += 1
            continue
        known += 1
        if status == "verified" and elapsed <= horizon:
            successes += 1

    probability = successes / known if known else None
    interval = _wilson(successes, known) if known else None
    coverage = known / len(normalized) if normalized else 0.0
    enough = known >= minimum and coverage >= 0.8
    duration_enough = len(verified_durations) >= minimum
    return {
        "schema": SCHEMA,
        "method": "empirical_comparable_cohort_v1",
        "deadline_ms": horizon,
        "sample": {
            "starts": len(normalized),
            "deadline_observed": known,
            "censored_before_deadline": censored,
            "verified": len(verified_durations),
            "coverage": coverage,
        },
        "verified_duration_ms": {
            "median": _quantile(verified_durations, 0.5) if duration_enough else None,
            "p10": _quantile(verified_durations, 0.1) if duration_enough else None,
            "p90": _quantile(verified_durations, 0.9) if duration_enough else None,
            "observed_count": len(verified_durations),
            "sufficient_evidence": duration_enough,
        },
        "verification_by_deadline": {
            "estimate": probability if enough else None,
            "descriptive_rate": probability,
            "wilson_95": interval,
            "observed_count": known,
            "sufficient_evidence": enough,
        },
        "assumptions": [
            "The caller selected a comparable cohort; this function does not rank similarity.",
            "A verified status means the caller's recorded verification criterion passed.",
            "Failed, cancelled, partial, or verified-after-deadline runs are deadline misses.",
            "In-progress runs before the deadline are censored, not counted as failures.",
            f"Estimates are labeled sufficient only with at least {minimum} observed runs and 80% cohort coverage.",
        ],
    }


def record_forecast(
    store: OutcomeStore,
    intent_id: str,
    *,
    forecast_id: str,
    revision_hash: str,
    observations: Sequence[Mapping[str, Any]],
    deadline_ms: int,
    minimum_sample_size: int = 5,
    evidence_refs: Sequence[str] = (),
    measurement_refs: Sequence[str] = (),
    measurement_followup_at_ms: int | None = None,
    attempt_refs: Sequence[str] = (),
    attempt_followup_at_ms: int | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Persist a forecast and the exact bounded cohort that produced it.

    The append is fenced to the supplied current intent revision. The event
    stores normalized evidence rows and a deterministic output so replay can
    reproduce the calculation without relying on mutable external inputs.
    Use a new ``forecast_id`` for a changed cohort or forecast request.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    forecast_value = R.identifier(forecast_id, "forecast_id")
    revision = R._hash(revision_hash, "revision_hash")
    horizon = _integer(deadline_ms, "deadline_ms", minimum=1, maximum=_MAX_MS)
    minimum = _integer(minimum_sample_size, "minimum_sample_size", minimum=1,
                       maximum=_MAX_RUNS)
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
        raise OutcomeValidationError("observations must be a sequence")
    if len(observations) > _MAX_RUNS:
        raise OutcomeValidationError("observations exceed the supported run limit")
    normalized = [_observation(row, index)
                  for index, row in enumerate(observations)]
    if len({row["run_id"] for row in normalized}) != len(normalized):
        raise OutcomeValidationError("run_id values must be unique")
    evidence = R.ref_list(evidence_refs, "evidence_refs",
                          limit=R.MAX_EVIDENCE_REFS)
    measurements = R.ref_list(measurement_refs, "measurement_refs",
                              limit=R.MAX_EVIDENCE_REFS)
    if len(measurements) != len(set(measurements)):
        raise OutcomeValidationError("measurement_refs must be unique")
    if not set(measurements) <= set(evidence):
        raise OutcomeValidationError(
            "measurement_refs must also be included in evidence_refs")
    measurement_followup = (None if measurement_followup_at_ms is None else
                            R.timestamp(measurement_followup_at_ms,
                                        "measurement_followup_at_ms"))
    if bool(measurements) != (measurement_followup is not None):
        raise OutcomeValidationError(
            "measurement provenance requires both refs and follow-up time")
    attempts = R.ref_list(attempt_refs, "attempt_refs",
                          limit=R.MAX_EVIDENCE_REFS)
    if len(attempts) != len(set(attempts)):
        raise OutcomeValidationError("attempt_refs must be unique")
    attempt_followup = (None if attempt_followup_at_ms is None else
                        R.timestamp(attempt_followup_at_ms,
                                    "attempt_followup_at_ms"))
    if bool(attempts) != (attempt_followup is not None):
        raise OutcomeValidationError(
            "attempt provenance requires both refs and follow-up time")
    if measurements and attempts:
        raise OutcomeValidationError(
            "forecast cannot mix measurement and attempt provenance")
    if not set(attempts) <= set(evidence):
        raise OutcomeValidationError(
            "attempt_refs must also be included in evidence_refs")
    inputs = {
        "observations": normalized,
        "deadline_ms": horizon,
        "minimum_sample_size": minimum,
    }
    if measurements:
        inputs["measurement_refs"] = measurements
        inputs["measurement_followup_at_ms"] = measurement_followup
    if attempts:
        inputs["attempt_refs"] = attempts
        inputs["attempt_followup_at_ms"] = attempt_followup
    input_digest = _input_digest(revision, inputs, evidence)
    output = empirical_forecast(
        normalized, deadline_ms=horizon, minimum_sample_size=minimum)
    stored_output = _encode_floats(output)
    output_digest = C.content_hash(stored_output)
    data = {
        "schema": PERSISTED_SCHEMA,
        "forecast_id": forecast_value,
        "revision_hash": revision,
        "algorithm": _ALGORITHM,
        "inputs": inputs,
        "evidence_refs": evidence,
        "input_sha256": input_digest,
        "forecast": stored_output,
        "forecast_sha256": output_digest,
    }
    appended = store.append_event(
        intent_value, FORECAST_EVENT, data,
        expected_revision_hash=revision,
        idempotency_key=f"forecast-snapshot:{forecast_value}",
        now_ms=now_ms,
    )
    return {
        "intent_id": intent_value,
        "forecast_id": forecast_value,
        "revision_hash": revision,
        "input_sha256": input_digest,
        "forecast_sha256": output_digest,
        "forecast": output,
        "event_ref": appended["event_ref"],
        "seq": appended["seq"],
        "duplicate": appended["duplicate"],
    }


def project_forecasts(
    store: OutcomeStore,
    intent_id: str,
) -> list[dict[str, Any]]:
    """Rebuild and validate persisted forecasts from canonical journal replay."""
    intent_value = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    intent = state.intent(intent_value)
    projected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    last_seq = 0
    for record in state.records:
        if (record.intent_id != intent_value
                or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != FORECAST_EVENT):
            continue
        data = record.payload.get("data")
        required = {
            "schema", "forecast_id", "revision_hash", "algorithm", "inputs",
            "evidence_refs", "input_sha256", "forecast", "forecast_sha256",
        }
        if not isinstance(data, dict) or set(data) != required:
            raise OutcomeValidationError("journaled forecast has invalid fields")
        if data.get("schema") != PERSISTED_SCHEMA:
            raise OutcomeValidationError("journaled forecast schema is unsupported")
        forecast_value = R.identifier(data.get("forecast_id"), "forecast_id")
        if forecast_value in seen_ids:
            raise OutcomeConflictError("journal contains a duplicate forecast_id")
        if record.seq <= last_seq:
            raise OutcomeValidationError("journaled forecasts are out of order")
        last_seq = record.seq
        seen_ids.add(forecast_value)
        revision = R._hash(data.get("revision_hash"), "revision_hash")
        if intent.revision_for(revision) is None:
            raise OutcomeStaleError("journaled forecast revision does not exist")
        if data.get("algorithm") != _ALGORITHM:
            raise OutcomeValidationError("journaled forecast algorithm is unsupported")
        inputs = data.get("inputs")
        required_inputs = {
            "observations", "deadline_ms", "minimum_sample_size"}
        provenance_inputs = required_inputs | {
            "measurement_refs", "measurement_followup_at_ms"}
        attempt_provenance_inputs = required_inputs | {
            "attempt_refs", "attempt_followup_at_ms"}
        if (not isinstance(inputs, dict)
                or frozenset(inputs) not in {
                    frozenset(required_inputs),
                    frozenset(provenance_inputs),
                    frozenset(attempt_provenance_inputs),
                }):
            raise OutcomeValidationError("journaled forecast inputs are invalid")
        rows = inputs.get("observations")
        if not isinstance(rows, list) or len(rows) > _MAX_RUNS:
            raise OutcomeValidationError("journaled forecast cohort is invalid")
        normalized = [_observation(row, index)
                      for index, row in enumerate(rows)]
        if normalized != rows:
            raise OutcomeValidationError("journaled forecast cohort is not normalized")
        if len({row["run_id"] for row in normalized}) != len(normalized):
            raise OutcomeValidationError("journaled forecast cohort has duplicate runs")
        horizon = _integer(inputs.get("deadline_ms"), "deadline_ms",
                           minimum=1, maximum=_MAX_MS)
        minimum = _integer(inputs.get("minimum_sample_size"),
                           "minimum_sample_size", minimum=1, maximum=_MAX_RUNS)
        evidence = R.ref_list(data.get("evidence_refs"), "evidence_refs",
                              limit=R.MAX_EVIDENCE_REFS)
        measurement_refs = R.ref_list(
            inputs.get("measurement_refs", []), "measurement_refs",
            limit=R.MAX_EVIDENCE_REFS)
        attempt_refs = R.ref_list(
            inputs.get("attempt_refs", []), "attempt_refs",
            limit=R.MAX_EVIDENCE_REFS)
        if measurement_refs and attempt_refs:
            raise OutcomeValidationError(
                "journaled forecast mixes measurement and attempt provenance")
        if (len(attempt_refs) != len(set(attempt_refs))
                or not set(attempt_refs) <= set(evidence)):
            raise OutcomeValidationError(
                "journaled attempt provenance references are invalid")
        if (len(measurement_refs) != len(set(measurement_refs))
                or not set(measurement_refs) <= set(evidence)):
            raise OutcomeValidationError(
                "journaled measurement provenance references are invalid")
        if measurement_refs:
            from .measurements import EVENT_TYPE as MEASUREMENT_EVENT
            from .measurements import SCHEMA as MEASUREMENT_SCHEMA

            records_by_id = {item.record_id: item for item in state.records}
            for reference in measurement_refs:
                source = records_by_id.get(reference)
                if (source is None or source.intent_id != intent_value
                        or source.event != R.EVENT_APPENDED
                        or source.payload.get("kind") != MEASUREMENT_EVENT
                        or source.payload.get("data", {}).get("schema")
                        != MEASUREMENT_SCHEMA):
                    raise OutcomeValidationError(
                        "journaled forecast measurement reference is missing "
                        "or invalid")
            from .measurements import derive_forecast_observations

            measurement_followup = R.timestamp(
                inputs.get("measurement_followup_at_ms"),
                "measurement_followup_at_ms")
            derived = derive_forecast_observations(
                store, intent_value, [row["run_id"] for row in normalized],
                followup_at_ms=measurement_followup,
                revision_hash=revision)
            if (derived["observations"] != normalized
                    or derived["measurement_refs"] != measurement_refs
                    or not set(derived["evidence_refs"]) <= set(evidence)):
                raise OutcomeValidationError(
                    "journaled forecast does not match its measurement provenance")
        if attempt_refs:
            from .measurements import derive_attempt_forecast_observations

            attempt_followup = R.timestamp(
                inputs.get("attempt_followup_at_ms"),
                "attempt_followup_at_ms")
            derived = derive_attempt_forecast_observations(
                store, intent_value, [row["run_id"] for row in normalized],
                followup_at_ms=attempt_followup, revision_hash=revision)
            if (derived["observations"] != normalized
                    or derived["attempt_refs"] != attempt_refs
                    or not set(derived["evidence_refs"]) <= set(evidence)):
                raise OutcomeValidationError(
                    "journaled forecast does not match its attempt provenance")
        digest_inputs = {
            "observations": normalized,
            "deadline_ms": horizon,
            "minimum_sample_size": minimum,
        }
        if measurement_refs:
            digest_inputs["measurement_refs"] = measurement_refs
            digest_inputs["measurement_followup_at_ms"] = measurement_followup
        if attempt_refs:
            digest_inputs["attempt_refs"] = attempt_refs
            digest_inputs["attempt_followup_at_ms"] = attempt_followup
        expected_input_digest = _input_digest(
            revision, digest_inputs, evidence)
        if data.get("input_sha256") != expected_input_digest:
            raise OutcomeValidationError("journaled forecast input digest is invalid")
        expected_output = empirical_forecast(
            normalized, deadline_ms=horizon, minimum_sample_size=minimum)
        stored_output = _encode_floats(expected_output)
        if data.get("forecast") != stored_output:
            raise OutcomeValidationError("journaled forecast output does not replay")
        output_digest = C.content_hash(stored_output)
        if data.get("forecast_sha256") != output_digest:
            raise OutcomeValidationError("journaled forecast output digest is invalid")
        if record.idempotency_key != f"forecast-snapshot:{forecast_value}":
            raise OutcomeValidationError("journaled forecast idempotency key is invalid")
        projected.append({
            "forecast_id": forecast_value,
            "revision_hash": revision,
            "input_sha256": expected_input_digest,
            "forecast_sha256": output_digest,
            "forecast": expected_output,
            "event_ref": record.record_id,
            "seq": record.seq,
        })
    return projected


def record_forecast_from_measurements(
    store: OutcomeStore,
    intent_id: str,
    *,
    forecast_id: str,
    run_ids: Sequence[str],
    followup_at_ms: int,
    deadline_ms: int,
    minimum_sample_size: int = 5,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Derive a selected cohort from journaled measurements, then persist it.

    Membership is caller-selected, while run starts and verification are
    resolved from the canonical journal. The saved forecast pins the selected
    measurement and evidence records and the exact derived observations.
    """
    from .measurements import derive_forecast_observations

    cohort = derive_forecast_observations(
        store, intent_id, run_ids, followup_at_ms=followup_at_ms)
    refs = sorted(set(cohort["measurement_refs"] + cohort["evidence_refs"]))
    result = record_forecast(
        store, intent_id, forecast_id=forecast_id,
        revision_hash=cohort["revision_hash"],
        observations=cohort["observations"], deadline_ms=deadline_ms,
        minimum_sample_size=minimum_sample_size,
        evidence_refs=refs, measurement_refs=cohort["measurement_refs"],
        measurement_followup_at_ms=cohort["followup_at_ms"],
        now_ms=now_ms)
    return {**result, "cohort": cohort}


def record_forecast_from_attempts(
    store: OutcomeStore,
    intent_id: str,
    *,
    forecast_id: str,
    attempt_ids: Sequence[str],
    followup_at_ms: int,
    deadline_ms: int,
    minimum_sample_size: int = 5,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Persist a forecast derived directly from the canonical attempt journal."""
    from .measurements import derive_attempt_forecast_observations

    cohort = derive_attempt_forecast_observations(
        store, intent_id, attempt_ids, followup_at_ms=followup_at_ms)
    refs = sorted(set(cohort["attempt_refs"] + cohort["evidence_refs"]))
    result = record_forecast(
        store, intent_id, forecast_id=forecast_id,
        revision_hash=cohort["revision_hash"],
        observations=cohort["observations"], deadline_ms=deadline_ms,
        minimum_sample_size=minimum_sample_size,
        evidence_refs=refs, attempt_refs=cohort["attempt_refs"],
        attempt_followup_at_ms=cohort["followup_at_ms"], now_ms=now_ms)
    return {**result, "cohort": cohort}


def _input_digest(revision_hash: str, inputs: Mapping[str, Any],
                  evidence_refs: Sequence[str]) -> str:
    return C.content_hash({
        "schema": PERSISTED_SCHEMA,
        "revision_hash": revision_hash,
        "algorithm": _ALGORITHM,
        "inputs": inputs,
        "evidence_refs": list(evidence_refs),
    })


def _encode_floats(value: Any) -> Any:
    """Encode deterministic forecast floats in the journal's no-float format."""
    if isinstance(value, float):
        return {"$f64": repr(value)}
    if isinstance(value, dict):
        return {key: _encode_floats(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_encode_floats(item) for item in value]
    return value


def backtest_forecasts(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score archived forecasts against later outcomes without refitting them.

    Rows require a unique ``run_id`` and an actual outcome. Duration metrics
    are computed only when both a predicted and observed verified duration are
    present. Probability scoring is computed only when a predicted deadline
    probability and a binary verified-by-deadline result are present.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise OutcomeValidationError("backtest rows must be a sequence")
    if len(rows) > _MAX_RUNS:
        raise OutcomeValidationError("backtest rows exceed the supported run limit")
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping):
            raise OutcomeValidationError(f"rows[{index}] must be an object")
        run_id = _text(raw.get("run_id"), f"rows[{index}].run_id")
        actual_status = raw.get("actual_status")
        if (not isinstance(actual_status, str)
                or actual_status not in _STATUSES - {"in_progress"}):
            raise OutcomeValidationError(f"rows[{index}].actual_status is unsupported")
        item: dict[str, Any] = {"run_id": run_id, "actual_status": actual_status}
        for name in ("predicted_duration_ms", "actual_duration_ms", "range_low_ms",
                     "range_high_ms"):
            value = raw.get(name)
            item[name] = None if value is None else _integer(
                value, f"rows[{index}].{name}", minimum=0, maximum=_MAX_MS)
        probability = raw.get("predicted_probability")
        if probability is not None:
            if (isinstance(probability, bool) or not isinstance(probability, (int, float))
                    or not 0 <= probability <= 1):
                raise OutcomeValidationError(
                    f"rows[{index}].predicted_probability must be between 0 and 1")
            item["predicted_probability"] = float(probability)
        else:
            item["predicted_probability"] = None
        if ((item["range_low_ms"] is None) != (item["range_high_ms"] is None)
                or (item["range_low_ms"] is not None
                    and item["range_low_ms"] > item["range_high_ms"])):
            raise OutcomeValidationError(f"rows[{index}] has an invalid duration range")
        normalized.append(item)
    ids = [item["run_id"] for item in normalized]
    if len(set(ids)) != len(ids):
        raise OutcomeValidationError("run_id values must be unique")

    duration_errors: list[int] = []
    interval_covered = 0
    interval_scored = 0
    brier: list[float] = []
    probability_errors: list[float] = []
    probability_covered = 0
    for row in normalized:
        actual_verified = row["actual_status"] == "verified"
        predicted_duration = row["predicted_duration_ms"]
        actual_duration = row["actual_duration_ms"]
        if actual_verified and predicted_duration is not None and actual_duration is not None:
            error = actual_duration - predicted_duration
            duration_errors.append(error)
            bounds = row["range_low_ms"], row["range_high_ms"]
            if bounds[0] is not None:
                interval_scored += 1
                interval_covered += int(bounds[0] <= actual_duration <= bounds[1])
        p = row["predicted_probability"]
        if p is not None:
            observed = int(actual_verified)
            brier.append((p - observed) ** 2)
            probability_errors.append(observed - p)
            probability_covered += 1

    return {
        "schema": BACKTEST_SCHEMA,
        "forecast_count": len(normalized),
        "duration": {
            "scored": len(duration_errors),
            "mean_error_ms": _mean(duration_errors),
            "mean_absolute_error_ms": _mean([abs(value) for value in duration_errors]),
            "intervals_scored": interval_scored,
            "interval_coverage": (interval_covered / interval_scored
                                  if interval_scored else None),
        },
        "deadline_probability": {
            "scored": len(brier),
            "brier_score": _mean(brier),
            "mean_calibration_error": _mean(probability_errors),
            "observed_coverage": probability_covered / len(normalized)
            if normalized else 0.0,
        },
        "assumptions": [
            "Each row pairs one forecast with the later outcome for the same run and deadline.",
            "Only verified outcomes score duration error; unsuccessful runs remain in probability scoring.",
            "A forecast without an actual outcome is not included; follow-up coverage is reported.",
        ],
    }


def _observation(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise OutcomeValidationError(f"observations[{index}] must be an object")
    run_id = _text(raw.get("run_id"), f"observations[{index}].run_id")
    status = raw.get("status")
    if not isinstance(status, str) or status not in _STATUSES:
        raise OutcomeValidationError(f"observations[{index}].status is unsupported")
    elapsed = _integer(raw.get("elapsed_ms"), f"observations[{index}].elapsed_ms",
                       minimum=0, maximum=_MAX_MS)
    return {"run_id": run_id, "status": status, "elapsed_ms": elapsed}


def _integer(value: Any, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise OutcomeValidationError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise OutcomeValidationError(f"{name} must be between {minimum} and {maximum}")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise OutcomeValidationError(f"{name} must be a non-empty string of at most 128 characters")
    return value


def _quantile(values: Sequence[int], p: float) -> int | float | None:
    if not values:
        return None
    if p == 0.5 and len(values) % 2 == 0:
        middle = len(values) // 2
        return (values[middle - 1] + values[middle]) / 2
    return values[max(0, ceil(p * len(values)) - 1)]


def _mean(values: Sequence[float | int]) -> float | None:
    return sum(values) / len(values) if values else None


def _wilson(successes: int, total: int) -> dict[str, float]:
    z = 1.96
    p = successes / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * sqrt((p * (1 - p) / total) + z * z / (4 * total * total)) / denom
    return {"low": max(0.0, center - margin), "high": min(1.0, center + margin)}


__all__ = [
    "BACKTEST_SCHEMA", "SCHEMA", "backtest_forecasts", "empirical_forecast",
    "project_forecasts", "record_forecast", "record_forecast_from_measurements",
    "record_forecast_from_attempts",
]
