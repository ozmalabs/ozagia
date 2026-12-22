"""Pure eligibility gate for an independently recomputed inference review."""

import math

from ._delta.inference_routing import _digest


def check_review(proposal, report):
    """Return ``None`` for a valid improving review; otherwise raise ``ValueError``.

    The caller is responsible for recomputing the report from its source evidence.
    This function validates its bindings and eligibility summary only.
    """
    if type(proposal) is not dict or type(report) is not dict:
        raise ValueError("Expected proposal and review objects")
    try:
        if proposal.get("changed") is not True or proposal.get("promotion") != "none":
            raise ValueError("Proposal has no graph change")
        minimum = proposal.get("min_samples")
        if type(minimum) is not int or minimum < 10:
            raise ValueError("Invalid sample floor")
        if report.get("schema") != "ozagia.inference.review.v1":
            raise ValueError("Invalid review schema")
        if report.get("promotion") != "none":
            raise ValueError("Review must not promote")
        if report.get("proposal_digest") != _digest(proposal):
            raise ValueError("Proposal digest mismatch")
        if report.get("training_digest") != proposal.get("training_digest"):
            raise ValueError("Training digest mismatch")
        candidate = proposal["graph"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Malformed proposal or review") from exc

    if report.get("baseline") != proposal.get("expected") or report.get(
        "candidate"
    ) != candidate.get("revision"):
        raise ValueError("Review graph binding mismatch")
    if (
        not isinstance(report.get("holdout_digest"), str)
        or not report["holdout_digest"]
        or report["holdout_digest"] == report["training_digest"]
    ):
        raise ValueError("Holdout evidence must be distinct")
    if type(report.get("trajectories")) is not int or report["trajectories"] < proposal.get(
        "min_samples", 1
    ):
        raise ValueError("Insufficient holdout trajectories")

    metrics = report.get("metrics")
    if type(metrics) is not dict or set(metrics) != {
        "latency_mae_ms",
        "quality_brier",
        "mixed_trajectories",
        "promotion",
    }:
        raise ValueError("Invalid review metrics")
    if (
        metrics["promotion"] != "none"
        or type(metrics["mixed_trajectories"]) is not int
        or metrics["mixed_trajectories"] != 0
    ):
        raise ValueError("Mixed trajectories or promotion are not eligible")
    strict = False
    for name in ("latency_mae_ms", "quality_brier"):
        summary = metrics[name]
        if type(summary) is not dict or set(summary) != {
            "groups",
            "samples",
            "baseline",
            "candidate",
            "insufficient_groups",
            "regressed_groups",
        }:
            raise ValueError("Invalid metric summary")
        if any(
            type(summary[k]) is not int or summary[k] < 0
            for k in ("groups", "samples", "insufficient_groups", "regressed_groups")
        ):
            raise ValueError("Invalid metric counts")
        for key in ("baseline", "candidate"):
            value = summary[key]
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value) or value < 0
            ):
                raise ValueError("Non-finite or invalid metric")
        if summary["insufficient_groups"] or summary["regressed_groups"]:
            raise ValueError("Insufficient or regressed groups")
        if not summary["groups"] and (
            summary["samples"]
            or summary["baseline"] is not None
            or summary["candidate"] is not None
        ):
            raise ValueError("Unexpected samples for unchanged group")
        if summary["groups"] and (
            summary["samples"] < minimum * summary["groups"]
            or summary["baseline"] is None
            or summary["candidate"] is None
        ):
            raise ValueError("Insufficient metric samples")
        if summary["groups"] and summary["candidate"] > summary["baseline"]:
            raise ValueError("Regressed aggregate")
        if summary["groups"] and summary["candidate"] < summary["baseline"]:
            strict = True
    if not strict:
        raise ValueError("Review has no strict improvement")
    return None
