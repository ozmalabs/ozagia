import pytest

from ozagia.integrations.ozma.inference_timing import timing_report


def row(request, *, binding=None, task="code", forecast=100, elapsed=120, settled=True):
    binding = binding or {"account": "private-account", "model": "private-model"}
    return {
        "request": request,
        "principal": "private-principal",
        "actual": 1 if settled else None,
        "receipt": {"elapsed_ms": elapsed} if settled else None,
        "decision": {
            "offer": binding,
            "demand": {"task": task},
            "selection": {"metrics": {} if forecast is None else {"latency": forecast}},
        },
    }


def test_timing_report_aggregates_robust_error_without_raw_identifiers():
    rows = [row(str(i), elapsed=actual) for i, actual in enumerate((110, 120, 130))]
    rows += [row("pending", settled=False), row("no-forecast", forecast=None)]
    report = timing_report(rows, min_samples=3)
    assert len(report["groups"]) == 1
    summary = next(iter(report["groups"].values()))
    assert summary == {
        "rows": 5,
        "settled": 4,
        "unresolved": 1,
        "missing_forecast": 1,
        "samples": 3,
        "sufficient_samples": True,
        "p50_abs_error_ms": 20,
        "p90_abs_error_ms": 28,
        "signed_bias_ms": 20,
    }
    assert "private" not in repr(report)


def test_groups_are_opaque_and_separate_bindings_and_tasks():
    report = timing_report(
        [
            row("a"),
            row("b", binding={"account": "different"}),
            row("c", task="design"),
        ]
    )
    assert len(report["groups"]) == 3
    assert all(len(key) == 64 for key in report["groups"])


@pytest.mark.parametrize("bad", [True, -1, float("nan"), "100"])
def test_invalid_forecast_rejected(bad):
    with pytest.raises(ValueError, match="forecast"):
        timing_report([row("a", forecast=bad)])


def test_rejects_duplicate_requests_and_multiple_principals():
    with pytest.raises(ValueError, match="unique"):
        timing_report([row("a"), row("a")])
    other = row("b")
    other["principal"] = "another"
    with pytest.raises(ValueError, match="one principal"):
        timing_report([row("a"), other])


def test_invalid_min_samples_and_elapsed_are_rejected():
    with pytest.raises(ValueError, match="min_samples"):
        timing_report([], min_samples=0)
    with pytest.raises(ValueError, match="elapsed"):
        timing_report([row("a", elapsed=float("inf"))])
