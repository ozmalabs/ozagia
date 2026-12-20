"""Lossless, ordered syntax forests for the program-graph pilot."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from ._sdk import project as project, validate as validate


def _parser(language: str) -> tuple[Any | None, str]:
    """Load an optional Tree-sitter parser without making it a core dependency."""
    try:
        from tree_sitter import Language, Parser

        if language == "python":
            import tree_sitter_python as grammar
        elif language == "rust":
            import tree_sitter_rust as grammar
        else:
            return None, "unsupported"
        parser = Parser(Language(grammar.language()))
        return parser, "available"
    except (ImportError, AttributeError, TypeError, ValueError):
        return None, "unavailable"


def _id(path: str, kind: str) -> str:
    return hashlib.sha256(f"{path}\0{kind}".encode("utf-8")).hexdigest()[:24]


def parse(path: str, data: bytes) -> dict:
    """Parse supported Python/Rust files, preserving all source bytes in gap leaves."""
    if not isinstance(path, str) or not isinstance(data, bytes):
        raise TypeError("path must be str and data must be bytes")
    suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    language = {"py": "python", "pyi": "python", "rs": "rust"}.get(suffix, "opaque")
    nodes: dict[str, dict] = {}
    if language == "opaque":
        root = _id(path, "opaque")
        nodes[root] = {
            "kind": "opaque",
            "children": [],
            "data": base64.b64encode(data).decode("ascii"),
        }
        status = "unsupported"
    else:
        parser, status = _parser(language)
        if parser is None:
            root = _id(path, "opaque")
            nodes[root] = {
                "kind": "opaque",
                "children": [],
                "data": base64.b64encode(data).decode("ascii"),
            }
        else:
            parsed = parser.parse(data)
            root = _id(path, "document")
            pending = [(root, None)]
            while pending:
                node_id, ts_node = pending.pop()
                if ts_node is None:
                    kind, start, end, parts = "document", 0, len(data), [parsed.root_node]
                else:
                    kind, start, end = ts_node.type, ts_node.start_byte, ts_node.end_byte
                    parts = ts_node.children
                if not parts:
                    nodes[node_id] = {
                        "kind": kind,
                        "children": [],
                        "data": base64.b64encode(data[start:end]).decode(),
                    }
                    continue
                children: list[str] = []
                nodes[node_id] = {"kind": kind, "children": children}
                cursor = start
                for index, child in enumerate([*parts, None]):
                    boundary = end if child is None else child.start_byte
                    if cursor < boundary:
                        gap = _id(node_id, f"gap:{index}")
                        nodes[gap] = {
                            "kind": "gap",
                            "children": [],
                            "data": base64.b64encode(data[cursor:boundary]).decode(),
                        }
                        children.append(gap)
                    if child is None:
                        break
                    child_id = _id(node_id, f"{index}:{child.type}")
                    children.append(child_id)
                    pending.append((child_id, child))
                    cursor = child.end_byte
    tree = {
        "path": path,
        "language": language,
        "root": root,
        "nodes": nodes,
        "parser_status": status,
    }
    validate(tree)
    return tree
