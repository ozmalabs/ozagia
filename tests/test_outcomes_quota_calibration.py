from __future__ import annotations

import pytest

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.eval.outcomes_quota_calibration import (
    SCHEMA,
    score_quota_readings,
)


def _row(reading_id, *, pricing, predicted, actual, cache, workers):
    return {
        "reading_id": reading_id,
        "unit": "micro_usd",
        "predicted_units": predicted,
        "actual_units": actual,
        "provider": "local-meter",
        "model": "model-a",
        "pricing_version": pricing,
        "cached_input_ppm": cache,
        "concurrent_workers": workers,
    }


def test_quota_calibration_splits_changed_pricing_cache_and_concurrency():
    report = score_quota_readings([
        _row("r1", pricing="price-v1", predicted=100, actual=120,
             cache=100_000, workers=1),
        _row("r2", pricing="price-v1", predicted=100, actual=120,
             cache=100_000, workers=2),
        _row("r3", pricing="price-v2", predicted=100, actual=80,
             cache=900_000, workers=8),
    ])

    assert report["schema"] == SCHEMA
    assert report["overall"]["mean_error_units"] == pytest.approx(-20 / 3)
    assert report["overall"]["mean_absolute_error_units"] == pytest.approx(20)
    assert report["overall"]["underestimate_count"] == 2
    by_price = {row["pricing_version"]: row
                for row in report["by_pricing_version"]}
    assert by_price["price-v1"]["count"] == 2
    assert by_price["price-v1"]["underestimate_rate"] == 1
    assert by_price["price-v2"]["mean_error_units"] == 20
    strata = report["by_pricing_cache_concurrency"]
    assert {row["cache_band"] for row in strata} == {"low", "high"}
    assert {row["worker_band"] for row in strata} == {"single", "2_to_4", "5_or_more"}


def test_quota_calibration_does_not_combine_incommensurate_units():
    first = _row("r1", pricing="v1", predicted=1, actual=1,
                 cache=0, workers=1)
    second = {**first, "reading_id": "r2", "unit": "tokens"}
    with pytest.raises(OutcomeValidationError, match="one common unit"):
        score_quota_readings([first, second])


@pytest.mark.parametrize("changes", [
    {"cached_input_ppm": True},
    {"predicted_units": -1},
    {"actual_units": 1.5},
    {"concurrent_workers": 100_001},
])
def test_quota_calibration_rejects_invalid_measurements(changes):
    row = _row("r1", pricing="v1", predicted=10, actual=11,
               cache=100_000, workers=1)
    row.update(changes)
    with pytest.raises(OutcomeValidationError):
        score_quota_readings([row])


def test_quota_calibration_rejects_duplicate_reading_ids():
    row = _row("r1", pricing="v1", predicted=10, actual=11,
               cache=100_000, workers=1)
    with pytest.raises(OutcomeValidationError, match="unique"):
        score_quota_readings([row, row])
