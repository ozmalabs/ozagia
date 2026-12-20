import json
from hashlib import sha256

import pytest

from ozagia.core import sdk_evidence as sdk
from ozagia.core.sdk_evidence import CONSUMERS, FIELDS, requests, diff_report


def test_no_owner_claim_is_inferred_from_revision():
    graph = dict(members=[dict(id=k, revision="pin") for k in (*CONSUMERS.values(), "ozma-sdk")])
    contract = dict(
        fields=sorted(FIELDS),
        consumers=list(CONSUMERS),
        format="org.ozma.sdk-consumer-observations/1",
    )
    p = requests(graph, contract)
    assert not p["owner_attestations"] and len(p["requests"]) == 4
    assert all(x["state"] == "unknown" for x in p["requests"])
    with pytest.raises(ValueError):
        requests(graph, dict(contract, fields=[]))


def test_reverse_comparison_requires_original_source_digest():
    def graph(value):
        return dict(nodes={}, edges=[], sources={"path": value})

    def result(left, right):
        return dict(
            nodes=dict(removed=[], added=[], changed=[]),
            edges=dict(removed=[], added=[]),
            sources=dict(removed=[], added=[], changed=[dict(path="path", old=left, new=right)]),
            input_utf8_sha256={
                k: sha256(json.dumps(graph(v), sort_keys=True).encode()).hexdigest()
                for k, v in [("old", left), ("new", right)]
            },
            compatibility="not assessed",
            review_required=True,
        )

    data = dict(old=graph("a"), new=graph("b"), forward=result("a", "b"), reverse=result("b", "a"))
    assert not diff_report(data)["dispatch_authorized"]
    data["reverse"]["sources"]["changed"][0]["new"] = "b"
    with pytest.raises(ValueError):
        diff_report(data)


@pytest.mark.parametrize(
    "fault",
    [
        "consumer",
        "duplicate",
        "revision",
        "source",
        "reverse",
        "inventory",
        "excluded",
        "rebuild",
        "parent",
    ],
)
def test_independent_comparison_refuses_drift(monkeypatch, fault):
    task = sdk.G07 if fault in ("consumer", "duplicate", "revision") else sdk.G08
    graph = dict(
        snapshot_digest="s",
        members=[dict(id=k, revision=sdk.CURRENT) for k in (*CONSUMERS.values(), "ozma-sdk")],
    )
    queue = dict(
        snapshot_digest="s",
        candidates=[dict(id=task, blockers=[], source_revision_state="current")],
    )
    tests = ["first", "second"]
    result = dict(tests=tests, count=2, excluded=[], failures=0, failed_tests=[], errors=[])
    monkeypatch.setitem(sdk.SUITES, task, ("module", 2, sdk.digest(tests)))
    monkeypatch.setattr(sdk, "run_suite", lambda *args: result)
    contract = dict(
        fields=sorted(FIELDS),
        consumers=list(CONSUMERS),
        format="org.ozma.sdk-consumer-observations/1",
    )
    monkeypatch.setattr(sdk, "inspect_sdk", lambda *args: contract)
    report = dict(
        forward=dict(sources=["a"]),
        reverse=dict(sources=["b"]),
        approval=None,
        dispatch_authorized=False,
    )
    monkeypatch.setattr(sdk, "REPORT", sdk.digest(report))
    monkeypatch.setattr(sdk, "snapshots", lambda *args: json.loads(json.dumps(report)))
    _, propose, verify = sdk.adapters(graph, queue, None, None, None, None, {})[task]
    p = propose(None)
    check = verify(p)
    assert check["verified"] is True
    impl = dict(requirements={task: dict(stage="review_required", proposal="p", verification="v")})
    records = {
        "p": dict(result=p, digest=sdk.digest(p), scope=dict(inputs="version")),
        "v": dict(scope=dict(inputs="version", parents={"p": sdk.digest(p)}), result=check),
    }

    def read(key, kind):
        return records[key]

    sdk.audit(graph, impl, read)
    if fault == "consumer":
        p["requests"][0] = p["requests"][1]
    elif fault == "duplicate":
        contract["fields"].append(contract["fields"][0])
        with pytest.raises(ValueError):
            propose(None)
    elif fault == "revision":
        p["requests"][1]["sdk_revision"] = "other"
    elif fault == "source":
        p["forward"]["sources"] = []
    elif fault == "reverse":
        p["reverse"]["sources"] = ["a"]
    elif fault == "inventory":
        tests[1] = tests[0]
    elif fault == "excluded":
        result["excluded"] = ["skipped"]
    elif fault == "rebuild":
        report["forward"]["sources"] = []
    else:
        records["v"]["scope"]["parents"] = {}
    if fault != "parent":
        assert verify(p)["verified"] is False
    if fault != "rebuild":
        with pytest.raises(ValueError):
            sdk.audit(graph, impl, read)
