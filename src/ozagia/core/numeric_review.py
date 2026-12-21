"""Infer candidate boundary tests from simple dataclass guards in reviewed projections."""

import ast
from hashlib import sha256
from pathlib import Path
import re

from ozagia.core.coverage_probe import change
from ozagia.core.suite_selection import projection, run
from ozagia.core.supervised import propose


SOURCES = {
    0: "controller/routing/formats.py",
    4: "controller/delivery_offers.py",
    6: "controller/media_workflow.py",
}


def literal(node):
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Mult)
        and isinstance(node.left, ast.Constant)
        and isinstance(node.right, ast.Constant)
    ):
        if node.left.value == "a" and node.right.value == 64:
            return "a" * 64
    value = ast.literal_eval(node)
    if type(value) is str and re.fullmatch(r"[a-zA-Z0-9:/._-]{1,96}", value):
        return value
    raise ValueError("unsupported required argument")


def seed(cls, tests, field):
    fields = [
        n for n in cls.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    ]
    required = [n.target.id for n in fields if n.value is None and n.target.id != field]
    if not required:
        return {}
    for call in ast.walk(tests):
        if (
            not isinstance(call, ast.Call)
            or not isinstance(call.func, ast.Name)
            or call.func.id != cls.name
        ):
            continue
        args = dict(zip([n.target.id for n in fields], call.args))
        args.update({k.arg: k.value for k in call.keywords})
        try:
            return {name: literal(args[name]) for name in required}
        except (KeyError, ValueError, TypeError):
            continue
    return None


def discover(source, test):
    if isinstance(source, str):
        source = source.encode("utf-8")
    tree = ast.parse(test)
    imported = {
        a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names if not a.asname
    }
    results = []
    for cls in ast.parse(source).body:
        if (
            not isinstance(cls, ast.ClassDef)
            or cls.name not in imported
            or not any(
                ast.unparse(d) in ("dataclass", "dataclass(frozen=True)")
                for d in cls.decorator_list
            )
        ):
            continue
        fields = {
            n.target.id
            for n in cls.body
            if isinstance(n, ast.AnnAssign)
            and isinstance(n.target, ast.Name)
            and ast.unparse(n.annotation) in ("int", "int | None")
        }
        for fn in cls.body:
            if not isinstance(fn, ast.FunctionDef) or fn.name != "__post_init__":
                continue
            for statement in fn.body:
                if not isinstance(statement, ast.If) or not isinstance(
                    statement.body[0], ast.Raise
                ):
                    continue
                for node in ast.walk(statement.test):
                    if (
                        not isinstance(node, ast.Compare)
                        or len(node.ops) != 1
                        or not isinstance(node.ops[0], (ast.Lt, ast.LtE))
                    ):
                        continue
                    field = node.left
                    bound = node.comparators[0]
                    if (
                        not isinstance(field, ast.Attribute)
                        or not isinstance(field.value, ast.Name)
                        or field.value.id != "self"
                        or field.attr not in fields
                        or not isinstance(bound, ast.Constant)
                        or type(bound.value) is not int
                        or not 0 <= bound.value < 100000
                        or node.lineno != node.end_lineno
                    ):
                        continue
                    data = seed(cls, tree, field.attr)
                    if data is None:
                        continue
                    minimum = bound.value + int(isinstance(node.ops[0], ast.LtE))
                    data.pop(field.attr, None)
                    results.append(
                        dict(
                            cls=cls.name,
                            field=field.attr,
                            minimum=minimum,
                            seed=data,
                            test_name="test_boundary_" + cls.name.lower() + "_" + field.attr,
                            probe=dict(
                                line=node.lineno,
                                column=node.col_offset,
                                operator=type(node.ops[0]).__name__,
                                source_sha256=sha256(source).hexdigest(),
                            ),
                        )
                    )
    return results[:3]


def additions(text, choices):
    for item in choices:

        def constructor(value):
            args = {**item["seed"], item["field"]: value}
            return item["cls"] + "(" + ", ".join(f"{k}={v!r}" for k, v in args.items()) + ")"

        if "def " + item["test_name"] + "(" in text:
            raise ValueError("duplicate test")
        text = (
            text.rstrip()
            + f"\n\n\ndef {item['test_name']}():\n    value = {constructor(item['minimum'])}\n    assert value.{item['field']} == {item['minimum']}\n    with pytest.raises(ValueError):\n        {constructor(item['minimum'] - 1)}\n"
        )
    ast.parse(text)
    return text


def declaration_order(source, test, choices):
    # Journal JSON sorts object keys. Recover constructor order from pinned source.
    from ozagia.core.work_generation import digest
    available = discover(source, test)
    by_digest = {digest(item): item for item in available}
    if not choices or len(set(map(digest, choices))) != len(choices):
        raise ValueError('missing or repeated boundary')
    try:
        return [by_digest[digest(item)] for item in choices]
    except KeyError as exc:
        raise ValueError('boundary differs from pinned source') from exc


def repair(member, phase, git, packages, scratch, base, packet, choices):
    test, files = projection(member, phase, git)
    source = SOURCES[phase]
    if choices:
        choices = declaration_order(files[source], files[test], choices)
    selected = []
    checks = []

    def measure(data, raw):
        return run(member, phase, git, packages, scratch, overlay={test: data, source: raw})[
            "result"
        ]

    def check(data):
        clean = measure(data, files[source])
        expected = base["result"]["passed"] + [test + "::" + x["test_name"] for x in selected]
        if clean["code"] or clean["failed"] or sorted(clean["passed"]) != sorted(expected):
            raise ValueError("generated case invalid")
        missing = []
        for item in choices:
            control = measure(data, change(files[source], item["probe"]))
            if control["code"] not in (0, 1) or sorted(
                control["passed"] + control["failed"]
            ) != sorted(expected):
                raise ValueError("inventory drift")
            if not control["failed"]:
                missing.append(item["test_name"])
        checks.append(dict(count=len(expected), missing=missing))
        return missing

    def refine(text, failures):
        remaining = [x for x in choices if x["test_name"] in failures and x not in selected]
        if not remaining:
            raise ValueError("no discriminating case")
        selected.append(remaining[0])
        return additions(text, selected)

    if not choices or not check(files[test]):
        return dict(
            status="no_gap_observed", checks=checks, approval=None, dispatch_authorized=False
        )
    report, candidate = propose(
        Path(member["root"]),
        test,
        base["inputs"][test],
        packet,
        check,
        [("derive integer boundary", refine)] * len(choices),
    )
    return dict(report, candidate=candidate, selected=selected, checks=checks[1:])


def verify(member, phase, git, packages, scratch, base, report):
    test, files = projection(member, phase, git)
    source = SOURCES[phase]
    candidate = report["candidate"].encode()
    selected = declaration_order(files[source], files[test], report["selected"])
    available = discover(files[source], files[test])
    if (
        report["base"] != sha256(files[test]).hexdigest()
        or report["revision"] != member["revision"]
        or report["file"] != test
        or report["dispatch_authorized"] is not False
        or report["status"] != "review_required"
        or not 0 < len(selected) <= len(report["attempts"]) <= 3
        or any(item not in available for item in selected)
        or candidate != additions(files[test].decode(), selected).encode()
        or sha256(candidate).hexdigest() != report["attempts"][-1]["sha256"]
        or report["approval"] is not None
    ):
        raise ValueError("unbound candidate")

    def measure(raw, suite=candidate):
        return run(member, phase, git, packages, scratch, overlay={test: suite, source: raw})[
            "result"
        ]

    clean = measure(files[source])
    expected = base["result"]["passed"] + [
        test + "::" + item["test_name"] for item in report["selected"]
    ]
    if clean["code"] or clean["failed"] or sorted(clean["passed"]) != sorted(expected):
        raise ValueError("failed positive cases")
    detected = []
    for item in report["selected"]:
        lines = files[source].decode().splitlines(keepends=True)
        line = item["probe"]["line"] - 1
        pattern = rf"self\.{re.escape(item['field'])}\s*<=?\s*\d+\b"
        for offset in (1, -1):
            modified = lines.copy()
            modified[line], count = re.subn(
                pattern, f"self.{item['field']} < {item['minimum'] + offset}", lines[line]
            )
            if count != 1:
                raise ValueError("control ambiguous")
            raw = "".join(modified).encode()
            prior = measure(raw, files[test])
            if prior["code"] not in (0, 1) or sorted(prior["passed"] + prior["failed"]) != sorted(
                base["result"]["passed"]
            ):
                raise ValueError("control baseline changed")
            result = measure(raw)
            if (
                result["code"] != 1
                or sorted(result["failed"])
                != sorted(prior["failed"] + [test + "::" + item["test_name"]])
                or sorted(result["passed"] + result["failed"]) != sorted(expected)
            ):
                raise ValueError("control not isolated")
            detected.append(
                dict(test=item["test_name"], offset=offset, baseline_failures=prior["failed"])
            )
    return dict(
        verified=bool(detected),
        tests=len(expected),
        detected=detected,
        qualification="unassessed",
        approval=None,
        dispatch_authorized=False,
    )


def register(work, member, git, packages, task, row, record, check, phase):
    packet = dict(task=dict(id=task), revision=member["revision"], snapshot=work.snapshot)
    base = work.results[record]

    def plan():
        test, files = projection(member, phase, git)
        return dict(choices=discover(files[SOURCES[phase]], files[test]))

    key = work.add(member["id"], "discover-guards-v1", packet, plan, parents=[check])
    row["discovery"] = key
    if key not in work.results or not work.results[key]["choices"]:
        return
    choices = work.results[key]["choices"]
    proposal = work.add(
        member["id"],
        "numeric-repair-v1",
        dict(packet, constructor_order='source-v1'),
        lambda: repair(member, phase, git, packages, work.state, base, packet, choices),
        parents=[key, record],
        heavy=True,
    )
    row["repair"] = proposal
    if proposal not in work.results:
        row["stage"] = "repair_" + work.records[proposal]["status"]
        return
    report = work.results[proposal]
    if report["status"] == "no_gap_observed":
        return
    if report["status"] != "review_required":
        row["stage"] = "repair_exhausted"
        return
    verifier = work.add(
        member["id"],
        "numeric-verifier-v1",
        packet,
        lambda: verify(member, phase, git, packages, work.state, base, report),
        parents=[record, proposal],
        heavy=True,
    )
    row.update(
        proposal=proposal,
        baseline_verification=check,
        verification=verifier,
        stage="verification_" + work.records[verifier]["status"],
    )
    if verifier in work.results:
        row["stage"] = (
            "review_required" if work.results[verifier]["verified"] else "verification_failed"
        )
