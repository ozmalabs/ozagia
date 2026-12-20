import pytest
from ozagia.core import inventory_repair as m


@pytest.mark.parametrize(
    "fault", ["source", "schema", "callback", "promote", "missing", "provider", "owner", "report"]
)
def test_static_repair_holds(fault):
    inv = dict(
        controller_files=372,
        controller_inventory_sha256=m.inventory_review.CURRENT,
        openapi_working_tree_sha256=m.SCHEMA,
        generator_sha256={m.TABLE: m.PRODUCT},
    )
    callback = dict(
        inventory=inv, gate={"pass": True, "unresolved_core_inversions": 0, "unassigned_modules": 0}
    )
    paths = {
        path: dict(
            owner="core",
            handler=handler,
            methods=["get"],
            location="source",
            resolution=dict(rpc_to={"video-streams": ["stream"]}),
        )
        for path, handler in m.NODES.items()
    }
    paths.update({str(n): {} for n in range(961)})
    summary = dict(
        gate_pass=False,
        paths_with_one_owner=963,
        core_owned_paths_with_rpc_to_capability=list(m.NODES),
    )
    ownership = dict(inventory=inv, summary=summary, paths=paths)
    assert len(m.evaluate(callback, ownership)) == 2
    if fault == "source":
        inv["controller_files"] = 370
    elif fault == "schema":
        inv["openapi_working_tree_sha256"] = "changed"
    elif fault == "callback":
        callback["gate"]["pass"] = False
    elif fault == "promote":
        summary["gate_pass"] = True
    elif fault == "missing":
        summary["core_owned_paths_with_rpc_to_capability"].pop()
    elif fault == "provider":
        paths["/api/v1/nodes"]["resolution"]["rpc_to"] = {}
    elif fault == "owner":
        paths["/api/v1/nodes"]["owner"] = "other"
    else:
        with pytest.raises(ValueError):
            m.verify(None, dict(approval=True))
        return
    with pytest.raises(ValueError):
        m.evaluate(callback, ownership)
