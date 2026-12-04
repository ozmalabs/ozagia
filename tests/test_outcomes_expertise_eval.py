from __future__ import annotations

import pytest

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.expertise_eval import score_held_out_comparison


def _case(case_id, expected, baseline, expertise):
    def arm(name, observed, duration, cost):
        return {"observed": observed, "duration_ms": duration,
                "cost_microusd": cost, "evidence_ref": f"evidence-{case_id}-{name}"}
    return {
        "case_id": case_id, "held_out": True, "expected": expected,
        "expected_evidence_ref": f"label-{case_id}",
        "arms": {"baseline": arm("base", *baseline),
                 "with_expertise": arm("expert", *expertise)},
    }


def test_scores_paired_held_out_runs_with_escalation_and_expertise_overhead():
    result = score_held_out_comparison(
        [
            _case("review-a", "verified", ("verified", 100, 10),
                  ("verified", 70, 6)),
            _case("review-b", "escalation_required", ("failed", 90, 12),
                  ("escalated", 120, 8)),
        ],
        expertise_authoring_ms=200,
        expertise_review_ms=50,
        expertise_maintenance_ms=25,
        expertise_authoring_cost_microusd=1000,
        expertise_review_cost_microusd=0,
        expertise_maintenance_cost_microusd=0,
    )

    assert result["case_count"] == 2
    assert result["escalation_required_cases"] == 1
    assert result["arms"]["baseline"]["correct_expected_outcome"] == 1
    assert result["arms"]["with_expertise"]["correct_expected_outcome"] == 2
    assert result["arms"]["with_expertise"]["execution_duration_ms"] == 190
    assert result["arms"]["with_expertise"][
        "total_duration_including_expertise_overhead_ms"] == 465
    assert result["arms"]["baseline"][
        "total_duration_per_verified_outcome_ms"] == 190
    assert result["arms"]["with_expertise"][
        "total_duration_per_verified_outcome_ms"] == 465
    assert result["arms"]["with_expertise"][
        "total_cost_per_verified_outcome_microusd"] == 1014
    assert result["delta_with_expertise_minus_baseline"] == {
        "correct_expected_outcome": 1,
        "total_duration_ms": 275,
        "total_cost_microusd": 992,
    }
    assert result["paired"]["correctness_cases"] == {
        "both_correct": 1,
        "baseline_only_correct": 0,
        "with_expertise_only_correct": 1,
        "neither_correct": 0,
    }
    assert result["paired"]["execution_duration_delta_ms_by_case"] == [-30, 30]
    assert result["paired"]["execution_cost_delta_microusd_by_case"] == [-4, -4]
    assert result["paired"]["cases"][0] == {
        "case_id": "review-a",
        "expected": "verified",
        "expected_evidence_ref": "label-review-a",
        "baseline": {
            "observed": "verified", "correct": True, "duration_ms": 100,
            "cost_microusd": 10, "evidence_ref": "evidence-review-a-base",
        },
        "with_expertise": {
            "observed": "verified", "correct": True, "duration_ms": 70,
            "cost_microusd": 6, "evidence_ref": "evidence-review-a-expert",
        },
        "duration_delta_ms": -30,
        "cost_delta_microusd": -4,
    }
    assert "causal inference" in result["interpretation_limit"]


def test_cost_per_verified_outcome_is_undefined_without_verified_success():
    result = score_held_out_comparison([
        _case("review", "verified", ("failed", 10, 1), ("escalated", 8, 1)),
    ])
    for arm in result["arms"].values():
        assert arm["verified_outcome_cases"] == 0
        assert arm["total_duration_per_verified_outcome_ms"] is None
        assert arm["total_cost_per_verified_outcome_microusd"] is None


def test_unknown_local_compute_cost_stays_unknown_in_score():
    result = score_held_out_comparison([
        _case("local-qwen", "verified", ("verified", 10, None),
              ("verified", 8, None)),
    ])
    assert result["arms"]["baseline"]["execution_cost_microusd"] is None
    assert result["arms"]["with_expertise"][
        "total_cost_including_expertise_overhead_microusd"] is None
    assert result["arms"]["baseline"][
        "total_cost_per_verified_outcome_microusd"] is None
    assert result["delta_with_expertise_minus_baseline"][
        "total_cost_microusd"] is None
    assert result["paired"]["execution_cost_delta_microusd_by_case"] is None


def test_known_zero_cost_must_be_explicit():
    result = score_held_out_comparison(
        [_case("free", "verified", ("verified", 10, 0),
               ("verified", 8, 0))],
        expertise_authoring_cost_microusd=0,
        expertise_review_cost_microusd=0,
        expertise_maintenance_cost_microusd=0,
    )
    assert result["arms"]["baseline"]["execution_cost_microusd"] == 0
    assert result["arms"]["with_expertise"][
        "total_cost_including_expertise_overhead_microusd"] == 0


@pytest.mark.parametrize("mutation", [
    lambda case: case.update(held_out=False),
    lambda case: case.update(expected="maybe"),
    lambda case: case.pop("expected_evidence_ref"),
    lambda case: case["arms"].pop("baseline"),
    lambda case: case["arms"]["baseline"].update(evidence_ref=""),
    lambda case: case["arms"]["with_expertise"].update(duration_ms=-1),
])
def test_rejects_unusable_or_unheld_cases(mutation):
    case = _case("review", "verified", ("verified", 10, 1),
                 ("verified", 8, 1))
    mutation(case)
    with pytest.raises(OutcomeValidationError):
        score_held_out_comparison([case])


def test_rejects_duplicate_case_ids():
    case = _case("review", "verified", ("verified", 10, 1),
                 ("verified", 8, 1))
    with pytest.raises(OutcomeValidationError, match="unique"):
        score_held_out_comparison([case, case])
