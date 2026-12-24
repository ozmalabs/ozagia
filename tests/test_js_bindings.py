"""Tests for scope-resolved JavaScript/TypeScript identifier bindings."""
from __future__ import annotations

import pytest

from ozagia.index.js_bindings import parse, resolve

MESSAGE_LIST = '(function (global) {\n  "use strict";\n\n  function makeRow(row) {\n    const li = document.createElement("li");\n    li.className = "row";\n    li.dataset.id = String(row.id);\n    li.dataset.revision = String(row.revision);\n\n    const author = document.createElement("span");\n    author.className = "author";\n    author.textContent = row.author;\n\n    const text = document.createElement("span");\n    text.className = "text";\n    text.textContent = row.text;\n\n    li.append(author, text);\n    return li;\n  }\n\n  function create(rowsEl) {\n    function captureAnchor() {\n      const top = rowsEl.scrollTop;\n      for (const el of rowsEl.children) {\n        if (el.offsetTop + el.offsetHeight > top) {\n          return { id: el.dataset.id, offset: el.offsetTop - top };\n        }\n      }\n      return null;\n    }\n\n    function restoreAnchor(anchor) {\n      if (!anchor) return;\n      for (const el of rowsEl.children) {\n        if (el.dataset.id === anchor.id) {\n          rowsEl.scrollTop = Math.max(0, el.offsetTop - anchor.offset);\n          return;\n        }\n      }\n    }\n\n    function render(rows, preserveScroll) {\n      const apply = () => {\n        const fragment = document.createDocumentFragment();\n        for (const row of rows) {\n          fragment.appendChild(makeRow(row));\n        }\n        rowsEl.replaceChildren(fragment);\n      };\n      if (preserveScroll) {\n        const anchor = captureAnchor();\n        apply();\n        restoreAnchor(anchor);\n      } else {\n        apply();\n      }\n    }\n\n    return { render, captureAnchor, restoreAnchor };\n  }\n\n  global.OzmaMessageList = { create };\n})(window);\n'


@pytest.fixture(scope="module")
def parse_source():
    pytest.importorskip("tree_sitter")
    pytest.importorskip("tree_sitter_typescript")

    def _parse(source: str, path: str = "component.js"):
        return parse(source, path).root_node

    return _parse


def token_starts(root, name: str, types: tuple[str, ...] | None = None) -> list[int]:
    if types is None:
        types = (
            "identifier",
            "type_identifier",
            "property_identifier",
            "shorthand_property_identifier",
            "shorthand_property_identifier_pattern",
            "statement_identifier",
        )
    found: list[int] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in types and node.text == name.encode("utf-8"):
            found.append(int(node.start_byte))
        stack.extend(node.children)
    return sorted(found)


def token_spans(root) -> dict[int, int]:
    spans: dict[int, int] = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "identifier":
            spans[int(node.start_byte)] = int(node.end_byte)
        stack.extend(node.children)
    return spans


def test_message_list_private_bindings(parse_source):
    root = parse_source(MESSAGE_LIST, "message-list.js")
    mapping = resolve(root)

    starts = lambda text: token_starts(root, text)

    rows = starts("rowsEl")
    assert len(rows) == 6
    assert mapping[rows[0]] == rows[0]
    assert all(mapping[byte] == rows[0] for byte in rows[1:])

    row = starts("row")
    assert len(row) == 7
    assert mapping[row[0]] == row[0]
    assert all(mapping[byte] == row[0] for byte in row[1:5])
    # The render loop's row shadows makeRow's parameter.
    assert mapping[row[5]] == row[5]
    assert mapping[row[6]] == row[5]

    li = starts("li")
    assert len(li) == 6
    assert mapping[li[0]] == li[0]
    assert all(mapping[byte] == li[0] for byte in li[1:])

    top = starts("top")
    assert len(top) == 3
    assert mapping[top[0]] == top[0]
    assert all(mapping[byte] == top[0] for byte in top[1:])

    # el is a separate loop binding in captureAnchor and restoreAnchor.
    el = starts("el")
    assert len(el) == 8
    assert mapping[el[0]] == el[0]
    assert all(mapping[byte] == el[0] for byte in el[1:5])
    assert mapping[el[5]] == el[5]
    assert all(mapping[byte] == el[5] for byte in el[6:])

    # makeRow is private to the outer closure and called from render's apply.
    make_row = starts("makeRow")
    assert len(make_row) == 2
    assert mapping[make_row[0]] == make_row[0]
    assert mapping[make_row[1]] == make_row[0]

    # Public object shorthand names stay literal everywhere.
    for public in ("create", "render", "captureAnchor", "restoreAnchor"):
        occurrences = starts(public)
        assert occurrences
        assert not any(byte in mapping for byte in occurrences)

    # Globals, property names, and unbound identifiers stay literal.
    for literal in ("global", "window", "document", "String", "Math"):
        if literal == "global":
            continue
        for byte in starts(literal):
            assert byte not in mapping
    for prop in ("scrollTop", "children", "dataset", "className", "OzmaMessageList", "id"):
        for byte in starts(prop):
            assert byte not in mapping


def test_message_list_alpha_rename_has_no_overlapping_edits(parse_source):
    root = parse_source(MESSAGE_LIST, "message-list.js")
    mapping = resolve(root)
    spans = token_spans(root)
    names: dict[int, str] = {}
    edits: list[tuple[int, int, bytes]] = []
    for start, decl in sorted(mapping.items()):
        if decl not in names:
            names[decl] = f"v{len(names)}"
        edits.append((start, spans[start], names[decl].encode("ascii")))
    for (_, previous_end, _), (start, _, _) in zip(edits, edits[1:]):
        assert previous_end <= start, "rename edits overlap"
    renamed = bytearray(MESSAGE_LIST.encode("utf-8"))
    for start, end, replacement in reversed(edits):
        renamed[start:end] = replacement
    result = bytes(renamed)
    assert b"rowsEl" not in result
    assert b"scrollTop" in result
    assert b"OzmaMessageList" in result
    assert b"create" in result
    assert b"captureAnchor" in result
    assert b"restoreAnchor" in result
    assert b"window" in result
    assert not parse(result, "message-list.js").root_node.has_error


def test_closures_and_shadowing(parse_source):
    source = (
        "function outer(seed) {\n"
        "  let captured = seed;\n"
        "  function inner(captured) {\n"
        "    const make = () => captured + seed;\n"
        "    return make();\n"
        "  }\n"
        "  return inner(captured);\n"
        "}\n"
    )
    root = parse_source(source, "scope.js")
    mapping = resolve(root)

    outer_param = source.index("seed")
    seed_uses = token_starts(root, "seed")
    assert mapping[outer_param] == outer_param
    assert all(mapping[byte] == outer_param for byte in seed_uses)

    captured_outer = source.index("captured = seed")
    captured_inner = source.index("captured) {")
    inner_use = source.index("captured + seed")
    outer_call = source.rindex("inner(captured)")
    outer_use = outer_call + len("inner(")
    assert mapping[captured_outer] == captured_outer
    assert mapping[captured_inner] == captured_inner
    assert mapping[inner_use] == captured_inner
    assert mapping[outer_use] == captured_outer
    assert captured_outer != captured_inner

    # Top-level function outer is an externally visible/global name.
    assert source.index("function outer") + len("function ") not in mapping
    inner_decl = source.index("function inner") + len("function ")
    assert mapping[inner_decl] == inner_decl
    assert mapping[outer_call] == inner_decl
    make_decl = source.index("const make") + len("const ")
    assert mapping[make_decl] == make_decl
    assert mapping[source.index("make();")] == make_decl


def test_shorthand_export_and_property_names_stay_literal(parse_source):
    source = (
        "const topGlobal = 1;\n"
        "export const exported = topGlobal;\n"
        "export function api(arg) {\n"
        "  const hidden = arg;\n"
        "  const obj = { hidden, prop: hidden, other: arg };\n"
        "  return { api, obj, prop: obj.prop };\n"
        "}\n"
    )
    root = parse_source(source, "public.js")
    mapping = resolve(root)

    # Program-level and exported names are externally visible.
    for literal in ("topGlobal", "exported", "api", "prop", "obj", "hidden"):
        for byte in token_starts(root, literal):
            assert byte not in mapping
    # A parameter repeatedly used as a plain value remains private.
    arg_decl = source.index("arg)")
    arg_uses = token_starts(root, "arg")
    assert mapping[arg_decl] == arg_decl
    assert all(mapping[byte] == arg_decl for byte in arg_uses)

    plain = "function f(x) { return { key: x, [x]: 1 }; }\n"
    plain_root = parse_source(plain, "plain.js")
    plain_map = resolve(plain_root)
    x_decl = plain.index("x)")
    x_uses = token_starts(plain_root, "x")
    assert plain_map[x_decl] == x_decl
    assert all(plain_map[byte] == x_decl for byte in x_uses)
    for byte in token_starts(plain_root, "key"):
        assert byte not in plain_map


def test_safe_destructuring(parse_source):
    source = (
        "function f({a: b, c: [d = b], ...rest}, arr) {\n"
        "  const [e, g = e] = arr;\n"
        "  return b + d + rest + e + g;\n"
        "}\n"
    )
    root = parse_source(source, "destructure.js")
    mapping = resolve(root)
    for name in ("b", "d", "rest", "arr", "e", "g"):
        occurrences = token_starts(root, name, types=("identifier",))
        assert occurrences
        assert mapping[occurrences[0]] == occurrences[0]
        assert all(mapping[byte] == occurrences[0] for byte in occurrences)
    for literal in ("a", "c"):
        for byte in token_starts(root, literal):
            assert byte not in mapping


@pytest.mark.parametrize(
    "source",
    [
        "const {a} = obj;\n",
        "function f({a = 1}) { return a; }\n",
        "function f(a) { ({a} = obj); return a; }\n",
        "function f(a) { with (obj) { return a; } }\n",
        "function f() { return eval('a'); }\n",
        "function f(a) { let a = 1; return a; }\n",
        "function f() { const x = 1; const x = 2; return x; }\n",
    ],
)
def test_unsupported_or_ambiguous_scope_raises(parse_source, source):
    root = parse_source(source, "bad.js")
    with pytest.raises(ValueError):
        resolve(root)


def test_syntax_error_raises(parse_source):
    root = parse_source("function f( {", "broken.js")
    with pytest.raises(ValueError):
        resolve(root)


def test_tsx_parse_helper_and_jsx_component(parse_source):
    source = (
        "function view(item) {\n"
        "  return <Row value={item} />;\n"
        "}\n"
    )
    root = parse_source(source, "view.jsx")
    mapping = resolve(root)
    item_decl = source.index("item")
    for byte in token_starts(root, "item", types=("identifier",)):
        assert mapping[byte] == item_decl
