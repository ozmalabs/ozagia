"""Offline scoring for explicit quota estimates and subsequent readings.

This evaluator does not create an estimator or obtain provider meter data.
Callers supply paired estimates and observations, including the pricing
version, cache mix, and concurrency in force for each reading. Results are
descriptive strata; they must not be used as an enforced quota without a
separate hard-cap source and local admission policy.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from ozagia.core.outcomes.errors import OutcomeValidationError

SCHEMA = "ozagia.eval.outcomes_quota_calibration.v1"
MAX_ROWS = 100_000
MAX_UNITS = 10**15


def score_quota_readings(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score paired predicted/actual quota readings by changing conditions.

    Each row has a stable reading ID, unit, predicted and actual units,
    provider/model IDs, pricing version, cached-input share in parts per
    million, and concurrent worker count. Errors are predicted minus actual;
    negative bias therefore means the estimate under-predicted use.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise OutcomeValidationError("quota readings must be a sequence")
    if not rows or len(rows) > MAX_ROWS:
        raise OutcomeValidationError(
            f"quota readings must contain 1..{MAX_ROWS} rows")
    normalized = [_normalize(row, index) for index, row in enumerate(rows)]
    ids = [row["reading_id"] for row in normalized]
    if len(set(ids)) != len(ids):
        raise OutcomeValidationError("reading_id values must be unique")
    units = {row["unit"] for row in normalized}
    if len(units) != 1:
        raise OutcomeValidationError("quota readings must use one common unit")

    strata: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in normalized:
        strata[(row["provider"], row["model"], row["pricing_version"])].append(row)
        strata[(
            row["provider"], row["model"], row["pricing_version"],
            _cache_band(row["cached_input_ppm"]),
            _worker_band(row["concurrent_workers"]),
        )].append(row)
    return {
        "schema": SCHEMA,
        "unit": next(iter(units)),
        "reading_count": len(normalized),
        "overall": _metrics(normalized),
        "by_pricing_version": [
            {"provider": key[0], "model": key[1], "pricing_version": key[2],
             **_metrics(group)}
            for key, group in sorted(strata.items()) if len(key) == 3
        ],
        "by_pricing_cache_concurrency": [
            {"provider": key[0], "model": key[1], "pricing_version": key[2],
             "cache_band": key[3], "worker_band": key[4], **_metrics(group)}
            for key, group in sorted(strata.items()) if len(key) == 5
        ],
        "assumptions": [
            "Rows are caller-selected paired estimates and later observed readings.",
            "Pricing version, cached-input share, and concurrent worker count are supplied provenance.",
            "Strata are descriptive and do not establish a causal effect or provider-wide forecast.",
            "An estimate is not an enforced cap; hard admission requires a separately enforceable quota window.",
        ],
    }


def _normalize(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise OutcomeValidationError(f"quota_readings[{index}] must be an object")
    expected = {
        "reading_id", "unit", "predicted_units", "actual_units",
        "provider", "model", "pricing_version", "cached_input_ppm",
        "concurrent_workers",
    }
    if set(raw) != expected:
        raise OutcomeValidationError(
            f"quota_readings[{index}] has unknown or missing fields")
    result: dict[str, Any] = {}
    for name in ("reading_id", "provider", "model", "pricing_version", "unit"):
        value = raw[name]
        if not isinstance(value, str) or not value or len(value) > 128:
            raise OutcomeValidationError(
                f"quota_readings[{index}].{name} must be non-empty text up to 128 characters")
        result[name] = value
    for name in ("predicted_units", "actual_units"):
        value = raw[name]
        if isinstance(value, bool) or not isinstance(value, int):
            raise OutcomeValidationError(f"quota_readings[{index}].{name} must be an integer")
        if not 0 <= value <= MAX_UNITS:
            raise OutcomeValidationError(
                f"quota_readings[{index}].{name} is outside its supported range")
        result[name] = value
    for name, maximum in (("cached_input_ppm", 1_000_000),
                          ("concurrent_workers", 100_000)):
        value = raw[name]
        if isinstance(value, bool) or not isinstance(value, int):
            raise OutcomeValidationError(f"quota_readings[{index}].{name} must be an integer")
        if not 0 <= value <= maximum:
            raise OutcomeValidationError(
                f"quota_readings[{index}].{name} is outside its supported range")
        result[name] = value
    return result


def _metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    errors = [row["predicted_units"] - row["actual_units"] for row in rows]
    absolute = sorted(abs(error) for error in errors)
    return {
        "count": len(rows),
        "mean_error_units": sum(errors) / len(errors),
        "mean_absolute_error_units": sum(absolute) / len(absolute),
        "p90_absolute_error_units": absolute[max(0, (9 * len(absolute) + 9) // 10 - 1)],
        "underestimate_count": sum(error < 0 for error in errors),
        "underestimate_rate": sum(error < 0 for error in errors) / len(errors),
    }


def _cache_band(cached_input_ppm: int) -> str:
    if cached_input_ppm <= 250_000:
        return "low"
    if cached_input_ppm <= 750_000:
        return "mixed"
    return "high"


def _worker_band(workers: int) -> str:
    if workers <= 1:
        return "single"
    if workers <= 4:
        return "2_to_4"
    return "5_or_more"


__all__ = ["SCHEMA", "score_quota_readings"]
