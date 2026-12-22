import json
from copy import deepcopy

import pytest

from ozagia.integrations.ozma.inference_calibration import propose
from ozagia.integrations.ozma.inference_review import review
from test_inference_calibration import observations


def trial(tmp_path):
    owner, graph, rows, outcomes = observations(tmp_path)
    train = (rows, outcomes)
    proposal = propose(graph, *train)
    test_rows, test_outcomes = deepcopy(rows), {}
    for i, row in enumerate(test_rows):
        key = f"hold-{i}"
        outcome = outcomes[row["request"]]
        row["request"] = row["receipt"]["id"] = row["decision"]["demand"]["id"] = key
        row["receipt"]["elapsed_ms"] = 2300
        test_outcomes[key] = dict(
            outcome, trajectory=f"new-{i}", attempt=f"second-{i}", evidence=f"verified-{i}"
        )
    return owner, graph, proposal, train, (test_rows, test_outcomes)


def test_offline_review_is_order_independent_and_does_not_publish(tmp_path):
    owner, graph, proposal, train, holdout = trial(tmp_path)
    report = review(graph, proposal, train, holdout)
    train[0].reverse()
    holdout[0].reverse()
    assert review(graph, proposal, train, holdout) == report
    assert report["promotion"] == "none" and report["trajectories"] == 10
    assert report["metrics"]["latency_mae_ms"]["baseline"] == 300
    assert report["metrics"]["latency_mae_ms"]["candidate"] == 50
    assert report["metrics"]["quality_brier"]["baseline"] == 0.25
    assert report["metrics"]["quality_brier"]["candidate"] == pytest.approx(0.1825)
    assert report["training_digest"] != report["holdout_digest"]
    assert owner.snapshot("lab") == graph
    for private in ("tester", "independent-", "hold-", "glimmer"):
        assert private not in json.dumps(report)


@pytest.mark.parametrize("field", ["attempt", "trajectory", "evidence"])
def test_rejects_holdout_overlap(tmp_path, field):
    _, graph, proposal, train, holdout = trial(tmp_path)
    holdout[1]["hold-0"][field] = train[1]["r0"][field]
    with pytest.raises(ValueError, match="overlap"):
        review(graph, proposal, train, holdout)


def test_rejects_reused_and_substituted_evidence(tmp_path):
    _, graph, proposal, train, holdout = trial(tmp_path)
    with pytest.raises(ValueError, match="requests overlap"):
        review(graph, proposal, train, train)
    train[1]["r1"]["evidence"] = "different-reference"
    with pytest.raises(ValueError, match="reproduce"):
        review(graph, proposal, train, holdout)


def test_holdout_detects_regression_and_insufficient_support(tmp_path):
    _, graph, proposal, train, (rows, outcomes) = trial(tmp_path)
    for row in rows:
        row["receipt"]["elapsed_ms"] = 2000
    del outcomes[rows.pop()["request"]]
    result = review(graph, proposal, train, (rows, outcomes))["metrics"]
    assert result["latency_mae_ms"]["regressed_groups"] == 1
    assert result["quality_brier"]["insufficient_groups"] == 1
    rows[0]["decision"]["demand"]["revision"] = "stale"
    with pytest.raises(ValueError, match="mismatch"):
        review(graph, proposal, train, (rows, outcomes))
