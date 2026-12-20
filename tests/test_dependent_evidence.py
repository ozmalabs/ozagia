import json
from hashlib import sha256

import pytest

from ozagia.core import dependent_evidence as review


def sample(tmp_path):
    common = dict(snapshot="s", task="t", status="suite_passed", dispatch_authorized=False)
    result = dict(
        count=1, tests=["test_one"], excluded=["native"], errors=[], failures=0, failed_tests=[]
    )
    ev = dict(common, revision="r", approval=None, inputs={}, result=result, executed=True)
    link = dict(
        record="0" * 64 + ".json",
        inputs=review.digest({}),
        tests=1,
        excluded=["native"],
        executed=True,
        acceptance=None,
        coverage={"errors": 3},
    )

    def save():
        raw = json.dumps(dict(common, evidence=ev)).encode()
        (tmp_path / link["record"]).write_bytes(raw)
        link["sha256"] = sha256(raw).hexdigest()

    save()
    return ev, link, save


def test_retains_exclusions_and_control_errors(tmp_path):
    _, link, _ = sample(tmp_path)
    out = review.suite(tmp_path, link, "t", "r", "s")
    assert (
        out["coverage"]["errors"] == 3
        and out["excluded"] == ["native"]
        and out["acceptance"] is None
    )


@pytest.mark.parametrize(
    "change", ["revision", "task", "approval", "duplicate", "excluded", "failure", "lost", "path"]
)
def test_reject_misleading_evidence(tmp_path, change):
    ev, link, save = sample(tmp_path)
    if change in ("revision", "task", "approval"):
        ev[change] = "other"
    elif change == "duplicate":
        ev["result"]["tests"] *= 2
    elif change == "excluded":
        ev["result"]["excluded"] = []
    elif change == "failure":
        ev["result"]["failed_tests"] = ["test_one"]
    save()
    if change == "lost":
        (tmp_path / link["record"]).unlink()
    if change == "path":
        link["record"] = "../other"
    with pytest.raises(ValueError):
        review.suite(tmp_path, link, "t", "r", "s")


def test_design_only_rejects_proposal(tmp_path):
    source = dict(source="plan", line=1, ci={"state": "unknown"}, owner="owner")
    checked = dict(
        source="plan", line=1, task="t", revision="r", approval=None, dispatch_authorized=False
    )
    graph = dict(candidates={"t": dict(mode="design_only", revision="r", prerequisites=[])})
    entry = dict(stage="design_only", check="check", proposal="unexpected")
    with pytest.raises(ValueError):
        review.join(tmp_path, "s", "t", source, entry, graph, lambda *_: dict(result=checked))
