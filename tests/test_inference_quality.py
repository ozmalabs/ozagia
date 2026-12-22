import pytest

from ozagia.integrations.ozma.inference_quality import quality_updates

GRAPH = dict(revision="r", offers={"o": {"model": "m"}}, models={"m": {"quality": {"code": 6000}}})


def _sample(request, trajectory, verified, sequence=0, *, model="m", task="code"):
    return (
        {
            "request": request,
            "actual": 1,
            "receipt": {"id": request, "offer": "o", "input": 1, "output": 1, "elapsed_ms": 2},
            "decision": {
                "selection": {"offer": "o"},
                "offer": {"model": model},
                "demand": {"task": task, "id": request, "revision": "r"},
            },
        },
        {
            "trajectory": trajectory,
            "sequence": sequence,
            "policy": "p",
            "attempt": request,
            "verified": verified,
            "evidence": "trusted-ref",
        },
    )


def test_updates_count_final_verified_trajectory_and_shrink_prior():
    pairs = [_sample(f"r{i}", f"t{i}", i < 8, model="m") for i in range(10)]
    result = quality_updates(
        GRAPH, [p[0] for p in pairs], {p[0]["request"]: p[1] for p in pairs}, min_samples=10
    )
    assert result["support"] == {"m": {"code": 10}}
    assert result["updates"] == {"m": {"code": 7000}}
    assert result["excluded"] == 0


def test_mult_attempt_trajectory_counts_only_final_and_rejects_mismatch():
    a = _sample("a", "t", True, 0)
    b = _sample("b", "t", False, 1)
    bad = _sample("c", "t", True, 2)
    bad[0]["decision"]["offer"]["model"] = "other"
    outcomes = {x[0]["request"]: x[1] for x in (a, b, bad)}
    result = quality_updates(GRAPH, [a[0], b[0], bad[0]], outcomes, min_samples=1)
    assert result["support"] == {}
    assert result["excluded"] == 1


def test_missing_receipt_and_outcome_are_excluded():
    pair = _sample("r", "t", True)
    pair[0]["receipt"] = None
    result = quality_updates({"models": {"m": {"quality": {}}}}, [pair[0]], {"r": pair[1]})
    assert result == {"updates": {}, "support": {}, "excluded": 1}


def test_validation_and_minimum_support():
    pair = _sample("r", "t", True)
    result = quality_updates(GRAPH, [pair[0]], {"r": pair[1]}, min_samples=2)
    assert result["updates"] == {}
    assert result["support"] == {"m": {"code": 1}}
    with pytest.raises(ValueError):
        quality_updates({"models": {}}, [], {}, min_samples=True)
