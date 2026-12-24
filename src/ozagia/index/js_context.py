"""Enclosing-scope shadowing checks for a standalone JavaScript IIFE.

``shadowed(source, start, end, dependencies)`` inspects a bounded JavaScript
bundle and reports which dependency names are shadowed at a standalone IIFE
expression statement.  Only bindings in enclosing lexical scopes count:
program/block lexical declarations, hoisted ``var`` and function declarations,
function/method/arrow parameters, catch parameters, loop bindings and imports.
Bindings inside sibling functions and inside the target IIFE itself are not
visible at the statement and are ignored.

The implementation is deliberately conservative.  It uses the optional TSX
grammar registered through ``tag_languages`` (the grammar also parses plain
JavaScript), and rejects syntax errors, exact-span mismatches, dynamic
``eval``/``with``, escaped identifiers and inputs over the fixed budgets with
``ValueError``.
"""
from __future__ import annotations

import importlib
from typing import Any

from ozagia.index import tag_languages

__all__ = [
    "shadowed",
    "MAX_BYTES",
    "MAX_NODES",
    "MAX_DEPTH",
    "MAX_SCOPES",
    "MAX_BINDINGS",
    "MAX_DEPENDENCIES",
]

MAX_BYTES = 256 * 1024
MAX_NODES = 12000
MAX_DEPTH = 96
MAX_SCOPES = 512
MAX_BINDINGS = 4096
MAX_DEPENDENCIES = 1024

_COMMENT_TYPES = frozenset({"comment", "html_comment", "hash_bang_line"})
_FUNCTION_TYPES = frozenset({"function_expression", "generator_function", "arrow_function"})
_UNARY_OPERATORS = frozenset({"!", "void", "+", "-", "~"})
_BINDING_PATTERNS = frozenset({
    "identifier",
    "shorthand_property_identifier_pattern",
    "object_pattern",
    "array_pattern",
    "assignment_pattern",
    "object_assignment_pattern",
    "rest_pattern",
    "parenthesized_pattern",
})


def _is_identifier(name: str) -> bool:
    """True for a non-empty JavaScript identifier without escape sequences."""
    if not name:
        return False
    first = name[0]
    if first not in "$_" and not first.isidentifier():
        return False
    for char in name[1:]:
        if char in "$_\u200c\u200d":
            continue
        if ("a" + char).isidentifier():
            continue
        return False
    return True


def _validated_dependencies(dependencies: Any) -> list[str]:
    if not isinstance(dependencies, (list, tuple)):
        raise ValueError("dependencies must be a list of identifier names")
    if len(dependencies) > MAX_DEPENDENCIES:
        raise ValueError("dependency budget exceeded")
    names: list[str] = []
    seen: set[str] = set()
    for name in dependencies:
        if type(name) is not str or not _is_identifier(name):
            raise ValueError(f"invalid dependency name: {name!r}")
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _parse(source: bytes) -> Any:
    entry = tag_languages.language_for("component.tsx")
    if entry is None or entry.get("backend") != "tree-sitter":
        raise ValueError("TSX grammar is not configured")
    try:
        from tree_sitter import Language, Parser

        grammar = importlib.import_module(entry["module"])
        parser = Parser(Language(getattr(grammar, entry["factory"])()))
    except (ImportError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("optional TSX parser unavailable") from exc
    return parser.parse(source).root_node


def _same(a: Any, b: Any) -> bool:
    return (
        a is not None
        and b is not None
        and a.type == b.type
        and a.start_byte == b.start_byte
        and a.end_byte == b.end_byte
    )


class _Scope:
    __slots__ = ("kind", "parent", "bindings")

    def __init__(self, kind: str, parent: "_Scope | None") -> None:
        self.kind = kind
        self.parent = parent
        self.bindings: set[str] = set()

    def function_scope(self) -> "_Scope":
        scope = self
        while scope.kind not in ("function", "program"):
            if scope.parent is None:
                break
            scope = scope.parent
        return scope


class _Analyzer:
    __slots__ = (
        "target_start",
        "target_end",
        "target_node",
        "target_scope",
        "nodes",
        "scopes",
        "bindings",
    )

    def __init__(self, target_start: int, target_end: int) -> None:
        self.target_start = target_start
        self.target_end = target_end
        self.target_node: Any = None
        self.target_scope: _Scope | None = None
        self.nodes = 0
        self.scopes = 0
        self.bindings = 0

    def _new_scope(self, kind: str, parent: _Scope | None) -> _Scope:
        self.scopes += 1
        if self.scopes > MAX_SCOPES:
            raise ValueError("scope budget exceeded")
        return _Scope(kind, parent)

    def _text(self, node: Any) -> str:
        raw = node.text
        if isinstance(raw, bytes):
            text = raw.decode("utf-8")
        elif raw is None:
            raise ValueError("tree node has no source text")
        else:
            text = str(raw)
        if "\\" in text:
            raise ValueError("escaped identifiers are unsupported")
        return text

    def _bind_name(self, name: str, scope: _Scope) -> None:
        if not _is_identifier(name):
            raise ValueError(f"unsupported binding name {name!r}")
        self.bindings += 1
        if self.bindings > MAX_BINDINGS:
            raise ValueError("binding budget exceeded")
        scope.bindings.add(name)

    def _bind_named_node(self, node: Any, scope: _Scope) -> None:
        if node.type not in ("identifier", "type_identifier"):
            raise ValueError(f"unsupported declaration name {node.type!r}")
        self._bind_name(self._text(node), scope)

    def _bind_pattern(self, node: Any, scope: _Scope) -> None:
        if node is None:
            raise ValueError("missing binding pattern")
        kind = node.type
        if kind in ("identifier", "shorthand_property_identifier_pattern"):
            self._bind_name(self._text(node), scope)
            return
        if kind in ("assignment_pattern", "object_assignment_pattern"):
            left = node.child_by_field_name("left")
            if left is None:
                named = [c for c in node.named_children if c.type not in _COMMENT_TYPES]
                if not named:
                    raise ValueError("destructuring default has no binding")
                left = named[0]
            self._bind_pattern(left, scope)
            return
        if kind == "object_pattern":
            for child in node.named_children:
                if child.type in _COMMENT_TYPES:
                    continue
                if child.type == "pair_pattern":
                    value = child.child_by_field_name("value")
                    if value is None:
                        raise ValueError("destructuring property has no pattern")
                    self._bind_pattern(value, scope)
                elif child.type in _BINDING_PATTERNS:
                    self._bind_pattern(child, scope)
                else:
                    raise ValueError(f"unsupported object pattern member {child.type!r}")
            return
        if kind == "array_pattern":
            for child in node.named_children:
                if child.type in _COMMENT_TYPES:
                    continue
                if child.type in _BINDING_PATTERNS:
                    self._bind_pattern(child, scope)
                else:
                    raise ValueError(f"unsupported array pattern member {child.type!r}")
            return
        if kind in ("rest_pattern", "parenthesized_pattern"):
            named = [c for c in node.named_children if c.type not in _COMMENT_TYPES]
            if len(named) != 1:
                raise ValueError(f"unsupported {kind!r}")
            self._bind_pattern(named[0], scope)
            return
        if kind in ("required_parameter", "optional_parameter"):
            pattern = node.child_by_field_name("pattern")
            if pattern is None:
                if any(c.type == "this" for c in node.named_children):
                    return
                named = [
                    c for c in node.named_children
                    if c.type not in _COMMENT_TYPES
                    and c.type != "type_annotation"
                    and not c.type.endswith("_type")
                ]
                if not named:
                    raise ValueError("parameter has no binding pattern")
                pattern = named[0]
            self._bind_pattern(pattern, scope)
            return
        if kind in ("this", "type_annotation"):
            return
        raise ValueError(f"unsupported binding pattern {kind!r}")

    def _bind_parameters(self, params: Any, scope: _Scope) -> None:
        if params is None:
            return
        if params.type == "formal_parameters":
            for child in params.named_children:
                if child.type in _COMMENT_TYPES or child.type == "type_annotation":
                    continue
                self._bind_pattern(child, scope)
            return
        self._bind_pattern(params, scope)

    def _parameters(self, node: Any) -> Any:
        params = node.child_by_field_name("parameters")
        if params is None:
            params = node.child_by_field_name("parameter")
        if params is None:
            for child in node.named_children:
                if child.type == "formal_parameters":
                    return child
        return params

    def _collect_import(self, node: Any, scope: _Scope) -> None:
        for child in node.children:
            if child.type == "type":
                return
        for child in node.named_children:
            if child.type == "import_require_clause":
                for item in child.named_children:
                    if item.type == "identifier":
                        self._bind_name(self._text(item), scope)
                        break
                return
            if child.type != "import_clause":
                continue
            for item in child.named_children:
                if item.type == "identifier":
                    self._bind_name(self._text(item), scope)
                elif item.type == "namespace_import":
                    names = [c for c in item.named_children if c.type == "identifier"]
                    if len(names) != 1:
                        raise ValueError("unsupported namespace import")
                    self._bind_name(self._text(names[0]), scope)
                elif item.type == "named_imports":
                    for spec in item.named_children:
                        if spec.type != "import_specifier":
                            if spec.type in _COMMENT_TYPES:
                                continue
                            raise ValueError(f"unsupported import member {spec.type!r}")
                        if any(c.type == "type" for c in spec.children if not c.is_named):
                            continue
                        names = [c for c in spec.named_children if c.type == "identifier"]
                        if not names:
                            raise ValueError("import specifier has no local name")
                        self._bind_name(self._text(names[-1]), scope)
                elif item.type not in _COMMENT_TYPES:
                    raise ValueError(f"unsupported import clause member {item.type!r}")
            return

    def _check_direct_eval(self, node: Any) -> None:
        callee = node.child_by_field_name("function")
        pending = [callee]
        while pending:
            current = pending.pop()
            if current is None or current.type in _COMMENT_TYPES:
                continue
            if current.type == "identifier":
                if self._text(current) == "eval":
                    raise ValueError("direct eval is unsupported for scope analysis")
                continue
            if current.type == "property_identifier":
                continue
            if current.type in (
                "parenthesized_expression",
                "non_null_expression",
                "as_expression",
                "satisfies_expression",
                "sequence_expression",
            ):
                pending.extend(current.named_children)

    def run(self, root: Any) -> None:
        program = self._new_scope("program", None)
        self._visit(root, program, 0)

    def _visit(self, node: Any, scope: _Scope, depth: int) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError("scope analysis node budget exceeded")
        if depth > MAX_DEPTH:
            raise ValueError("scope nesting budget exceeded")
        kind = node.type
        if kind in _COMMENT_TYPES:
            return
        if kind == "with_statement":
            raise ValueError("with statements are unsupported for scope analysis")
        if kind == "expression_statement":
            if (
                int(node.start_byte) == self.target_start
                and int(node.end_byte) == self.target_end
            ):
                if self.target_node is not None:
                    raise ValueError("ambiguous expression statement span")
                self.target_node = node
                self.target_scope = scope
        if kind == "call_expression":
            self._check_direct_eval(node)

        # A sibling function cannot contribute local declarations to the
        # target's scope. Keep scanning its syntax for dynamic scope hazards
        # under the same node/depth budgets, without allocating local scopes.
        if (kind in {"function_expression", "generator_function", "arrow_function"}
                and (node.end_byte <= self.target_start or node.start_byte >= self.target_end)):
            pending = [(child, depth + 1) for child in node.named_children]
            while pending:
                child, level = pending.pop()
                self.nodes += 1
                if self.nodes > MAX_NODES or level > MAX_DEPTH:
                    raise ValueError("scope analysis budget exceeded")
                if child.type == "with_statement":
                    raise ValueError("with statements are unsupported for scope analysis")
                if child.type == "call_expression":
                    self._check_direct_eval(child)
                pending.extend((item, level + 1) for item in child.named_children)
            return

        if kind == "program":
            for child in node.named_children:
                self._visit(child, scope, depth + 1)
            return

        if kind == "statement_block":
            block = self._new_scope("block", scope)
            for child in node.named_children:
                self._visit(child, block, depth + 1)
            return

        if kind in ("function_declaration", "generator_function_declaration"):
            name = node.child_by_field_name("name")
            if name is not None:
                self._bind_named_node(name, scope)
            func = self._new_scope("function", scope)
            params = self._parameters(node)
            if params is not None:
                self._bind_parameters(params, func)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, func, depth + 1)
            return

        if kind in ("function_expression", "generator_function"):
            func = self._new_scope("function", scope)
            name = node.child_by_field_name("name")
            if name is not None:
                self._bind_named_node(name, func)
            params = self._parameters(node)
            if params is not None:
                self._bind_parameters(params, func)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, func, depth + 1)
            return

        if kind == "arrow_function":
            func = self._new_scope("function", scope)
            params = self._parameters(node)
            if params is not None:
                self._bind_parameters(params, func)
            for child in node.named_children:
                self._visit(child, func, depth + 1)
            return

        if kind == "method_definition":
            func = self._new_scope("function", scope)
            name = node.child_by_field_name("name")
            params = self._parameters(node)
            body = node.child_by_field_name("body")
            if params is not None:
                self._bind_parameters(params, func)
                self._visit(params, func, depth + 1)
            if body is not None:
                self._visit(body, func, depth + 1)
            for child in node.named_children:
                if _same(child, params) or _same(child, body) or _same(child, name):
                    continue
                self._visit(child, scope, depth + 1)
            if name is not None and name.type == "computed_property_name":
                self._visit(name, scope, depth + 1)
            return

        if kind == "class_declaration":
            name = node.child_by_field_name("name")
            if name is not None:
                self._bind_named_node(name, scope)
            class_scope = self._new_scope("class", scope)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, class_scope, depth + 1)
            return

        if kind in ("class", "class_expression"):
            class_scope = self._new_scope("class", scope)
            name = node.child_by_field_name("name")
            if name is not None:
                self._bind_named_node(name, class_scope)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, class_scope, depth + 1)
            return

        if kind == "class_static_block":
            func = self._new_scope("function", scope)
            for child in node.named_children:
                self._visit(child, func, depth + 1)
            return

        if kind == "catch_clause":
            catch = self._new_scope("catch", scope)
            param = node.child_by_field_name("parameter")
            if param is not None:
                self._bind_pattern(param, catch)
            for child in node.named_children:
                self._visit(child, catch, depth + 1)
            return

        if kind == "for_statement":
            loop = self._new_scope("for", scope)
            for child in node.named_children:
                self._visit(child, loop, depth + 1)
            return

        if kind == "for_in_statement":
            loop = self._new_scope("for", scope)
            decl_kind = None
            for child in node.children:
                if not child.is_named and child.type in ("var", "let", "const"):
                    decl_kind = child.type
                    break
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            body = node.child_by_field_name("body")
            if left is not None:
                if decl_kind in ("let", "const"):
                    self._bind_pattern(left, loop)
                elif decl_kind == "var":
                    self._bind_pattern(left, scope.function_scope())
                self._visit(left, loop, depth + 1)
            if right is not None:
                self._visit(right, scope, depth + 1)
            if body is not None:
                self._visit(body, loop, depth + 1)
            for child in node.named_children:
                if _same(child, left) or _same(child, right) or _same(child, body):
                    continue
                self._visit(child, loop, depth + 1)
            return

        if kind == "switch_statement":
            value = node.child_by_field_name("value")
            if value is not None:
                self._visit(value, scope, depth + 1)
            switch = self._new_scope("switch", scope)
            for child in node.named_children:
                if _same(child, value):
                    continue
                self._visit(child, switch, depth + 1)
            return

        if kind == "import_statement":
            self._collect_import(node, scope)
            return

        if kind == "ambient_declaration":
            return

        if kind in ("lexical_declaration", "variable_declaration"):
            target = scope.function_scope() if kind == "variable_declaration" else scope
            for child in node.named_children:
                if child.type != "variable_declarator":
                    continue
                name = child.child_by_field_name("name")
                if name is None:
                    raise ValueError("variable declarator has no binding name")
                self._bind_pattern(name, target)
            for child in node.named_children:
                self._visit(child, scope, depth + 1)
            return

        if kind == "enum_declaration":
            name = node.child_by_field_name("name")
            if name is None:
                for child in node.named_children:
                    if child.type in ("identifier", "type_identifier"):
                        name = child
                        break
            if name is None:
                raise ValueError("enum declaration has no name")
            self._bind_named_node(name, scope)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, scope, depth + 1)
            return

        if kind == "internal_module":
            name = node.child_by_field_name("name")
            if name is None:
                for child in node.named_children:
                    if child.type in ("identifier", "type_identifier"):
                        name = child
                        break
            if name is not None:
                self._bind_named_node(name, scope)
            module = self._new_scope("block", scope)
            for child in node.named_children:
                if _same(child, name):
                    continue
                self._visit(child, module, depth + 1)
            return

        for child in node.named_children:
            self._visit(child, scope, depth + 1)


def _unwrap_parenthesized(node: Any) -> Any:
    while node.type == "parenthesized_expression":
        named = [c for c in node.named_children if c.type not in _COMMENT_TYPES]
        if len(named) != 1:
            raise ValueError("ambiguous parenthesized expression")
        node = named[0]
    return node


def _is_iife(node: Any) -> bool:
    node = _unwrap_parenthesized(node)
    if node.type == "unary_expression":
        operator = node.child_by_field_name("operator")
        if operator is None:
            tokens = [c for c in node.children if not c.is_named]
            operator = tokens[0] if tokens else None
        if operator is None:
            return False
        if operator.text != b"!" and (
            operator.text.decode("utf-8") not in _UNARY_OPERATORS
            and operator.type not in _UNARY_OPERATORS
        ):
            return False
        argument = node.child_by_field_name("argument")
        if argument is None:
            named = [c for c in node.named_children if c.type not in _COMMENT_TYPES]
            if len(named) != 1:
                return False
            argument = named[0]
        return _is_iife(argument)
    if node.type != "call_expression":
        return False
    callee = node.child_by_field_name("function")
    if callee is None:
        named = [c for c in node.named_children if c.type not in _COMMENT_TYPES]
        callee = named[0] if named else None
    if callee is None:
        return False
    callee = _unwrap_parenthesized(callee)
    if callee.type in _FUNCTION_TYPES:
        return True
    if callee.type == "member_expression":
        obj = callee.child_by_field_name("object")
        prop = callee.child_by_field_name("property")
        if obj is not None and prop is not None and prop.type == "property_identifier":
            if prop.text in (b"call", b"apply"):
                return _unwrap_parenthesized(obj).type in _FUNCTION_TYPES
    return False


def _validate_iife(statement: Any) -> None:
    named = [c for c in statement.named_children if c.type not in _COMMENT_TYPES]
    if len(named) != 1:
        raise ValueError("span is not a standalone expression statement")
    if not _is_iife(named[0]):
        raise ValueError("span is not a standalone IIFE expression statement")


def shadowed(source: bytes, start: int, end: int, dependencies: list[str]) -> list[str]:
    """Return the dependency names shadowed at the given IIFE statement span.

    ``source`` is a bounded UTF-8 JavaScript/TypeScript bundle.  ``start`` and
    ``end`` must exactly match a standalone IIFE ``expression_statement`` node.
    The result preserves the order of ``dependencies`` (duplicates removed).
    """
    if not isinstance(source, (bytes, bytearray)):
        raise ValueError("source must be bytes")
    data = bytes(source)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("missing or oversized source")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("source is not valid UTF-8") from exc
    if type(start) is not int or type(end) is not int:
        raise ValueError("span bounds must be integers")
    if not 0 <= start < end <= len(data):
        raise ValueError("span is out of bounds")
    names = _validated_dependencies(dependencies)

    root = _parse(data)
    if getattr(root, "type", None) != "program" or getattr(root, "has_error", False):
        raise ValueError("source has syntax errors; span is ambiguous")

    analyzer = _Analyzer(start, end)
    analyzer.run(root)
    if analyzer.target_node is None or analyzer.target_scope is None:
        raise ValueError("span does not match a standalone expression statement")
    _validate_iife(analyzer.target_node)

    visible: set[str] = set()
    scope: _Scope | None = analyzer.target_scope
    while scope is not None:
        visible.update(scope.bindings)
        scope = scope.parent
    return [name for name in names if name in visible]
