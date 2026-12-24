"""Scope-resolved local identifier bindings for JavaScript/TypeScript files.

``resolve(root)`` maps the start byte of every occurrence of a private
(renamable) identifier to the start byte of the identifier that declares it.
Declaration occurrences map to themselves.  Globals, member properties,
shorthand property keys, imported names, exported names and declarations that
are otherwise externally visible are omitted, so a rename driven by this map
leaves public names and object keys literal.

The module is pure Python and does not import a tree-sitter grammar at import
time.  Callers pass the root node of a tree parsed by the TSX grammar (the
grammar also parses plain JavaScript).  ``parse`` is a small optional helper
that looks the grammar up through ``tag_languages.language_for``.

Unsupported or ambiguous scope constructs (``with``, direct ``eval``,
unrenameable shorthand destructuring bindings, duplicate bindings, syntax
errors) raise ``ValueError`` instead of returning a partial or unsafe map.
"""
from __future__ import annotations

import importlib
from typing import Any

from ozagia.index.tag_languages import language_for

__all__ = ["parse", "resolve"]

_COMMENT_TYPES = frozenset({"comment", "html_comment", "hash_bang_line"})
_DECLARATION_TYPES = frozenset({
    "lexical_declaration",
    "variable_declaration",
    "function_declaration",
    "generator_function_declaration",
    "class_declaration",
})
_TYPE_ONLY_TYPES = frozenset({
    "type_annotation",
    "type_arguments",
    "type_parameters",
    "type_parameter",
    "type_identifier",
    "predefined_type",
    "type_query",
    "type_predicate",
    "type_alias_declaration",
    "interface_declaration",
    "interface_body",
    "constraint",
    "method_signature",
    "property_signature",
    "call_signature",
    "construct_signature",
    "index_signature",
})
_UNSUPPORTED_DECLARATIONS = frozenset({
    "enum_declaration",
    "internal_module",
    "module",
    "using_declaration",
    "ambient_declaration",
})


def _named(node: Any) -> list[Any]:
    return [c for c in node.named_children if c.type not in _COMMENT_TYPES]


def _same(a: Any, b: Any) -> bool:
    return (
        a is not None
        and b is not None
        and a.type == b.type
        and a.start_byte == b.start_byte
        and a.end_byte == b.end_byte
    )


def parse(source: str | bytes, path: str = "component.js") -> Any:
    """Parse ``source`` with the optional tree-sitter grammar for ``path``."""
    entry = language_for(path)
    if entry is None or entry.get("backend") != "tree-sitter":
        raise ValueError(f"no tree-sitter grammar for {path!r}")
    try:
        from tree_sitter import Language, Parser
        grammar = importlib.import_module(entry["module"])
        parser = Parser(Language(getattr(grammar, entry["factory"])()))
    except (ImportError, AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("tree-sitter grammar is unavailable") from exc
    data = source.encode("utf-8") if isinstance(source, str) else bytes(source)
    return parser.parse(data)


class _Binding:
    __slots__ = ("name", "decl_start", "private")

    def __init__(self, name: str, decl_start: int, private: bool) -> None:
        self.name = name
        self.decl_start = decl_start
        self.private = private


class _Scope:
    __slots__ = ("kind", "parent", "bindings")

    def __init__(self, kind: str, parent: "_Scope | None") -> None:
        self.kind = kind
        self.parent = parent
        self.bindings: dict[str, _Binding] = {}

    def function_scope(self) -> "_Scope":
        scope = self
        while scope.kind not in ("function", "program"):
            if scope.parent is None:
                break
            scope = scope.parent
        return scope


def _is_type_node(node_type: str) -> bool:
    return node_type in _TYPE_ONLY_TYPES or node_type.endswith("_type")


class _Resolver:
    def __init__(self, root: Any, *, names_only: bool = False) -> None:
        self.names_only = names_only
        self.root = root
        self.refs: list[tuple[int, str, _Scope]] = []
        self.publics: list[tuple[int, str, _Scope]] = []
        self.bindings: list[_Binding] = []
        self.claims: dict[int, str] = {}

    # -- occurrence bookkeeping -------------------------------------------------
    def _text(self, node: Any) -> str:
        raw = node.text
        if isinstance(raw, bytes):
            return raw.decode("utf-8")
        if raw is None:
            raise ValueError("tree node has no source text")
        return str(raw)

    def _claim(self, node: Any, role: str) -> None:
        start = int(node.start_byte)
        if start in self.claims:
            raise ValueError(
                f"ambiguous identifier at byte {start}: {self.claims[start]} and {role}"
            )
        self.claims[start] = role

    def _declare(self, scope: _Scope, node: Any, public: bool = False) -> _Binding:
        name = self._text(node)
        if not name:
            raise ValueError("empty binding name")
        if name in scope.bindings:
            raise ValueError(f"ambiguous duplicate declaration of {name!r}")
        if (
            scope.kind == "block"
            and scope.parent is not None
            and scope.parent.kind == "function"
            and name in scope.parent.bindings
        ):
            raise ValueError(f"ambiguous declaration shadows parameter {name!r}")
        self._claim(node, "declaration")
        binding = _Binding(
            name,
            int(node.start_byte),
            private=not public and scope.kind != "program",
        )
        scope.bindings[name] = binding
        self.bindings.append(binding)
        return binding

    def _ref(self, node: Any, scope: _Scope) -> None:
        self._claim(node, "reference")
        self.refs.append((int(node.start_byte), self._text(node), scope))

    def _public_ref(self, node: Any, scope: _Scope) -> None:
        self._claim(node, "public name")
        self.publics.append((int(node.start_byte), self._text(node), scope))

    def _lookup(self, scope: _Scope | None, name: str) -> _Binding | None:
        while scope is not None:
            binding = scope.bindings.get(name)
            if binding is not None:
                return binding
            scope = scope.parent
        return None

    # -- binding patterns -------------------------------------------------------
    def _bind_pattern(self, node: Any, scope: _Scope, public: bool = False) -> None:
        if node is None:
            raise ValueError("missing binding pattern")
        kind = node.type
        if kind == "identifier":
            self._declare(scope, node, public)
            return
        if kind == "shorthand_property_identifier_pattern":
            if self.names_only:
                self._declare(scope, node, public=True)
                return
            name = self._text(node)
            raise ValueError(
                f"cannot safely rename shorthand destructuring binding {name!r}"
            )
        if kind == "parenthesized_pattern":
            named = _named(node)
            if len(named) != 1:
                raise ValueError("unsupported parenthesized destructuring pattern")
            self._bind_pattern(named[0], scope, public)
            return
        if kind == "object_pattern":
            for child in _named(node):
                ctype = child.type
                if ctype == "shorthand_property_identifier_pattern":
                    self._bind_pattern(child, scope, public=True)
                    continue
                if ctype == "pair_pattern":
                    key = child.child_by_field_name("key")
                    if key is not None and key.type == "computed_property_name":
                        self._visit(key, scope)
                    elif key is not None and key.type != "property_identifier":
                        raise ValueError(
                            f"unsupported destructuring key {key.type!r}"
                        )
                    value = child.child_by_field_name("value")
                    if value is None:
                        raise ValueError("destructuring property has no pattern")
                    self._bind_pattern(value, scope, public)
                elif ctype == "object_assignment_pattern":
                    self._bind_object_assignment(child, scope, public)
                elif ctype == "rest_pattern":
                    self._bind_rest(child, scope, public)
                elif ctype in (
                    "identifier",
                    "object_pattern",
                    "array_pattern",
                    "assignment_pattern",
                ):
                    self._bind_pattern(child, scope, public)
                else:
                    raise ValueError(f"unsupported object pattern member {ctype!r}")
            return
        if kind == "array_pattern":
            for child in _named(node):
                ctype = child.type
                if ctype in (
                    "identifier",
                    "object_pattern",
                    "array_pattern",
                    "assignment_pattern",
                    "rest_pattern",
                ):
                    if ctype == "rest_pattern":
                        self._bind_rest(child, scope, public)
                    else:
                        self._bind_pattern(child, scope, public)
                else:
                    raise ValueError(f"unsupported array pattern member {ctype!r}")
            return
        if kind == "assignment_pattern":
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is None:
                raise ValueError("destructuring default has no binding")
            self._bind_pattern(left, scope, public)
            if right is not None:
                self._visit(right, scope)
            return
        if kind == "rest_pattern":
            self._bind_rest(node, scope, public)
            return
        if kind == "object_assignment_pattern":
            self._bind_object_assignment(node, scope, public)
            return
        raise ValueError(f"unsupported binding pattern {kind!r}")

    def _bind_rest(self, node: Any, scope: _Scope, public: bool) -> None:
        named = _named(node)
        if len(named) != 1:
            raise ValueError("unsupported rest pattern")
        self._bind_pattern(named[0], scope, public)

    def _bind_object_assignment(self, node: Any, scope: _Scope, public: bool) -> None:
        named = _named(node)
        if not named:
            raise ValueError("empty object assignment pattern")
        self._bind_pattern(named[0], scope, public)
        for child in named[1:]:
            self._visit(child, scope)

    def _bind_parameter(self, node: Any, scope: _Scope) -> None:
        if node is None:
            return
        kind = node.type
        if kind in ("required_parameter", "optional_parameter"):
            pattern = node.child_by_field_name("pattern")
            value = node.child_by_field_name("value")
            if pattern is None:
                named = [c for c in _named(node) if not _is_type_node(c.type)]
                if not named:
                    raise ValueError("parameter has no pattern")
                pattern = named[0]
            self._bind_pattern(pattern, scope)
            if value is not None:
                self._visit(value, scope)
            for child in _named(node):
                if child.type == "type_annotation":
                    self._visit_type(child, scope)
            return
        if kind == "type_annotation":
            self._visit_type(node, scope)
            return
        self._bind_pattern(node, scope)

    def _bind_parameters(self, params: Any, scope: _Scope) -> None:
        if params is None:
            return
        if params.type == "required_parameter" or params.type == "optional_parameter":
            self._bind_parameter(params, scope)
            return
        if params.type != "formal_parameters":
            self._bind_parameter(params, scope)
            return
        for child in _named(params):
            if child.type == "type_annotation":
                self._visit_type(child, scope)
            else:
                self._bind_parameter(child, scope)

    # -- type-only subtrees -----------------------------------------------------
    def _visit_type(self, node: Any, scope: _Scope) -> None:
        if node is None:
            return
        if node.type == "type_query":
            self._walk_type_query(node, scope)
            return
        for child in node.named_children:
            self._visit_type(child, scope)

    def _walk_type_query(self, node: Any, scope: _Scope) -> None:
        if node.type == "identifier":
            self._ref(node, scope)
            return
        if node.type in ("property_identifier", "type_identifier", "comment"):
            return
        for child in node.named_children:
            self._walk_type_query(child, scope)

    # -- functions and classes --------------------------------------------------
    def _visit_function(
        self,
        node: Any,
        scope: _Scope,
        *,
        declaration: bool,
        public: bool = False,
    ) -> None:
        name = node.child_by_field_name("name")
        func_scope = _Scope("function", scope)
        if declaration:
            if name is not None:
                self._declare(scope, name, public)
        elif name is not None:
            self._declare(func_scope, name, public)
        params = None
        for child in node.children:
            if child.type == "formal_parameters":
                params = child
                break
        if params is None:
            params = node.child_by_field_name("parameter")
        if params is None:
            params = node.child_by_field_name("parameters")
        if params is not None:
            self._bind_parameters(params, func_scope)
        body = node.child_by_field_name("body")
        for child in _named(node):
            if _same(child, name) or _same(child, params) or _same(child, body):
                continue
            if child.type in ("formal_parameters", "required_parameter", "optional_parameter"):
                continue
            if _is_type_node(child.type):
                self._visit_type(child, scope)
            elif child.type == "decorator":
                self._visit(child, scope)
        if body is not None:
            self._visit(body, func_scope)

    def _visit_class(self, node: Any, scope: _Scope, *, declaration: bool, public: bool = False) -> None:
        name = node.child_by_field_name("name")
        if declaration:
            if name is not None:
                self._declare(scope, name, public)
        class_scope = _Scope("class", scope)
        if not declaration and name is not None:
            self._declare(class_scope, name, public)
        for child in node.named_children:
            if _same(child, name):
                continue
            if _is_type_node(child.type):
                self._visit_type(child, scope)
                continue
            if child.type in ("class", "class_body", "class_heritage", "decorator"):
                if child.type == "decorator":
                    self._visit(child, scope)
                else:
                    self._visit(child, class_scope)
                continue
            self._visit(child, class_scope)

    # -- traversal --------------------------------------------------------------
    def _visit(self, node: Any, scope: _Scope, public: bool = False) -> None:
        if node is None:
            return
        kind = node.type
        if kind in _COMMENT_TYPES:
            return
        if kind == "with_statement":
            raise ValueError("with statements are unsupported for scope resolution")
        if kind == "call_expression":
            callee = node.child_by_field_name("function")
            while callee is not None and callee.type == "parenthesized_expression":
                inner = _named(callee)
                callee = inner[0] if len(inner) == 1 else None
            if callee is not None and callee.type == "identifier" and self._text(callee) == "eval":
                raise ValueError("direct eval is unsupported for scope resolution")
        if kind in _UNSUPPORTED_DECLARATIONS:
            raise ValueError(f"unsupported declaration {kind!r}")
        if _is_type_node(kind) and kind not in ("type_query",):
            self._visit_type(node, scope)
            return
        if kind == "type_query":
            self._visit_type(node, scope)
            return
        if kind == "identifier":
            self._ref(node, scope)
            return
        if kind == "type_identifier":
            return
        if kind == "property_identifier":
            return
        if kind == "private_property_identifier":
            return
        if kind == "statement_identifier":
            return
        if kind == "shorthand_property_identifier":
            self._public_ref(node, scope)
            return
        if kind == "shorthand_property_identifier_pattern":
            name = self._text(node)
            raise ValueError(
                f"cannot safely rename shorthand destructuring binding {name!r}"
            )
        if kind == "statement_block":
            block_scope = _Scope("block", scope)
            for child in _named(node):
                self._visit(child, block_scope)
            return
        if kind in ("function_declaration", "generator_function_declaration"):
            self._visit_function(node, scope, declaration=True, public=public)
            return
        if kind in ("function_expression", "generator_function"):
            self._visit_function(node, scope, declaration=False, public=public)
            return
        if kind == "arrow_function":
            self._visit_function(node, scope, declaration=False, public=public)
            return
        if kind == "method_definition":
            name = node.child_by_field_name("name")
            if name is not None:
                if name.type == "computed_property_name":
                    self._visit(name, scope)
                elif name.type not in ("property_identifier", "private_property_identifier"):
                    if name.type == "identifier":
                        self._visit(name, scope)
                    elif _is_type_node(name.type):
                        self._visit_type(name, scope)
            decorators = [c for c in _named(node) if c.type == "decorator"]
            for decorator in decorators:
                self._visit(decorator, scope)
            func_scope = _Scope("function", scope)
            for child in _named(node):
                if _same(child, name) or child.type == "decorator":
                    continue
                if child.type == "formal_parameters":
                    self._bind_parameters(child, func_scope)
                elif child.type == "statement_block":
                    self._visit(child, func_scope)
                elif _is_type_node(child.type):
                    self._visit_type(child, scope)
                else:
                    self._visit(child, func_scope)
            return
        if kind == "class_declaration":
            self._visit_class(node, scope, declaration=True, public=public)
            return
        if kind == "class_expression":
            self._visit_class(node, scope, declaration=False, public=public)
            return
        if kind == "class":
            self._visit_class(node, scope, declaration=False, public=public)
            return
        if kind == "class_static_block":
            static_scope = _Scope("function", scope)
            for child in _named(node):
                self._visit(child, static_scope)
            return
        if kind in ("variable_declaration", "lexical_declaration"):
            is_var = kind == "variable_declaration"
            target = scope.function_scope() if is_var else scope
            for child in _named(node):
                if child.type != "variable_declarator":
                    continue
                name = child.child_by_field_name("name")
                value = child.child_by_field_name("value")
                if name is None:
                    raise ValueError("variable declarator has no binding name")
                self._bind_pattern(name, target, public)
                for piece in _named(child):
                    if _same(piece, name) or _same(piece, value):
                        continue
                    if _is_type_node(piece.type):
                        self._visit_type(piece, scope)
                if value is not None:
                    self._visit(value, scope)
            return
        if kind == "for_statement":
            for_scope = _Scope("for", scope)
            initializer = node.child_by_field_name("initializer")
            body = node.child_by_field_name("body")
            if initializer is not None:
                self._visit(initializer, for_scope)
            for child in _named(node):
                if _same(child, initializer) or _same(child, body):
                    continue
                if child.type in ("lexical_declaration", "variable_declaration"):
                    self._visit(child, for_scope)
                else:
                    self._visit(child, for_scope, public=False)
            if body is not None:
                self._visit(body, for_scope)
            return
        if kind == "for_in_statement":
            for_scope = _Scope("for", scope)
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            body = node.child_by_field_name("body")
            decl_kind = None
            for child in node.children:
                if child.type in ("var", "let", "const"):
                    decl_kind = child.type
                    break
            if left is not None:
                if decl_kind == "var":
                    self._bind_pattern(left, scope.function_scope(), public)
                elif decl_kind in ("let", "const"):
                    self._bind_pattern(left, for_scope, public)
                else:
                    self._visit(left, for_scope)
            if right is not None:
                self._visit(right, scope)
            if body is not None:
                self._visit(body, for_scope)
            return
        if kind == "catch_clause":
            catch_scope = _Scope("catch", scope)
            param = node.child_by_field_name("parameter")
            body = node.child_by_field_name("body")
            if param is not None:
                self._bind_pattern(param, catch_scope)
                for child in _named(node):
                    if _same(child, param) or _same(child, body):
                        continue
                    if _is_type_node(child.type):
                        self._visit_type(child, scope)
            if body is not None:
                self._visit(body, catch_scope)
            return
        if kind == "switch_statement":
            switch_scope = _Scope("switch", scope)
            value = node.child_by_field_name("value")
            if value is not None:
                self._visit(value, scope)
            for child in _named(node):
                if _same(child, value):
                    continue
                self._visit(child, switch_scope)
            return
        if kind == "import_statement":
            return
        if kind == "export_statement":
            for child in _named(node):
                if child.type == "export_clause":
                    self._visit_export_clause(child, scope)
                elif child.type in _DECLARATION_TYPES or child.type in (
                    "function_expression",
                    "generator_function",
                    "class_expression",
                    "class",
                ):
                    self._visit(child, scope, public=True)
                elif _is_type_node(child.type):
                    self._visit_type(child, scope)
                else:
                    self._visit(child, scope)
            return
        if kind == "labeled_statement":
            for child in _named(node):
                if child.type != "statement_identifier":
                    self._visit(child, scope)
            return
        # Generic expression/statement traversal: only identifier nodes carry
        # value references; property/shorthand/type nodes are handled above.
        for child in _named(node):
            self._visit(child, scope)

    def _visit_export_clause(self, node: Any, scope: _Scope) -> None:
        for child in _named(node):
            if child.type != "export_specifier":
                continue
            identifiers = [c for c in _named(child) if c.type == "identifier"]
            if not identifiers:
                continue
            local = identifiers[0]
            self._public_ref(local, scope)
            # A second identifier is the exported alias, kept literal.

    def run(self) -> dict[int, int]:
        program = _Scope("program", None)
        for child in _named(self.root):
            self._visit(child, program)
        for _, name, scope in self.publics:
            binding = self._lookup(scope, name)
            if binding is not None:
                binding.private = False
        mapping: dict[int, int] = {}
        for start, name, scope in self.refs:
            binding = self._lookup(scope, name)
            if binding is not None and binding.private:
                if start in mapping:
                    raise ValueError(f"overlapping occurrence at byte {start}")
                mapping[start] = binding.decl_start
        for binding in self.bindings:
            if not binding.private:
                continue
            if binding.decl_start in mapping:
                raise ValueError(
                    f"overlapping declaration at byte {binding.decl_start}"
                )
            mapping[binding.decl_start] = binding.decl_start
        return dict(sorted(mapping.items()))


def resolve(root: Any) -> dict[int, int]:
    """Return ``{occurrence_start_byte: declaration_start_byte}`` for privates.

    ``root`` is the tree-sitter TSX ``program`` root node.  Only identifiers
    that resolve to a private local binding are included, along with their
    declaration identifiers.  Public/global/property/shorthand names are left
    out so edits built from the map cannot overlap or change external names.
    """
    if root is None or getattr(root, "type", None) != "program":
        raise ValueError("resolve expects a tree-sitter TSX program root node")
    if getattr(root, "has_error", False):
        raise ValueError("source has syntax errors; scope resolution is ambiguous")
    return _Resolver(root).run()


def free_names(root: Any) -> list[str]:
    """External references in a standalone parsed script, without renaming."""
    if root.type != "program" or root.has_error:
        raise ValueError("invalid script")
    resolver = _Resolver(root, names_only=True)
    resolver.run()
    return sorted({name for _, name, scope in resolver.refs + resolver.publics
                   if resolver._lookup(scope, name) is None})
