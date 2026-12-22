import pytest

from ozagia.integrations.ozma.inference_latency import latency_updates


def sample(request, *, elapsed=120, forecast=100, revision="r1", offer_id="o1", binding=None):
    binding = binding or {"account": "a", "model": "m"}
    return {
        "request": request,
        "actual": 0,
        "receipt": {"id": request, "offer": offer_id, "elapsed_ms": elapsed},
        "decision": {
            "demand": {"revision": revision, "id": request},
            "offer": binding,
            "selection": {"offer": offer_id, "metrics": {"latency": forecast}},
        },
    }


GRAPH = {"revision": "r1", "offers": {"o1": {"account": "a", "model": "m"}, "o2": {"account": "b"}}}


def test_returns_additive_positive_residual_allowance_per_offer():
    rows = [sample(str(i), elapsed=120 + i) for i in range(10)]
    result = latency_updates(GRAPH, rows)
    assert result["support"] == {"o1": 10, "o2": 0}
    assert result["updates"]["o1"] == 24
    assert result["updates"]["o2"] == 0
    assert result["excluded"] == 0


def test_only_settled_exact_revision_and_deployment_rows_count():
    wrong_revision = sample("old", revision="r0")
    wrong_binding = sample("wrong", binding={"account": "other"})
    pending = sample("pending")
    pending["receipt"] = pending["actual"] = None
    result = latency_updates(GRAPH, [wrong_revision, wrong_binding, pending])
    assert result == {"updates": {"o1": 0, "o2": 0}, "support": {"o1": 0, "o2": 0}, "excluded": 3}


def test_rare_slow_calls_do_not_inflate_the_estimate():
    rows = [sample(str(i), elapsed=90 if i < 8 else 100 + i) for i in range(10)]
    result = latency_updates(GRAPH, rows, min_samples=2)
    assert result["support"]["o1"] == 10
    assert result["updates"]["o1"] == 0


@pytest.mark.parametrize("min_samples", [0, True, -1])
def test_strict_min_samples(min_samples):
    with pytest.raises(ValueError, match="min_samples"):
        latency_updates(GRAPH, [], min_samples=min_samples)


def test_rejects_duplicate_request_and_invalid_elapsed():
    with pytest.raises(ValueError, match="unique"):
        latency_updates(GRAPH, [sample("x"), sample("x")])
    with pytest.raises(ValueError, match="elapsed"):
        latency_updates(GRAPH, [sample("x", elapsed=True)])


def test_does_not_mutate_graph_or_rows():
    row = sample("x")
    before = repr((GRAPH, row))
    latency_updates(GRAPH, [row], min_samples=1)
    assert repr((GRAPH, row)) == before
