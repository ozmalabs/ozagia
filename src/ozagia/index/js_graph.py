"""Ordered JavaScript component graph for offline candidate retrieval.

Preserve tokens except comments and private names resolved by js_bindings.
A reference points to its declaration, never to a guessed runtime callee.
"""
from __future__ import annotations

import importlib
from typing import Any

from ozagia.index.tag_languages import extractor_fingerprint, language_for

GRAPH_VERSION = "ozagia.js-component/2"
MAX_BYTES = 256 * 1024
MAX_NODES = 12000
MAX_DEPTH = 96


def project(source: bytes) -> dict[str, Any]:
    """Project a bounded script, raising ValueError on incomplete evidence."""
    return _build(source, aperture=False)


def aperture_input(source: bytes) -> dict[str, Any]:
    """Project a bounded script with syntax spans and symbol node ids.

    The graph is the same as ``project`` with additive per-node attributes:
    ``field``, ``ordered``, ``named``, ``start``, ``end`` and ``symbol``.
    Offsets refer to the shorthand-expanded source that ``project`` parses.
    """
    return _build(source, aperture=True)


def _build(source: bytes, *, aperture: bool) -> dict[str, Any]:
    if not source or len(source) > MAX_BYTES:
        raise ValueError("missing or oversized component")
    source.decode("utf-8")
    entry = language_for("component.js")
    if entry is None:
        raise ValueError("JavaScript grammar not configured")
    try:
        from tree_sitter import Language, Parser
        from ozagia.index.js_bindings import resolve

        grammar = getattr(importlib.import_module(entry["module"]), entry["factory"])()
        parser = Parser(Language(grammar))
        root = parser.parse(source).root_node
    except ImportError as error:
        raise ValueError("optional JavaScript parser unavailable") from error
    if root.has_error:
        raise ValueError("invalid JavaScript component")
    # Expand object literals only. Keep the observable property key while
    # allowing the value identifier to resolve to a private declaration.
    pending = [root]
    pieces = []
    cursor = 0
    visited = 0
    while pending:
        node = pending.pop()
        visited += 1
        if visited > MAX_NODES:
            raise ValueError("component graph budget exceeded")
        if node.type == "shorthand_property_identifier":
            if node.text == b"__proto__" or b"\\" in node.text:
                raise ValueError("unsafe shorthand expansion")
            pieces.extend([source[cursor:node.end_byte], b":", node.text])
            cursor = node.end_byte
        pending.extend(reversed(node.children))
    if pieces:
        pieces.append(source[cursor:])
        root = parser.parse(b"".join(pieces)).root_node
        if root.has_error:
            raise ValueError("invalid shorthand expansion")
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    identifiers: dict[int, int] = {}

    def walk(node: Any, position: str, depth: int,
             field: str = "", ordered: int = 0) -> int:
        index = len(nodes)
        if index >= MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("component graph budget exceeded")
        attrs: dict[str, Any] = {"position": position}
        if aperture:
            attrs.update(
                field=field,
                ordered=ordered,
                named=bool(node.is_named),
                start=int(node.start_byte),
                end=int(node.end_byte),
                symbol=None,
            )
        if not node.child_count:
            attrs["token"] = node.text.decode("utf-8")
        if node.type == "identifier":
            identifiers[node.start_byte] = index
        if node.type == "program":
            attrs.update(schema=GRAPH_VERSION, extractor=extractor_fingerprint(".js"))
        nodes.append(dict(id=index, type=node.type, attrs=attrs))
        ordinal = 0
        for i, child in enumerate(node.children):
            if child.type == "comment":
                continue
            # Only elide an explicit terminator immediately before the
            # block closes. Preserve empty statements and loop separators.
            if (child.type == ";" and node.type in {
                    "expression_statement", "return_statement", "lexical_declaration"}
                    and node.parent.type == "statement_block"
                    and node.next_named_sibling is None):
                continue
            field_name = node.field_name_for_child(i) or ""
            target = walk(child, f"{position}/{ordinal}", depth + 1,
                          field_name, ordinal)
            edges.append(dict(src=index, type=field_name or "child",
                              tgt=target, attrs={"ordinal": ordinal}))
            ordinal += 1
        return index

    walk(root, "root", 0)
    if not edges or not identifiers:
        raise ValueError("no component evidence")
    bindings = resolve(root)
    for offset, declaration in bindings.items():
        if (offset not in identifiers or declaration not in identifiers
                or bindings.get(declaration) != declaration):
            raise ValueError("incomplete binding graph")
        index = identifiers[offset]
        target = identifiers[declaration]
        attrs = nodes[index]["attrs"]
        if aperture:
            attrs["symbol"] = target
        del attrs["token"]
        if index == target:
            attrs["private"] = True
        else:
            edges.append(dict(src=index, type="binds_to", tgt=target, attrs={}))
    return {"nodes": nodes, "edges": edges}
