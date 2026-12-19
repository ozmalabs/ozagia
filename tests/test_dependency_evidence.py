from hashlib import sha256
import json
from types import SimpleNamespace
import pytest

from ozagia.core.dependency_evidence import candidates, trace


def test_suite_review_does_not_promote_or_hide_exclusions(tmp_path):
    from ozagia.core.dependency_evidence import review_suites

    work = SimpleNamespace(
        state=tmp_path, snapshot="s", results={"check": dict(task="t", revision="r")}
    )
    path = tmp_path / "implementation.json"
    path.write_text(
        json.dumps(
            dict(snapshot="s", requirements={"t": dict(check="check", stage="adapter_required")})
        )
    )
    common = dict(task="t", snapshot="s", status="suite_passed", dispatch_authorized=False)
    suite = dict(errors=[], failures=0, count=1, tests=["a"], excluded=["module.native"])
    evidence = dict(
        common, approval=None, revision="r", executed=True, inputs={"x": "y"}, result=suite
    )
    name = "a" * 64 + ".json"
    (tmp_path / name).write_text(json.dumps(dict(common, evidence=evidence)))
    row = dict(
        disposition="suite_passed",
        record=name,
        plan=dict(exclude=["native"], gaps=["requires review"]),
    )
    result = dict(snapshot="s", candidates={"t": row})
    review_suites(work, result, {"x": "y"})
    entry = json.loads(path.read_bytes())["requirements"]["t"]
    assert entry["stage"] == "evidence_review" and entry["suite_evidence"]["acceptance"] is None
    assert entry["suite_evidence"]["excluded"] == ["module.native"]
    row["plan"]["exclude"] = []
    with pytest.raises(ValueError):
        review_suites(work, result, {"x": "y"})


def test_qualified_references_are_scoped_and_all_or_nothing():
    task = dict(id="a:p:X", project="a")
    first = dict(
        id="a:q:Q1",
        project="a",
        local_id="Q1",
        owner="a",
        status="candidate",
        readiness="blocked",
        blockers=["other"],
        ci={"state": "unknown"},
        source="q",
        line=3,
    )
    second = dict(first, id="a:q:Q2", local_id="Q2")
    token = "Q1/Q2 readers"
    assert not candidates(task, token, [first, dict(second, project="b")])
    assert not candidates(task, token, [first, second, dict(first, id="a:other:Q1")])
    assert [x["target"] for x in candidates(task, token, [first, second])] == ["a:q:Q1", "a:q:Q2"]
    assert not candidates(task, "Q1 for writes", [first])


def test_mentions_are_not_declared_tasks():
    raw = b"do not start `R-media.impl`"
    m = dict(id="m", root=".", revision="pin", plans=[dict(id="p", digest=sha256(raw).hexdigest())])
    graph = dict(
        tasks=[dict(project="m", plan="p", source="doc")],
        edges=[dict(kind="impacts", state="unresolved", to="m:p:R-media.impl")],
    )
    (item,) = trace(m, graph, lambda *_: raw)["impacts"]
    assert item["citations"] == [1] and not item["declared_task"] and not item["blocking"]
