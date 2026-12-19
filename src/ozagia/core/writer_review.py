"""Identify concrete transaction boundaries without executing inspected project sources."""

import ast
from hashlib import sha256
from pathlib import Path


WRITERS = {
    "outcome journal": (
        "src/ozagia/core/outcomes/store.py",
        {
            "OutcomeStore._execute": ("_locked", "S.replay_records", "_append_locked"),
            "_locked": ("fcntl.flock",),
            "_append_locked": ("os.open", "os.write", "os.fsync"),
        },
    ),
    "task run events": ("src/ozagia/core/tasks.py", {"_EventLog.write": ("handle.write",)}),
    "evidence records": (
        "src/ozagia/core/evidence_store.py",
        {"_atomic_write": ("os.fsync", "os.replace")},
    ),
    "source edits": ("src/ozagia/edit/txn.py", {"write_source": ("os.fsync", "os.replace")}),
}


def inspect_boundary(raw, expected):
    tree = ast.parse(raw)
    functions = {}
    for item in tree.body:
        if isinstance(item, ast.ClassDef):
            for method in item.body:
                if isinstance(method, ast.FunctionDef):
                    functions[item.name + "." + method.name] = method
        elif isinstance(item, ast.FunctionDef):
            functions[item.name] = item
    lines = {}
    for name, required in expected.items():
        node = functions.get(name)
        if node is None:
            raise ValueError("missing transaction function")
        calls = sorted(
            (n.lineno, ast.unparse(n.func)) for n in ast.walk(node) if isinstance(n, ast.Call)
        )
        anchors = []
        for target in required:
            match = next(
                (
                    line
                    for line, call in calls
                    if call == target and (not anchors or line > anchors[-1]["line"])
                ),
                None,
            )
            if match is None:
                raise ValueError("changed transaction boundary")
            anchors.append(dict(call=target, line=match))
        if name == "OutcomeStore._execute":
            locks = [
                n
                for n in ast.walk(node)
                if isinstance(n, ast.With) and n.lineno == anchors[0]["line"]
            ]
            if len(locks) != 1 or anchors[-1]["line"] > locks[0].end_lineno:
                raise ValueError("append outside lock")
        lines[name] = anchors
    return dict(sha256=sha256(raw).hexdigest(), anchors=lines)


def inspect_writers(member, git, runtime):
    root = Path(member["root"])
    rev = member["revision"]
    result = {}
    for label, (path, spec) in WRITERS.items():
        raw = git(root, "show", rev + ":" + path)
        if raw != git(runtime, "show", "HEAD:" + path):
            raise ValueError("runtime writer differs from pinned source")
        result[label] = dict(path=path, **inspect_boundary(raw, spec))
    readme = "rust/noncore/project-task-journal/README.md"
    text = git(root, "show", rev + ":" + readme)
    if b"not a production writer" not in text:
        raise ValueError("changed journal authority documentation")
    return dict(
        boundaries=result,
        project_journal=dict(
            path=readme,
            sha256=sha256(text).hexdigest(),
            production_writer="unverified",
            authority=None,
        ),
        scope="static call sites; no ownership transfer",
    )
