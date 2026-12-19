"""Derive migration test naming proposals from explicit, disjoint presence expectations."""

import ast
from hashlib import sha256
from ozagia.core.offline_suite import run_suite


def propose_name(source, boundary, module, mounts, scratch, objects):
    present = set(boundary["present_at"])
    absent = set(boundary["absent_at"])
    if present != {"historical_revisions", "current_revision"} or absent != {"downstream_pin"}:
        raise ValueError("unrecognized compatibility expectation")
    tree = ast.parse(source)
    methods = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    ]
    candidates = [
        n
        for n in methods
        if "rejected_by_old_and_current" in n.name and "compatibility_boundary" in ast.unparse(n)
    ]
    if len(candidates) != 1:
        raise ValueError("no unique contradiction")
    node = candidates[0]
    old = node.name
    new = "test_directory_residual_accepted_by_old_and_current_rejected_by_downstream_pin"
    if new in {m.name for m in methods}:
        raise ValueError("duplicate name")
    lines = source.decode().splitlines(keepends=True)
    lines[node.lineno - 1] = lines[node.lineno - 1].replace("def " + old + "(", "def " + new + "(")
    candidate = "".join(lines)
    node.name = new
    if ast.dump(tree) != ast.dump(ast.parse(candidate)):
        raise ValueError("unexpected syntax change")
    import tempfile
    import shutil
    from pathlib import Path

    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        directory = Path(temp) / "conformance"
        test = directory / "suites/core" / (module + ".py")
        test.parent.mkdir(parents=True)
        fixture = "roundtrip/schema-migrations.json"
        (directory / "roundtrip").mkdir()
        shutil.copyfile(mounts["conformance"] / fixture, directory / fixture)
        test.write_text(candidate)
        result = run_suite(
            dict(mounts, conformance=directory), [module], [], scratch, objects=objects
        )
    if (
        result["errors"]
        or result["failures"]
        or result["count"] != len(methods)
        or not any(t.endswith("." + new) for t in result["tests"])
    ):
        raise ValueError("proposal failed")
    return dict(
        status="review_required",
        file=f"conformance/suites/core/{module}.py",
        old=old,
        new=new,
        base=sha256(source).hexdigest(),
        candidate=candidate,
        sha256=sha256(candidate.encode()).hexdigest(),
        result=result,
        approval=None,
        dispatch_authorized=False,
    )
