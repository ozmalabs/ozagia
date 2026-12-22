from copy import deepcopy

import pytest

from ozagia.harness.turn_mesh import GLIMMER, local_graph
from ozagia.integrations.ozma.inference_candidate import validate_candidate
from ozagia.integrations.ozma.inference_calibration import propose
from ozagia.integrations.ozma._delta.inference_mesh import materialize


def _proposal():
    graph = local_graph("candidate-test")
    fields = {k: deepcopy(v) for k, v in graph.items() if k not in ("schema", "revision")}
    fields["models"][GLIMMER]["quality"]["module_build"] = 6500
    fields["offers"][GLIMMER]["overhead_ms"] = 250
    candidate = materialize(**fields)
    return graph, {
        "schema": "ozagia.inference.calibration.v1",
        "expected": graph["revision"],
        "policy": "fixture",
        "min_samples": 10,
        "trajectories": 10,
        "quality": {
            "updates": {GLIMMER: {"module_build": 6500}},
            "support": {GLIMMER: {"module_build": 10}},
            "excluded": 0,
        },
        "latency": {"updates": {GLIMMER: 250}, "support": {GLIMMER: 10}, "excluded": 0},
        "changed": True,
        "graph": candidate,
        "promotion": "none",
        "training_digest": "a" * 64,
    }


def test_returns_detached_valid_candidate():
    baseline, proposal = _proposal()
    result = validate_candidate(baseline, proposal)
    assert result == proposal["graph"]
    assert result is not proposal["graph"]
    result["models"][GLIMMER]["quality"]["module_build"] = 1
    assert proposal["graph"]["models"][GLIMMER]["quality"]["module_build"] == 6500


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(training_digest="A" * 64),
        lambda p: p.update(training_digest="0" * 63),
        lambda p: p.update(expected=True),
        lambda p: p.update(changed=1),
        lambda p: p.update(promotion="approved"),
        lambda p: p["quality"]["support"][GLIMMER].update(module_build=True),
        lambda p: p["quality"]["updates"][GLIMMER].update(module_build=True),
    ],
)
def test_rejects_malformed_or_type_confused_proposal(mutate):
    baseline, proposal = _proposal()
    mutate(proposal)
    with pytest.raises(ValueError):
        validate_candidate(baseline, proposal)


def test_rejects_unauthorized_edit_and_missing_support():
    baseline, proposal = _proposal()
    proposal["graph"]["expires_ms"] += 1
    with pytest.raises(ValueError):
        validate_candidate(baseline, proposal)
    baseline, proposal = _proposal()
    del proposal["latency"]["support"]
    with pytest.raises(ValueError):
        validate_candidate(baseline, proposal)


def test_accepts_actual_propose_format(tmp_path):
    from test_inference_calibration import observations

    _, baseline, rows, outcomes = observations(tmp_path)
    proposal = propose(baseline, rows, outcomes)
    assert validate_candidate(baseline, proposal) == proposal["graph"]
    outcomes["r1"]["trajectory"] = outcomes["r0"]["trajectory"]
    assert validate_candidate(baseline, propose(baseline, rows, outcomes)) == baseline


def test_rejects_rehashed_price_change():
    graph, proposal = _proposal()
    fields = {k: v for k, v in proposal["graph"].items() if k not in ("schema", "revision")}
    fields["offers"][GLIMMER]["input_rate"] = 100
    proposal["graph"] = materialize(**fields)
    with pytest.raises(ValueError, match="unauthorized"):
        validate_candidate(graph, proposal)
