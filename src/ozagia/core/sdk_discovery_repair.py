"""Preview only: move an optional Qt skip into the tests which need Qt."""

import ast
from hashlib import sha256

from ozagia.core import supervised
from ozagia.core.work_generation import digest

PATH = "conformance/suites/python/test_program_table.py"
FAILURE = "unittest discovery: module-level PyQt5.QtWidgets skip"
JOBS = {
    "semantic-vectors": "Run python3 -m unittest discover -s conformance/suites/python -v",
    "python-minimum": "Run python -m unittest discover -s conformance/suites/python -v",
}


def require(ok):
    if not ok:
        raise ValueError("unsupported SDK discovery repair")


def skip(node):
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) == "pytest.importorskip"
    )


def strategy(text, failures):
    require(failures == (FAILURE,))
    tree = ast.parse(text)
    guards = [node for node in tree.body if skip(node)]
    require(len(guards) == 1)
    guard = guards[0]
    lines = text.splitlines(keepends=True)
    source = lines[guard.lineno - 1]
    require(
        source.strip() == "pytest.importorskip('PyQt5.QtWidgets')"
        and guard.end_lineno == guard.lineno
    )
    lines[guard.lineno - 1] = ""
    qt = mixed = 0
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("test_"):
            continue
        tables = [
            n
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and ast.unparse(n.func) == "NativeTable"
        ]
        require(tables and all(t.args for t in tables))
        modes = {ast.unparse(t.args[0]) for t in tables}
        first = fn.body[0]
        pos = first.lineno - 1
        require(first.col_offset == 4 and first.lineno > fn.lineno)
        if modes == {"'qt5'"}:
            require(not any(skip(n) for n in ast.walk(fn)))
            lines[pos] = "    " + source + lines[pos]
            qt += 1
        elif modes == {"toolkit"}:
            require(
                skip(first)
                and lines[pos].strip()
                == 'pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5")'
            )
            lines[pos] = lines[pos].replace('"PyQt5"', '"PyQt5.QtWidgets"')
            mixed += 1
        else:
            raise ValueError("unsupported toolkit")
    require(qt > 0 and mixed == 1)
    result = "".join(lines)
    ast.parse(result)
    return result


def preview(root, packet, diagnostic, *, base, diagnostic_pin, reproduce):
    """The host selects the source, pins the diagnostic and supplies isolated checks."""
    require(
        digest(diagnostic) == diagnostic_pin
        and packet["task"]["id"] == "ozma-sdk:ci:test_program_table"
        and diagnostic["verified"] is False
        and diagnostic["repair_authorized"] is False
        and diagnostic["dispatch_authorized"] is False
        and packet["dispatch_authorized"] is False
        and diagnostic["revision"] == packet["revision"]
        and diagnostic["snapshot"] == packet["snapshot"]
    )
    failures = [s for s in diagnostic["failed_steps"] if s["workflow"] == "Core draft conformance"]
    require(
        len(failures) == 2
        and {s["job"]: s["name"] for s in failures} == JOBS
        and len({s["run"] for s in failures}) == 1
    )

    def check(data):
        result = reproduce(data)
        require(type(result) is list and result in ([FAILURE], []))
        return result

    report, candidate = supervised.propose(
        root, PATH, base, packet, check, [("scope-qt-skip", strategy)]
    )
    report.update(
        capture=diagnostic["capture"],
        diagnostic=diagnostic_pin,
        repair_authorized=False,
        acceptance=None,
        live_handover=False,
    )
    if candidate is not None:
        require(sha256(candidate.encode()).hexdigest() == report["attempts"][0]["sha256"])
    return report, candidate
