from copy import deepcopy

import pytest

from ozagia.harness.turn_mesh import GLIMMER, local_graph
from ozagia.integrations.ozma._delta import inference_mesh as sdk
from ozagia.integrations.ozma.inference_calibration import propose


def observations(tmp_path):
    graph = local_graph("lab")
    owner = sdk.Mesh(tmp_path / "lab.db")
    owner.publish(graph, expected=None)

    def dispatch(principal, mesh, key, offer, demand):
        return dict(
            id=demand["id"], offer=key, input=100, output=80, elapsed_ms=2250, result="private"
        )

    resource = owner.bind(
        "tester",
        authorize=lambda *_: True,
        permitted=lambda *args: args[2] == GLIMMER,
        admit=lambda *_: True,
        dispatch=dispatch,
    ).resolve("inference:lab", "tester")
    outcomes = {}
    for i in range(10):
        request = f"r{i}"
        resource.propose(
            dict(
                schema=sdk.REQUEST,
                id=request,
                revision=graph["revision"],
                task="module_build",
                input=100,
                output=80,
                deadline_ms=owner.clock() + 60000,
                capabilities=["code"],
            )
        )
        outcomes[request] = dict(
            attempt=f"attempt-{i}",
            trajectory=f"case-{i}",
            policy="fixture",
            verified=i < 8,
            sequence=i,
            evidence=f"independent-{i}",
        )
    return owner, graph, owner.usage("lab"), outcomes


def test_proposal_is_revision_bound_and_does_not_publish(tmp_path):
    owner, graph, rows, outcomes = observations(tmp_path)
    result = propose(graph, rows, outcomes)
    assert result["changed"] and result["expected"] == graph["revision"]
    expected = deepcopy(graph)
    expected["models"][GLIMMER]["quality"]["module_build"] = 6500
    expected["offers"][GLIMMER]["overhead_ms"] = 250
    expected["revision"] = result["graph"]["revision"]
    assert result["graph"] == expected
    assert owner.snapshot("lab") == graph
    owner.publish(result["graph"], expected=result["expected"])
    with pytest.raises(ValueError, match="Stale"):
        owner.publish(result["graph"], expected=result["expected"])
    with pytest.raises(ValueError, match="Stale"):
        propose(result["graph"], rows, outcomes)


def test_insufficient_or_unmatched_data_never_changes_graph(tmp_path):
    _, graph, rows, outcomes = observations(tmp_path)
    outcomes["r1"]["trajectory"] = outcomes["r0"]["trajectory"]
    assert propose(graph, rows, outcomes)["graph"] == graph
    with pytest.raises(ValueError, match="fully matched"):
        propose(graph, rows[:-1], outcomes)
    rows[0]["receipt"] = None
    with pytest.raises(ValueError, match="Unresolved"):
        propose(graph, rows, outcomes)
