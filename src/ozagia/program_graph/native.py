"""Lossless SDK graphs for indexed source and graph-authoritative documents."""

import json
from pathlib import Path

from ozagia.core.bounded_read import read_bytes
from . import model, syntax
from ._sdk import SCHEMA, current, project


def suffixes():
    return tuple(sorted(set(syntax.suffixes()) | {".ozgraph"}))


def document(root, rel, data):
    if rel.endswith(".ozgraph"):
        doc = json.loads(data)
        current(doc)
        return doc
    # A native graph may own a Rust or other language projection. Never
    # follow its embedded path for I/O or silently substitute drifted bytes.
    if (root / "program.json").is_file():
        try:
            doc = json.loads(read_bytes(root, root / "program.json", 64 * 1024 * 1024))
        except json.JSONDecodeError:
            doc = None
        if (
            isinstance(doc, dict)
            and doc.get("schema") == SCHEMA
            and doc.get("authority") == "graph"
            and current(doc)["path"] == rel
        ):
            return doc
    return model.ingest(rel, data)


def describe(root, rel, data):
    doc = document(root, rel, data)
    tree = current(doc)
    return {
        "schema": SCHEMA,
        "head": doc["head"],
        "language": tree["language"],
        "authority": doc["authority"],
        "parser_status": tree["parser_status"],
        "path": tree["path"],
        "drift": not rel.endswith(".ozgraph") and project(tree) != data,
    }


def load(root, rel, expected, limit):
    root = Path(root).resolve()
    data = read_bytes(root, root / rel, limit)
    doc = document(root, rel, data)
    current(doc, expected["head"])
    if doc["authority"] != expected["authority"]:
        raise ValueError("stale graph authority")
    return doc
