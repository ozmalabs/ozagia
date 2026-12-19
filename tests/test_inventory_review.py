import pytest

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
