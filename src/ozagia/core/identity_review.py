"""Review producer failure predicates without evaluating target code."""

import ast
from hashlib import sha256
from ozagia.core.supervised import propose

FILE = "tests/test_split_project_runner.py"
OLD = "store.inspect(intent)['work'][0]['state'] == 'failed'"
NEW = "any(row['work_id'] == producer and row['state'] == 'failed' for row in store.inspect(intent)['work'])"


def predicates(text):
    for func in ast.parse(text).body:
        if not isinstance(func, ast.FunctionDef) or not func.name.startswith("test_native_"):
            continue
        if not any(
            isinstance(n, ast.Name) and n.id == "producer" and isinstance(n.ctx, ast.Store)
            for n in ast.walk(func)
        ):
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Lambda) and ast.unparse(node.body) in (
                OLD,
                ast.unparse(ast.parse(NEW)),
            ):
                yield func.name, node.body


def check(data):
    text = data.decode()
    failed = []
    for name, node in predicates(text):
        # Evaluate only the two recognized predicate shapes against independent orderings.
        shape = OLD if ast.unparse(node) == OLD else NEW
        for first, second in [("producer", "consumer"), ("consumer", "producer")]:
            for rejected in ("producer", "consumer"):
                work = [
                    dict(work_id=k, state="failed" if k == rejected else "queued")
                    for k in (first, second)
                ]
                observed = (
                    work[0]["state"] == "failed"
                    if shape == OLD
                    else any(r["work_id"] == "producer" and r["state"] == "failed" for r in work)
                )
                if observed != (rejected == "producer"):
                    failed.append(name + ":" + first + ":" + rejected)
    if not list(predicates(text)):
        raise ValueError("missing failure predicates")
    return failed


def repair(root, revision, snapshot):
    raw = (root / FILE).read_bytes()

    def replace(text, failures):
        lines = text.splitlines(keepends=True)
        for name, node in predicates(text):
            if any(f.startswith(name + ":") for f in failures):
                if lines[node.lineno - 1].count(OLD) != 1:
                    raise ValueError("ambiguous predicate")
                lines[node.lineno - 1] = lines[node.lineno - 1].replace(OLD, NEW)
        return "".join(lines)

    packet = dict(
        task=dict(id="ozagia:bootstrap:producer-identity"), revision=revision, snapshot=snapshot
    )
    report, text = propose(
        root, FILE, sha256(raw).hexdigest(), packet, check, [("producer identity", replace)]
    )
    if text is None or len(list(predicates(raw.decode()))) != len(list(predicates(text))):
        raise ValueError("missing candidate")
    return report, text
