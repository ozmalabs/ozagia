import json
from hashlib import sha256

import pytest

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
