"""Find standalone function-expression IIFE statements in JavaScript bundles.

``discover(source)`` parses a bounded UTF-8 JavaScript/TSX bundle with the
optional TSX grammar registered in ``tag_languages`` and returns every
standalone expression statement whose expression is a function-expression
IIFE.  Each result records the exact byte span (including an explicit
semicolon), the statement bytes (normalised with a trailing semicolon only
when the original statement lacked one), and the lexical free identifiers of
that statement, sorted.  The module never executes JavaScript.
"""
from __future__ import annotations

from typing import Any

from ozagia.index.js_bindings import free_names, parse

__all__ = ["discover", "MAX_BYTES", "MAX_DEPTH", "MAX_NODES", "MAX_WORK"]

MAX_BYTES = 256 * 1024
MAX_DEPTH = 128
MAX_NODES = 50_000
MAX_WORK = 250_000
MAX_CANDIDATES = 1_000

_COMMENT_TYPES = frozenset({"comment", "html_comment", "hash_bang_line"})
_FUNCTION_EXPRESSION_TYPES = frozenset({"function_expression", "generator_function"})
_UNARY_PREFIXES = frozenset({"!", "+", "-", "~", "void", "typeof"})


def _named(node: Any) -> list[Any]:
    return [c for c in node.named_children if c.type not in _COMMENT_TYPES]


def _text(node: Any) -> str:
    raw = node.text
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    if raw is None:
        return ""
    return str(raw)


def _unwrap_parens(node: Any) -> Any:
    while node is not None and node.type == "parenthesized_expression":
        inner = _named(node)
        if len(inner) != 1:
            return node
        node = inner[0]
    return node


def _is_function_callee(node: Any) -> bool:
    node = _unwrap_parens(node)
    if node is None:
        return False
    if node.type in _FUNCTION_EXPRESSION_TYPES:
        return True
    if node.type == "member_expression":
        obj = _unwrap_parens(node.child_by_field_name("object"))
        prop = node.child_by_field_name("property")
        if (
            obj is not None
            and obj.type in _FUNCTION_EXPRESSION_TYPES
            and prop is not None
            and _text(prop) in ("call", "apply")
        ):
            return True
    return False


def _is_iife_expression(expression: Any) -> bool:
    expr = _unwrap_parens(expression)
    if expr is None:
        return False
    while expr.type == "unary_expression":
        operator = ""
        children = expr.children
        if children:
            operator = _text(children[0])
        if operator not in _UNARY_PREFIXES:
            return False
        argument = expr.child_by_field_name("argument")
        if argument is None:
            return False
        expr = _unwrap_parens(argument)
    if expr.type != "call_expression":
        return False
    callee = expr.child_by_field_name("function")
    return _is_function_callee(callee)


def _is_iife_statement(statement: Any) -> bool:
    named = _named(statement)
    if len(named) != 1:
        return False
    return _is_iife_expression(named[0])


def discover(source: bytes) -> list[dict[str, Any]]:
    """Return standalone function-expression IIFE statements in ``source``."""
    if not isinstance(source, (bytes, bytearray, memoryview)):
        raise ValueError("source must be bytes")
    raw = bytes(source)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("missing or oversized JavaScript bundle")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("source is not valid UTF-8") from exc
    root = parse(raw).root_node
    if root.has_error:
        raise ValueError("malformed JavaScript bundle")
    statements: list[Any] = []
    visited = 0
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        visited += 1
        if visited > MAX_NODES:
            raise ValueError("JavaScript bundle node budget exceeded")
        if depth > MAX_DEPTH:
            raise ValueError("JavaScript bundle depth budget exceeded")
        kind = node.type
        if kind in _COMMENT_TYPES:
            continue
        if kind == "expression_statement" and _is_iife_statement(node):
            statements.append(node)
            if len(statements) > MAX_CANDIDATES:
                raise ValueError("JavaScript bundle candidate budget exceeded")
        for child in reversed(_named(node)):
            stack.append((child, depth + 1))
    statements.sort(key=lambda node: (int(node.start_byte), int(node.end_byte)))
    work = visited
    results: list[dict[str, Any]] = []
    for statement in statements:
        start = int(statement.start_byte)
        end = int(statement.end_byte)
        chunk = raw[start:end]
        source_bytes = chunk if chunk.endswith(b";") else chunk + b";"
        work += statement.descendant_count
        if work > MAX_WORK:
            raise ValueError("JavaScript bundle work budget exceeded")
        dependencies = free_names(parse(source_bytes).root_node)
        results.append({
            "start": start,
            "end": end,
            "source": source_bytes,
            "dependencies": dependencies,
        })
    return results
