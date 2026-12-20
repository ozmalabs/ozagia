import pytest
from ozagia.core import inventory_review as inv

from ozagia.core.inventory_review import historical, adapter, LEFT, C0, A3


def test_histories_cannot_be_merged_or_rewritten():
    def read(path):
        if path.endswith("provenance.json"):
            return dict(
                controller_files=369,
                controller_inventory_sha256=C0,
                a3_inventory_sha256=C0,
                capability_map_inventory_sha256=C0,
            )
        if path.endswith("core.json"):
            return dict(a3_inventory_sha256=A3)
        return dict(
            inventory=dict(controller_files=370, controller_inventory_sha256=A3, ozma_head=LEFT)
        )

    assert not historical(read)["reconstructed"]
    with pytest.raises(ValueError):
        historical(lambda p: dict(read(p), a3_inventory_sha256=C0))


def test_unsupported_revision_or_blockers_exclude_comparison():
    graph = dict(snapshot_digest="s", members=[dict(id="ozma-controller", revision="unreviewed")])
    task = dict(id="ozma-controller:parity:INV-1", source_revision_state="current", blockers=[])
    assert not adapter(graph, dict(snapshot_digest="s", candidates=[task]), None)
    task["blockers"] = ["missing"]
    assert not adapter(graph, dict(snapshot_digest="s", candidates=[task]), None)


@pytest.mark.parametrize(
    "fault",
    ["history", "missing", "digest", "authority", "parent", "version", "verdict", "revision"],
)
def test_inventory_drift(monkeypatch, fault):
    proposal = dict(
        history=dict(C0=dict(count=369, digest=C0), A3=dict(count=370, digest=A3)),
        inputs={"file": "hash"},
        approval=None,
    )
    pin = inv.digest(proposal)
    monkeypatch.setattr(inv, "REPORT", pin)
    scope = inv.digest([inv.TASK, inv.VERSION])
    rows = {
        "p": dict(scope=dict(inputs=scope), result=proposal),
        "v": dict(scope=dict(inputs=scope, parents={"p": pin}), result=inv.verdict(True)),
    }
    impl = dict(
        requirements={inv.TASK: dict(stage="review_required", proposal="p", verification="v")}
    )
    graph = dict(members=[dict(id="ozma-controller", revision=inv.PIN)])

    def read(key, kind):
        return rows[key]

    inv.audit(graph, impl, read)
    if fault == "history":
        proposal["history"]["C0"]["count"] = 0
    elif fault == "missing":
        proposal["inputs"].clear()
    elif fault == "digest":
        proposal["inputs"]["file"] = "other"
    elif fault == "authority":
        proposal["approval"] = True
    elif fault == "parent":
        rows["v"]["scope"]["parents"] = {}
    elif fault == "version":
        rows["v"]["scope"]["inputs"] = "old"
    elif fault == "revision":
        graph["members"][0]["revision"] = LEFT
    else:
        rows["v"]["result"]["historical_working_tree_reconstructed"] = True
    if fault in ("history", "missing", "digest", "authority"):
        assert inv.verify(None, None, proposal)["verified"] is False
    with pytest.raises(ValueError, match="unbound controller inventory"):
        inv.audit(graph, impl, read)
