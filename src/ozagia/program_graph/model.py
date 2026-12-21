"""Immutable-by-convention program revisions. No file access or implicit writes."""

import base64
import copy
import keyword
import re

from . import syntax
from ._sdk import append as _append, create, current as current


def ingest(path: str, data: bytes, *, authority: str = "source") -> dict:
    supplied = syntax.code_languages.ingest(path,data)
    if supplied is not None:
        if authority=='source':
            return supplied
        return create(current(supplied),authority=authority)
    return create(syntax.parse(path, data), authority=authority)


def _shape(tree: dict):
    stack = [tree["root"]]
    while stack:
        node = tree["nodes"][stack.pop()]
        yield node["kind"], len(node["children"]), node.get("data")
        stack.extend(reversed(node["children"]))


def edit(doc: dict, expected: str, operations: list[dict]) -> dict:
    """Replace selected tokens atomically. A rename never guesses other references."""
    if not expected or not operations:
        raise ValueError("expected revision and edits required")
    tree = copy.deepcopy(current(doc, expected))
    touched = set()
    for op in operations:
        if type(op) is not dict or set(op)!={'id','op','before','after'} or not all(isinstance(v,str) for v in op.values()):
            raise ValueError('expected exact string token operation fields')
        key = op["id"]
        node = tree["nodes"].get(key)
        if not node or "data" not in node or key in touched:
            raise ValueError("missing, duplicate or non-leaf entity")
        touched.add(key)
        before, after = op["before"], op["after"]
        if base64.b64decode(node["data"]) != before.encode() or before == after:
            raise ValueError("stale or unchanged token")
        if op["op"] == "rename" and node["kind"] == "identifier":
            if not after.isidentifier() or (
                tree["language"] == "python" and keyword.iskeyword(after)
            ):
                raise ValueError("invalid identifier")
        elif op["op"] == "integer" and node["kind"] in ("integer", "integer_literal"):
            if not all(re.fullmatch(r"0|[1-9][0-9]*", s) for s in (before, after)):
                raise ValueError("expected unsigned decimal tokens")
        else:
            raise ValueError("unsupported operation or token kind")
        node["data"] = base64.b64encode(after.encode()).decode()
    reparsed = current(ingest(tree["path"], syntax.project(tree)))
    if list(_shape(tree)) != list(_shape(reparsed)):
        raise ValueError("edit changed syntax structure or parser unavailable")
    return _append(doc, tree, "edit")


def restore(doc: dict, expected: str, revision: str) -> dict:
    if not expected:
        raise ValueError("expected revision required")
    current(doc, expected)
    if revision not in doc["history"] or expected == revision:
        raise ValueError("unknown or current rollback target")
    return _append(doc, copy.deepcopy(doc["history"][revision]["tree"]), f"restore:{revision}")
