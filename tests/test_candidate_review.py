import pytest

from ozagia.core import candidate_review as review


def fixture():
    def row(name, readiness, needs, blockers):
        return dict(
            id="p:plan:" + name,
            project="p",
            plan="plan",
            local_id=name,
            needs=needs,
            readiness=readiness,
            blockers=blockers,
            source_revision_state="current",
        )

    a = row("a", "verified_done", [], [])
    a["ci"] = dict(state="passed", revision="r", observed_revision="r")
    b = row("b", "unknown", ["a"], [])
    c = row("c", "blocked", ["a", "b"], [b["id"]])
    edges = [
        {"kind": "depends_on", "from": t["id"], "to": "p:plan:" + n}
        for t in (b, c)
        for n in t["needs"]
    ]
    edges.append({"kind": "impacts", "from": b["id"], "to": c["id"]})
    graph = dict(
        snapshot_digest="snap",
        members=[dict(id="p", revision="r")],
        tasks=[a, b, c],
        edges=edges,
        unresolved_dependencies=[],
    )
    queue = dict(snapshot_digest="snap", candidates=[b], verified_done=[a], ambiguous=[])
    rust = dict(
        snapshot="snap",
        revisions={"p": "r"},
        approval=None,
        dispatch_authorized=False,
        decisions={a["id"]: "not_eligible", b["id"]: "candidate", c["id"]: "not_eligible"},
    )
    queue["blocked"] = [c.copy()]
    return graph, queue, rust


def test_missing_dependent_edge_cannot_hide_blocked_work():
    graph, queue, rust = fixture()
    graph["edges"].pop(2)
    with pytest.raises(ValueError, match="dependency drift"):
        review.verify(graph, queue, rust)


def test_projection_preserves_direct_edges_without_dispatch():
    report = review.verify(*fixture())
    assert report["checked"] == 3 and not report["dispatch_authorized"]
    assert report["candidates"]["p:plan:b"]["prerequisites"] == ["p:plan:a"]
    assert report["dependents"] == {
        "p:plan:c": dict(
            candidates=["p:plan:b"], verified_at_import=["p:plan:a"], other_blockers=[]
        )
    }


@pytest.mark.parametrize(
    "change",
    ["stale", "pin", "duplicate", "swap", "missing", "grant", "blocked", "unresolved", "token"],
)
def test_refuses_drift(change):
    graph, queue, rust = fixture()
    a, b, c = graph["tasks"]
    if change == "stale":
        a["ci"]["observed_revision"] = "old"
    elif change == "pin":
        rust["revisions"]["p"] = "other"
    elif change == "duplicate":
        queue["candidates"].append(b)
    elif change == "swap":
        rust["decisions"][c["id"]] = "candidate"
    elif change == "missing":
        graph["edges"].pop(0)
    elif change == "grant":
        rust["approval"] = "yes"
    elif change == "blocked":
        c["blockers"] = []
    elif change == "unresolved":
        graph["unresolved_dependencies"] = [dict(task=b["id"])]
    else:
        b["needs"] = ["other"]
    with pytest.raises(ValueError):
        review.verify(graph, queue, rust)
