import pytest

import json

from ozagia.core.drain_review import audit, portfolio_index, review_index


def fixture():
    task = dict(
        id="a",
        project="p",
        source_revision_state="current",
        status="planned",
        blockers=[],
        readiness="unknown",
    )
    graph = dict(snapshot_digest="s", tasks=[task], members=[dict(id="p", revision="r")])
    queue = dict(
        snapshot_digest="s",
        blocked=[],
        unknown=[],
        candidates=[task.copy()],
        verified_done=[],
        ambiguous=[],
    )
    report = dict(
        task=task.copy(),
        snapshot="s",
        ok=True,
        mode="review only",
        revision="r",
        dispatch_authorized=False,
        blockers=[],
    )
    latest = dict(
        snapshot="s",
        dispatch_authorized=False,
        selected=None,
        candidates={"a": report},
        queue=dict(blocked=0, unknown=0, candidates=1, verified_done=0),
    )
    return graph, queue, latest


@pytest.mark.parametrize(
    "mutation",
    ["id", "revision", "dispatch", "mode", "source", "blockers", "selected", "duplicate"],
)
def test_same_size_queue_cannot_mask_drift(mutation):
    g, q, latest = fixture()
    assert portfolio_index(g, q, latest)
    row = latest["candidates"]["a"]
    if mutation == "id":
        latest["candidates"]["b"] = latest["candidates"].pop("a")
    elif mutation == "revision":
        row["revision"] = "new"
    elif mutation == "dispatch":
        row["dispatch_authorized"] = True
    elif mutation == "mode":
        row["mode"] = "live"
    elif mutation == "source":
        row["task"]["source_revision_state"] = "stale"
    elif mutation == "blockers":
        q["candidates"][0]["blockers"] = ["other"]
    elif mutation == "selected":
        latest["selected"] = "a"
    else:
        g["tasks"] *= 2
    with pytest.raises(ValueError):
        portfolio_index(g, q, latest)


def test_proposal_must_match_published_link_and_verifier():
    impl = dict(
        requirements={
            "a": dict(stage="review_required", check="c", proposal="p", verification="v")
        },
        proposal_reconciliation="key",
        combined_ranges="batch",
    )
    queue = dict(engineering={"review_required": ["a"]}, proposal_reconciliation="key")
    link = dict(proposal="p", verification="v")
    record = dict(
        scope=dict(parents=["c", "p", "v", "batch"]),
        result=dict(links={"a": link}, verified=True, acceptance=None),
    )

    def check():
        return review_index(impl, queue, {}, lambda key, kind: record)

    assert check()
    link["verification"] = "other"
    with pytest.raises(ValueError, match="swapped"):
        check()
    queue.pop("proposal_reconciliation")
    with pytest.raises(ValueError, match="stale"):
        check()
    impl.pop("proposal_reconciliation")
    with pytest.raises(ValueError, match="missing proposal"):
        check()


def test_missing_classification():
    with pytest.raises(ValueError, match="missing control"):
        review_index(dict(requirements={}), dict(engineering={}), dict(findings={"x": {}}), None)


def test_unverified_packet_needs_attention(tmp_path):
    graph, queue, latest = fixture()
    common = dict(snapshot="s", dispatch_authorized=False, pins=dict(runtime="r"),
                  independent_review=None, gate_packet=None, packet_verified=False, packet_check=None)
    for name, value in {"graph": graph, "queue": queue, "latest": latest, "implementation": common,
                        "diagnoses": common, "decision-queue": common, "handover-review": common}.items():
        (tmp_path / (name + ".json")).write_text(json.dumps(value))
    with pytest.raises(ValueError, match="needs verification"):
        audit(tmp_path, tmp_path, "s", "r", {})


def test_no_studio_promotion():
    task = "ozmastudio:delivery:R03"
    with pytest.raises(ValueError, match="Studio"):
        review_index(dict(requirements={task: dict(stage="evidence_review")}), {}, {}, None)
