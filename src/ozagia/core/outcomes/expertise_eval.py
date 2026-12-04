"""Deterministic scoring for a caller-supplied held-out expertise comparison.

This module never runs a model or chooses cases. It accepts paired, independently
verified case outcomes so a future experiment can be scored consistently.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .errors import OutcomeValidationError

_EXPECTED = frozenset({"verified", "escalation_required"})
_OBSERVED = frozenset({"verified", "escalated", "failed"})
_ARMS = frozenset({"baseline", "with_expertise"})
_MAX_CASES = 10_000
_MAX_METRIC = 10**12


def score_held_out_comparison(
    cases: Sequence[Mapping[str, Any]],
    *,
    expertise_authoring_ms: int = 0,
    expertise_review_ms: int = 0,
    expertise_maintenance_ms: int = 0,
    expertise_authoring_cost_microusd: int | None = None,
    expertise_review_cost_microusd: int | None = None,
    expertise_maintenance_cost_microusd: int | None = None,
) -> dict[str, Any]:
    """Score paired held-out runs; caller supplies all independent evidence.

    Each case has ``case_id``, ``held_out=True``, an independently established
    ``expected`` value (``verified`` or ``escalation_required``), and two arm
    mappings. Each arm has ``observed`` (``verified``, ``escalated`` or
    ``failed``), ``duration_ms``, ``cost_microusd`` (or ``None`` when unmetered)
    and a nonempty
    ``evidence_ref``. Expertise preparation overhead is reported separately
    and amortized over the supplied paired cases for the with-expertise arm.
    This is a descriptive fixture, not a causal estimate or significance test.
    Per-verified-outcome duration/cost includes all supplied case execution
    plus the expertise preparation overhead, divided by the number of cases
    whose independently expected outcome was verified and was observed as
    verified. It is ``None`` when there are no such cases.
    """
    if (not isinstance(cases, Sequence) or isinstance(cases, (str, bytes))
            or not cases or len(cases) > _MAX_CASES):
        raise OutcomeValidationError("cases must be a nonempty bounded sequence")
    overhead = {
        "duration_ms": _metrics((expertise_authoring_ms, expertise_review_ms,
                                  expertise_maintenance_ms), "expertise time"),
        "cost_microusd": _optional_metrics((expertise_authoring_cost_microusd,
                                             expertise_review_cost_microusd,
                                             expertise_maintenance_cost_microusd),
                                            "expertise cost"),
    }
    normalized = []
    seen: set[str] = set()
    for index, item in enumerate(cases):
        if not isinstance(item, Mapping):
            raise OutcomeValidationError(f"case {index} must be an object")
        case_id = _text(item.get("case_id"), f"case {index} case_id")
        if case_id in seen:
            raise OutcomeValidationError("case_id values must be unique")
        seen.add(case_id)
        if item.get("held_out") is not True:
            raise OutcomeValidationError("all comparison cases must be held out")
        expected = item.get("expected")
        if not isinstance(expected, str) or expected not in _EXPECTED:
            raise OutcomeValidationError(f"case {case_id!r} expected value is invalid")
        expected_evidence_ref = _text(
            item.get("expected_evidence_ref"),
            f"case {case_id!r} expected_evidence_ref")
        arms = item.get("arms")
        if not isinstance(arms, Mapping) or set(arms) != _ARMS:
            raise OutcomeValidationError(
                f"case {case_id!r} must provide baseline and with_expertise arms")
        row = {"case_id": case_id, "expected": expected,
               "expected_evidence_ref": expected_evidence_ref, "arms": {}}
        for arm_name in sorted(_ARMS):
            arm = arms[arm_name]
            if not isinstance(arm, Mapping):
                raise OutcomeValidationError(f"case {case_id!r} arm must be an object")
            observed = arm.get("observed")
            if not isinstance(observed, str) or observed not in _OBSERVED:
                raise OutcomeValidationError(f"case {case_id!r} observed value is invalid")
            evidence_ref = _text(arm.get("evidence_ref"), "evidence_ref")
            row["arms"][arm_name] = {
                "observed": observed,
                "duration_ms": _metric(arm.get("duration_ms"), "duration_ms"),
                "cost_microusd": _optional_metric(
                    arm.get("cost_microusd"), "cost_microusd"),
                "evidence_ref": evidence_ref,
            }
        normalized.append(row)

    arm_results = {}
    for arm_name in sorted(_ARMS):
        runs = [row["arms"][arm_name] for row in normalized]
        correct = sum(_is_correct(row["expected"], run["observed"])
                      for row, run in zip(normalized, runs))
        verified = sum(run["observed"] == "verified" for run in runs)
        escalated = sum(run["observed"] == "escalated" for run in runs)
        duration = sum(run["duration_ms"] for run in runs)
        run_costs = [run["cost_microusd"] for run in runs]
        cost = (sum(run_costs) if all(value is not None for value in run_costs)
                else None)
        if arm_name == "with_expertise":
            duration += overhead["duration_ms"]
            if cost is not None and overhead["cost_microusd"] is not None:
                cost += overhead["cost_microusd"]
            else:
                cost = None
        verified_cases = sum(
            row["expected"] == "verified" and run["observed"] == "verified"
            for row, run in zip(normalized, runs))
        arm_results[arm_name] = {
            "cases": len(runs), "correct_expected_outcome": correct,
            "verified": verified, "escalated": escalated,
            "execution_duration_ms": sum(run["duration_ms"] for run in runs),
            "execution_cost_microusd": (
                sum(run_costs) if all(value is not None for value in run_costs)
                else None),
            "total_duration_including_expertise_overhead_ms": duration,
            "total_cost_including_expertise_overhead_microusd": cost,
            "verified_outcome_cases": verified_cases,
            "total_duration_per_verified_outcome_ms": (
                duration // verified_cases if verified_cases else None),
            "total_cost_per_verified_outcome_microusd": (
                cost // verified_cases if cost is not None and verified_cases
                else None),
            "evidence_refs": [run["evidence_ref"] for run in runs],
        }
    paired_correctness = {
        "both_correct": 0,
        "baseline_only_correct": 0,
        "with_expertise_only_correct": 0,
        "neither_correct": 0,
    }
    paired_duration_deltas = []
    paired_cost_deltas = []
    paired_case_results = []
    for row in normalized:
        baseline = row["arms"]["baseline"]
        expertise = row["arms"]["with_expertise"]
        baseline_correct = _is_correct(row["expected"], baseline["observed"])
        expertise_correct = _is_correct(row["expected"], expertise["observed"])
        if baseline_correct and expertise_correct:
            paired_correctness["both_correct"] += 1
        elif baseline_correct:
            paired_correctness["baseline_only_correct"] += 1
        elif expertise_correct:
            paired_correctness["with_expertise_only_correct"] += 1
        else:
            paired_correctness["neither_correct"] += 1
        paired_duration_deltas.append(
            expertise["duration_ms"] - baseline["duration_ms"])
        if (baseline["cost_microusd"] is not None
                and expertise["cost_microusd"] is not None):
            paired_cost_deltas.append(
                expertise["cost_microusd"] - baseline["cost_microusd"])
            cost_delta = expertise["cost_microusd"] - baseline["cost_microusd"]
        else:
            cost_delta = None
        paired_case_results.append({
            "case_id": row["case_id"],
            "expected": row["expected"],
            "expected_evidence_ref": row["expected_evidence_ref"],
            "baseline": {
                "observed": baseline["observed"],
                "correct": baseline_correct,
                "duration_ms": baseline["duration_ms"],
                "cost_microusd": baseline["cost_microusd"],
                "evidence_ref": baseline["evidence_ref"],
            },
            "with_expertise": {
                "observed": expertise["observed"],
                "correct": expertise_correct,
                "duration_ms": expertise["duration_ms"],
                "cost_microusd": expertise["cost_microusd"],
                "evidence_ref": expertise["evidence_ref"],
            },
            "duration_delta_ms": expertise["duration_ms"] - baseline["duration_ms"],
            "cost_delta_microusd": cost_delta,
        })
    return {
        "schema": "ozagia.outcomes.expertise_held_out_comparison.v3",
        "method": "paired_descriptive_comparison_v3",
        "case_count": len(normalized),
        "escalation_required_cases": sum(
            row["expected"] == "escalation_required" for row in normalized),
        "expertise_overhead": overhead,
        "arms": arm_results,
        "paired": {
            "correctness_cases": paired_correctness,
            "cases": paired_case_results,
            "execution_duration_delta_ms_by_case": paired_duration_deltas,
            "execution_cost_delta_microusd_by_case": (
                paired_cost_deltas if len(paired_cost_deltas) == len(normalized)
                else None),
            "interpretation": (
                "Per-case with-expertise minus baseline differences; negative "
                "duration/cost means lower observed use. Expertise setup overhead "
                "is excluded here and included in the with-expertise arm totals."),
        },
        "delta_with_expertise_minus_baseline": {
            "correct_expected_outcome": (
                arm_results["with_expertise"]["correct_expected_outcome"]
                - arm_results["baseline"]["correct_expected_outcome"]),
            "total_duration_ms": (
                arm_results["with_expertise"]["total_duration_including_expertise_overhead_ms"]
                - arm_results["baseline"]["total_duration_including_expertise_overhead_ms"]),
            "total_cost_microusd": _delta_cost(
                arm_results["with_expertise"]["total_cost_including_expertise_overhead_microusd"],
                arm_results["baseline"]["total_cost_including_expertise_overhead_microusd"]),
        },
        "interpretation_limit": (
            "descriptive paired results only; case selection, independent expected "
            "outcomes, evidence quality, assignment and causal inference are not validated"),
    }


def _is_correct(expected: str, observed: str) -> bool:
    return ((expected == "verified" and observed == "verified")
            or (expected == "escalation_required" and observed == "escalated"))


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise OutcomeValidationError(f"{name} must be nonempty text of at most 512 chars")
    return value


def _metrics(values: tuple[Any, ...], name: str) -> int:
    return sum(_metric(value, name) for value in values)


def _optional_metrics(values: tuple[Any, ...], name: str) -> int | None:
    normalized = [_optional_metric(value, name) for value in values]
    if any(value is None for value in normalized):
        return None
    return sum(value for value in normalized if value is not None)


def _optional_metric(value: Any, name: str) -> int | None:
    if value is None:
        return None
    return _metric(value, name)


def _delta_cost(with_expertise: int | None, baseline: int | None) -> int | None:
    if with_expertise is None or baseline is None:
        return None
    return with_expertise - baseline


def _metric(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _MAX_METRIC:
        raise OutcomeValidationError(f"{name} must be a bounded nonnegative integer")
    return value
