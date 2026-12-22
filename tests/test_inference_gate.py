from copy import deepcopy

import pytest

from ozagia.integrations.ozma._delta.inference_routing import _digest
from ozagia.integrations.ozma.inference_gate import check_review
from ozagia.integrations.ozma.inference_review import review
from test_inference_review import trial


def eligible(tmp_path):
    _, baseline, proposal, training, holdout = trial(tmp_path)
    report = review(baseline, proposal, training, holdout)
    return proposal, report


def test_accepts_recomputed_improving_review(tmp_path):
    proposal, report = eligible(tmp_path)
    assert check_review(proposal, report) is None


@pytest.mark.parametrize("field", ["schema", "proposal_digest", "training_digest", "promotion"])
def test_rejects_invalid_bindings_and_promotion(tmp_path, field):
    proposal, report = eligible(tmp_path)
    report = deepcopy(report)
    report[field] = "bad"
    with pytest.raises(ValueError):
        check_review(proposal, report)


def test_rejects_same_evidence_digest(tmp_path):
    proposal, report = eligible(tmp_path)
    report["holdout_digest"] = report["training_digest"]
    with pytest.raises(ValueError):
        check_review(proposal, report)


@pytest.mark.parametrize(
    "summary_field", ["insufficient_groups", "regressed_groups", "mixed_trajectories"]
)
def test_rejects_ineligible_metrics(tmp_path, summary_field):
    proposal, report = eligible(tmp_path)
    report = deepcopy(report)
    if summary_field == "mixed_trajectories":
        report["metrics"][summary_field] = 1
    else:
        report["metrics"]["quality_brier"][summary_field] = 1
    with pytest.raises(ValueError):
        check_review(proposal, report)


def test_rejects_nonfinite_and_no_improvement(tmp_path):
    proposal, report = eligible(tmp_path)
    bad = deepcopy(report)
    bad["metrics"]["quality_brier"]["baseline"] = float("nan")
    with pytest.raises(ValueError):
        check_review(proposal, bad)
    bad = deepcopy(report)
    for summary in (bad["metrics"]["latency_mae_ms"], bad["metrics"]["quality_brier"]):
        summary["baseline"] = summary["candidate"]
    with pytest.raises(ValueError):
        check_review(proposal, bad)


def test_rejects_proposal_digest_change(tmp_path):
    proposal, report = eligible(tmp_path)
    proposal = deepcopy(proposal)
    proposal["training_digest"] = _digest({"changed": True})
    with pytest.raises(ValueError):
        check_review(proposal, report)
