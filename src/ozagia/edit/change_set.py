"""Reviewed multi-file edits as a durable DAG with explicit partial outcomes."""

import hashlib
import json

from ozagia.edit.dispatch import apply_edit_script
from ozagia.edit.governed import log, relative, workflow_node
from ozagia.edit.code_edit import CodeEditError
from ozagia.integrations.ozma._delta.delta_workflow import Workflow


def change_set(root, items, *, write=False, review=None):
    from graphlib import TopologicalSorter

    if type(items) is not dict or not items:
        raise ValueError("expected a map of edits")
    dependencies = {}
    scripts = {}
    seen = set()
    for key, item in items.items():
        if (
            not isinstance(key, str)
            or not key
            or type(item) is not dict
            or set(item) != {"requires", "script"}
        ):
            raise ValueError("invalid edit node")
        deps = item["requires"]
        if (
            type(deps) is not list
            or any(type(dep) is not str for dep in deps)
            or len(set(deps)) != len(deps)
            or set(deps) - items.keys()
        ):
            raise ValueError("invalid dependency")
        dependencies[key] = deps
        script = item["script"]
        if type(script) is not dict or not script.get("file"):
            raise ValueError("expected edit script")
        file = relative(script["file"])
        if file in seen:
            raise ValueError("combine operations per resource")
        seen.add(file)
        scripts[key] = {
            k: v for k, v in script.items() if k not in ("review", "base_sha256", "apply")
        }
    order = list(TopologicalSorter(dependencies).static_order())
    results = {}
    if not write:
        for key in order:
            result = apply_edit_script(root, scripts[key])
            results[key] = result
            scripts[key].update(review=result["review"], base_sha256=result["base_sha256"])
    else:
        for key in order:
            for field in ("review", "base_sha256"):
                scripts[key][field] = items[key]["script"].get(field)
    nodes = {k: {"requires": dependencies[k], "script": scripts[k]} for k in order}
    unsigned = {
        name: {
            "requires": node["requires"],
            "script": {k: v for k, v in node["script"].items() if k != "approvals"},
        }
        for name, node in nodes.items()
    }
    pin = hashlib.sha256(json.dumps(unsigned, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if not write:
        return {"review": pin, "items": nodes, "previews": results}
    if review != pin:
        raise ValueError("stale change set")
    flow = Workflow(log(root).ledger.path, "change-set:" + pin, dependencies)

    def run(key):
        token = workflow_node.set((pin, key))
        try:
            result = apply_edit_script(root, scripts[key], write=True)
        except CodeEditError as exc:
            results[key] = {"ok": False, "error": str(exc)}
            return False
        finally:
            workflow_node.reset(token)
        results[key] = result
        return result.get("verified") is True and result.get("ok") is True

    status = flow.run({k: lambda key=k: run(key) for k in order})
    return {
        "ok": all(v == "succeeded" for v in status.values()),
        "review": pin,
        "status": status,
        "results": results,
    }
