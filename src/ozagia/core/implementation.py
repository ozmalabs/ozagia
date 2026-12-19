"""Plan-local prerequisite proposals and verified, review-only implementation stages."""

import ast
import difflib
import graphlib
from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core.round_loop import save


def prerequisite(token, task, index, edges):
    prefix = task.rsplit(":", 1)[0] + ":"
    span = re.fullmatch(r"([A-Z]+)(\d+)\s*[-–]\s*\1(\d+)", token)
    if span:
        stem, start, end = span.groups()
        if not 0 <= int(end) - int(start) < 100:
            return {"status": "ambiguous"}
        names = [stem + str(n) for n in range(int(start), int(end) + 1)]
    elif letters := re.fullmatch(r"([A-Z]+\d+)([a-z])\s*[-–]\s*\1([a-z])", token):
        stem, start, end = letters.groups()
        if start >= end:
            return {"status": "ambiguous"}
        names = [stem + chr(i) for i in range(ord(start), ord(end) + 1)]
    elif re.fullmatch(r"[A-Z]+\d+(?:\.\d+)?[a-z]?", token):
        names = [token]
    else:
        return {"status": "manual", "reason": "requires interpretation"}
    targets = [prefix + name for name in names]
    if not set(targets) <= index.keys():
        return {"status": "incomplete", "missing": sorted(set(targets) - index.keys())}
    stack, seen = targets.copy(), set()
    while stack:
        node = stack.pop()
        if node == task:
            return {"status": "cycle"}
        if node not in seen:
            seen.add(node)
            stack.extend(edges.get(node, ()))
    return {"status": "proposed", "depends_on": targets}


def inspect_requirement(row, member, index, edges, git):
    task = row["task"]
    source = index[task]
    (plan,) = [p for p in member["plans"] if p["id"] == source["plan"]]
    root = Path(member["root"])
    rev = member["revision"]
    raw = git(root, "show", rev + ":" + source["source"])
    if sha256(raw).hexdigest() != plan["digest"] or row["line"] != source["line"]:
        raise ValueError("unbound requirement")
    anchor = raw.decode().splitlines()[row["line"] - 1]
    refs = []
    for ref in row["references"]:
        if ref["status"] != "located":
            refs.append(ref)
            continue
        (path,) = ref["matches"]
        if Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError("unsafe reference")
        blob = rev + ":" + path
        if int(git(root, "cat-file", "-s", blob)) > 2_000_000:
            refs.append({"path": path, "status": "size_review"})
            continue
        data = git(root, "show", blob)
        item = {"path": path, "digest": sha256(data).hexdigest(), "status": "located"}
        if path.endswith(".py"):
            tree = ast.parse(data)
            item.update(
                status="parsed",
                tests=[
                    n.name
                    for n in ast.walk(tree)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name.startswith("test_")
                ],
            )
        elif path.endswith(".json"):
            item.update(status="parsed", shape=type(json.loads(data)).__name__)
        refs.append(item)
    proposals = {t: prerequisite(t, task, index, edges) for t in row["suggestions"]}
    return {
        "task": task,
        "revision": rev,
        "source": source["source"],
        "anchor": anchor,
        "line": row["line"],
        "references": refs,
        "prerequisites": proposals,
        "approval": None,
        "dispatch_authorized": False,
    }


def propose_ranges(checked, member, git):
    path = checked["source"]
    raw = git(Path(member["root"]), "show", member["revision"] + ":" + path)
    lines = raw.decode().splitlines(keepends=True)
    n = checked["line"] - 1
    original = lines.copy()
    changes = {}
    for token, decision in checked["prerequisites"].items():
        if decision["status"] != "proposed" or len(decision["depends_on"]) < 2:
            continue
        if lines[n].count(token) != 1:
            raise ValueError("ambiguous anchor")
        names = [t.rsplit(":", 1)[1] for t in decision["depends_on"]]
        lines[n] = lines[n].replace(token, ", ".join(names))
        changes[token] = names
    if not changes:
        raise ValueError("no applicable range")
    return dict(
        task=checked["task"],
        source=path,
        revision=member["revision"],
        line=n + 1,
        base=sha256(raw).hexdigest(),
        changes=changes,
        replacement=lines[n],
        diff="".join(difflib.unified_diff(original, lines, "a/" + path, "b/" + path)),
        approval=None,
    )


def verify_ranges(proposal, member, git, index, edges):
    task = proposal["task"]
    row = index[task]
    raw = git(Path(member["root"]), "show", member["revision"] + ":" + row["source"])
    lines = raw.decode().splitlines(keepends=True)
    n = row["line"] - 1
    if (
        proposal["base"] != sha256(raw).hexdigest()
        or proposal["source"] != row["source"]
        or proposal["revision"] != member["revision"]
        or proposal["line"] != n + 1
        or not proposal["changes"]
    ):
        return {"verified": False}
    original = lines.copy()
    lookup = {
        v["local_id"]: k
        for k, v in index.items()
        if v["project"] == row["project"] and v["plan"] == row["plan"]
    }
    targets = []
    for token, names in proposal["changes"].items():
        if token not in row["needs"] or token not in row["unknown_dependencies"] or len(names) < 2:
            return {"verified": False}
        if token not in (names[0] + "–" + names[-1], names[0] + "-" + names[-1]):
            return {"verified": False}
        for left, right in zip(names, names[1:]):
            digits = re.fullmatch(r"([A-Z]+)(\d+)", left)
            expected = (
                digits[1] + str(int(digits[2]) + 1)
                if digits
                else left[:-1] + chr(ord(left[-1]) + 1)
            )
            if right != expected:
                return {"verified": False}
        targets.extend(lookup[name] for name in names)
        lines[n] = lines[n].replace(token, ", ".join(names), 1)
    sorter = graphlib.TopologicalSorter(edges)
    sorter.add(task, *targets)
    sorter.prepare()
    diff = "".join(
        difflib.unified_diff(original, lines, "a/" + row["source"], "b/" + row["source"])
    )
    return dict(
        verified=lines[n] == proposal["replacement"] and diff == proposal["diff"] and bool(diff),
        targets=targets,
        scope="single prerequisite expansion; no graph changes",
    )


def verify_test_rename(proposal, source, module, mounts, scratch, objects):
    """Reconstruct the sole permitted change from the original and rerun both inventories."""
    from tempfile import TemporaryDirectory
    from ozagia.core.offline_suite import run_suite

    old, new = proposal["old"], proposal["new"]
    path = "suites/core/" + module + ".py"
    if (
        not all(re.fullmatch(r"test_[a-z0-9_]+", name) for name in (old, new, module))
        or old == new
        or proposal["file"] != "conformance/" + path
        or proposal["base"] != sha256(source).hexdigest()
        or source.count(("def " + old + "(").encode()) != 1
    ):
        return {"verified": False}
    rebuilt = source.replace(("def " + old + "(").encode(), ("def " + new + "(").encode())
    if (
        rebuilt != proposal["candidate"].encode()
        or sha256(rebuilt).hexdigest() != proposal["sha256"]
    ):
        return {"verified": False}
    before = run_suite(mounts, [module], [], scratch, objects=objects)
    expected = [t.removesuffix(old) + new if t.endswith("." + old) else t for t in before["tests"]]
    with TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        (root / path).parent.mkdir(parents=True)
        (root / path).write_bytes(rebuilt)
        fixture = "roundtrip/schema-migrations.json"
        (root / fixture).parent.mkdir()
        (root / fixture).write_bytes((mounts["conformance"] / fixture).read_bytes())
        after = run_suite(dict(mounts, conformance=root), [module], [], scratch, objects=objects)
    ok = (
        before["count"] == after["count"] == len(set(expected))
        and expected != before["tests"]
        and sorted(expected) == sorted(after["tests"])
        and not any(x["errors"] or x["failures"] for x in (before, after))
    )
    return dict(verified=ok, before=before, after=after, scope="test name only")


def implement(work, ranked, graph, git, adapters, *, range_plans=(), restricted=()):
    """Only a registered adapter can propose files. A separate callback must verify them."""
    if not ranked:
        return
    index = {t["id"]: t for t in graph["tasks"]}
    members = {m["id"]: m for m in graph["members"]}
    edges = {}
    for edge in graph["edges"]:
        if edge["kind"] == "depends_on":
            edges.setdefault(edge["from"], []).append(edge["to"])
    rows = {}
    for row in ranked["ranked"]:
        task = row["task"]
        project = index[task]["project"]
        member = members[project]
        key = work.add(
            project,
            "requirement-check-v1",
            row,
            lambda r=row, m=member: inspect_requirement(r, m, index, edges, git),
        )
        entry = rows[task] = {
            "check": key,
            "stage": work.records[key]["status"],
            "affected": len(row["affected"]),
        }
        if key not in work.results:
            continue
        checked = work.results[key]
        entry["dependencies"] = checked["prerequisites"]
        if project in restricted:
            entry["stage"] = "design_only"
            continue
        if (project, index[task]["plan"]) in range_plans and any(
            len(v.get("depends_on", [])) > 1 for v in checked["prerequisites"].values()
        ):
            version = "ranges-v1"

            def propose(c, m=member):
                return propose_ranges(c, m, git)

            def verify(p, m=member):
                return verify_ranges(p, m, git, index, edges)
        elif task in adapters:
            version, propose, verify = adapters[task]
        else:
            entry["stage"] = "dependency_review" if checked["prerequisites"] else "adapter_required"
            continue
        proposal = work.add(
            project,
            "implementation-v1",
            [task, version],
            lambda f=propose, c=checked: f(c),
            parents=[key],
        )
        entry.update(proposal=proposal, stage="proposal_" + work.records[proposal]["status"])
        if proposal not in work.results:
            continue
        test = work.add(
            project,
            "independent-check-v1",
            [task, version],
            lambda f=verify, p=proposal: f(work.results[p]),
            parents=[proposal],
            heavy=True,
        )
        entry.update(verification=test, stage="verification_" + work.records[test]["status"])
        if test in work.results:
            entry["stage"] = (
                "review_required"
                if work.results[test].get("verified") is True
                else "verification_failed"
            )
    save(
        work.state / "implementation.json",
        {
            "snapshot": work.snapshot,
            "requirements": rows,
            "approval": None,
            "dispatch_authorized": False,
        },
    )
