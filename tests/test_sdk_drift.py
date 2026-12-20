import pytest

from ozagia.core import sdk_drift as m


@pytest.mark.parametrize(
    "fault", ["native", "error", "missing", "extra", "changed", "wrong_test", "count"]
)
def test_c2_comparison_scope(monkeypatch, fault):
    before = dict(
        excluded=["native"], count=1, tests=[m.FAILURE], errors=[], failures=0, failed_tests=[]
    )
    monkeypatch.setattr(m, "SUITE", m.digest(before))
    old = {str(i): "hash" for i in range(7)}
    current = {**old, "code-graph/draft-1": m.ADDED}
    control = dict(before, failures=1, failed_tests=[m.FAILURE])
    result = dict(
        previous=old, current=current, before=before, after=before.copy(), old_spec=control
    )
    m.validate(result)
    if fault == "native":
        result["after"]["excluded"] = []
    elif fault == "error":
        control["errors"] = ["setup"]
    elif fault == "missing":
        del current["code-graph/draft-1"]
    elif fault == "extra":
        current["other"] = "hash"
    elif fault == "changed":
        current["0"] = "replaced"
    elif fault == "wrong_test":
        control["failed_tests"] = ["other"]
    else:
        result["after"]["count"] = True
    with pytest.raises(ValueError):
        m.validate(result)
