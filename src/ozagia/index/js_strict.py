"""Recover inherited strict mode for a detached, simple JavaScript IIFE."""
from __future__ import annotations

from typing import Any


def _strict(body: Any) -> bool:
    for statement in body.named_children:
        if statement.type == "comment":
            continue
        if statement.type != "expression_statement" or not statement.named_child_count:
            break
        literal = statement.named_children[0]
        if literal.type != "string":
            break
        if literal.text in (b'"use strict"', b"'use strict'"):
            return True
    return False


def _function(statement: Any) -> Any:
    if statement.type != "expression_statement" or not statement.named_child_count:
        return None
    call = statement.named_children[0]
    if call.type != "call_expression":
        return None
    callee = call.child_by_field_name("function")
    while callee is not None and callee.type == "parenthesized_expression":
        callee = callee.named_children[0]
    if callee is None or callee.type not in ("function_expression", "arrow_function"):
        return None
    return callee


def strict_projection(root: Any, start: int, end: int) -> bytes | None:
    """Preserve a strict lexical context lost by cutting a span from its host.

    Return a comparison-only alternative. Never execute or write these bytes.
    Require an enclosing directive; never infer strictness from a filename.
    """
    if root.has_error or not root.start_byte <= start < end <= root.end_byte:
        raise ValueError("invalid syntax or span")
    node = root.descendant_for_byte_range(start, end)
    if node.start_byte != start or node.end_byte != end:
        return None
    fn = _function(node)
    if fn is None:
        return None
    body = fn.child_by_field_name("body")
    params = fn.child_by_field_name("parameters")
    if body is None or body.type != "statement_block" or params is None or _strict(body):
        return None
    for param in params.named_children:
        if (param.type != "required_parameter" or param.named_child_count != 1
                or param.named_children[0].type != "identifier"):
            return None
    parent = node.parent
    while parent is not None:
        if (parent.type == "program" or (parent.type == "statement_block"
                and parent.parent.type in {"function_expression", "function_declaration",
                                           "arrow_function", "method_definition"}
                and parent.parent.child_by_field_name("body") == parent)) and _strict(parent):
            offset = body.start_byte - start + 1
            fragment = node.text
            return fragment[:offset] + b'"use strict";' + fragment[offset:]
        parent = parent.parent
    return None
