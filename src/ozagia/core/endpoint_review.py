"""Find missing positive byte-range cases and propose the smallest distinguishing set."""

import ast
from hashlib import sha256
from pathlib import Path

from ozagia.core.coverage_probe import change
from ozagia.core.suite_selection import projection, run
from ozagia.core.supervised import propose
from ozagia.core.work_generation import digest

SOURCE = "controller/media_delivery.py"
FUNCTION = "parse_single_byte_range"
CASES = {
    "end < start": ("bytes=0-0", 1, (0, 0)),
    "len(match[1]) > 20": ("bytes=" + "0" * 20 + "-1", 2, (0, 1)),
    "len(match[2]) > 20": ("bytes=0-" + "0" * 19 + "1", 2, (0, 1)),
}


def controls(raw):
    (fn,) = [
        n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == FUNCTION
    ]
    result = {}
    for node in ast.walk(fn):
        if not isinstance(node, ast.Compare) or ast.unparse(node) not in CASES:
            continue
        key = ast.unparse(node)
        if key in result:
            raise ValueError("duplicate comparison")
        result[key] = change(
            raw,
            dict(
                source_sha256=sha256(raw).hexdigest(),
                line=node.lineno,
                column=node.col_offset,
                operator=type(node.ops[0]).__name__,
            ),
        )
    if result.keys() != CASES.keys():
        raise ValueError("unsupported parser shape")
    return result


def extend(text, keys):
    tree = ast.parse(text)
    (fn,) = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "test_single_byte_range"
    ]
    (decorator,) = fn.decorator_list
    if ast.unparse(decorator.func) != "pytest.mark.parametrize" or ast.literal_eval(
        decorator.args[0]
    ) != ("header", "size", "expected"):
        raise ValueError("unsupported test signature")
    values = decorator.args[1]
    rows = ast.literal_eval(values)
    lines = text.splitlines(keepends=True)
    if not isinstance(values, ast.List) or lines[values.end_lineno - 1].strip() != "],":
        raise ValueError("unsupported parameter layout")
    additions = [CASES[k] for k in keys]
    if any(item in rows for item in additions) or len(set(additions)) != len(additions):
        raise ValueError("duplicate case")
    lines.insert(
        values.end_lineno - 1, "".join("        " + repr(item) + ",\n" for item in additions)
    )
    candidate = "".join(lines)
    values.elts.extend(ast.parse(repr(item), mode="eval").body for item in additions)
    if ast.dump(tree) != ast.dump(ast.parse(candidate)):
        raise ValueError("unexpected test edit")
    return candidate


def search(member, git, packages, scratch, baseline, packet):
    test, files = projection(member, 8, git)
    if baseline["inputs"] != {k: sha256(v).hexdigest() for k, v in files.items()}:
        raise ValueError("source changed")
    variants = controls(files[SOURCE])
    history = []
    selected = []

    def check(data):
        def measure(source):
            return run(member, 8, git, packages, scratch, overlay={test: data, SOURCE: source})[
                "result"
            ]

        healthy = measure(files[SOURCE])
        if (
            healthy["code"] != 0
            or healthy["failed"]
            or len(healthy["passed"]) != 14 + len(selected)
            or not set(baseline["result"]["passed"]) <= set(healthy["passed"])
        ):
            raise ValueError("invalid positive suite")
        survivors = []
        for name, source in variants.items():
            altered = measure(source)
            if sorted(altered["collected"]) != sorted(healthy["collected"]) or altered[
                "code"
            ] not in (0, 1):
                raise ValueError("inconsistent test inventory")
            if not altered["failed"]:
                survivors.append(name)
        history.append(dict(tests=len(healthy["passed"]), survivors=survivors))
        return survivors

    def refine(text, failures):
        remaining = [key for key in CASES if key in failures and key not in selected]
        if not remaining:
            raise ValueError("no remaining distinguishing input")
        selected.append(remaining[0])
        return extend(text, selected)

    report, candidate = propose(
        Path(member["root"]),
        test,
        baseline["inputs"][test],
        packet,
        check,
        [("add distinguishing endpoint", refine)] * len(CASES),
    )
    return dict(report, candidate=candidate, history=history, selected=selected)


def verify(member, git, packages, scratch, report, baseline):
    test, files = projection(member, 8, git)
    candidate = report["candidate"].encode()
    if (
        report["base"] != sha256(files[test]).hexdigest()
        or report["revision"] != member["revision"]
        or sha256(candidate).hexdigest() != report["attempts"][-1]["sha256"]
        or len(report["attempts"]) > 3
        or report["approval"] is not None
    ):
        raise ValueError("unbound repair")

    def measure(raw):
        return run(member, 8, git, packages, scratch, overlay={test: candidate, SOURCE: raw})[
            "result"
        ]

    original = measure(files[SOURCE])
    extra = set(original["passed"]) - set(baseline["result"]["passed"])
    if (
        original["code"]
        or original["failed"]
        or len(extra) != len(report["selected"])
        or len(original["passed"]) != 14 + len(extra)
    ):
        raise ValueError("candidate inventory mismatch")
    detected = {}
    for name in report["selected"]:
        old = name.encode()
        new = old.replace(b" < ", b" <= ").replace(b" > ", b" >= ")
        if files[SOURCE].count(old) != 1 or name not in CASES:
            raise ValueError("unbound control")
        altered = measure(files[SOURCE].replace(old, new))
        if (
            altered["code"] != 1
            or len(altered["failed"]) != 1
            or altered["failed"][0] not in extra
            or sorted(altered["passed"] + altered["failed"]) != sorted(original["passed"])
        ):
            raise ValueError("control not distinguished")
        detected[name] = altered["failed"][0]
    return dict(
        verified=set(detected.values()) == extra and bool(extra),
        tests=len(original["passed"]),
        detected=detected,
        approval=None,
        dispatch_authorized=False,
    )


def register(work, member, git, packages, task, row, record, check):
    packet = dict(task=dict(id=task), snapshot=work.snapshot, revision=member["revision"])
    scope = [packet, digest(CASES)]
    base = work.results[record]
    key = work.add(
        "ozma-media",
        "endpoint-repair-v1",
        scope,
        lambda: search(member, git, packages, work.state, base, packet),
        heavy=True,
        parents=[record, check],
    )
    row.update(proposal=key, stage="proposal_" + work.records[key]["status"])
    if key not in work.results:
        return
    report = work.results[key]
    if report["status"] != "review_required":
        row["stage"] = "repair_exhausted"
        return
    review = work.add(
        "ozma-media",
        "endpoint-verifier-v1",
        scope,
        lambda: verify(member, git, packages, work.state, report, base),
        heavy=True,
        parents=[key, record],
    )
    row.update(
        baseline_verification=check,
        verification=review,
        stage="verification_" + work.records[review]["status"],
    )
    if review in work.results:
        row["stage"] = (
            "review_required" if work.results[review]["verified"] else "verification_failed"
        )
