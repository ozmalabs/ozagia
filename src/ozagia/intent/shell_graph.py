"""Lossless source and typed Bash syntax for model-issued shell text.

The graph describes parsing, not execution. A variable expansion node retains
its spelling and children; it has no resolved value. Parser recovery is also
represented, so an incomplete command can still be inspected as a graph.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
from pathlib import Path
import sys
from typing import Any

SCHEMA = 'ozagia.shell_syntax.v1'


@lru_cache(maxsize=1)
def _language():
    try:
        from tree_sitter import Language
        import tree_sitter_bash
    except ImportError as exc:
        raise RuntimeError("Bash parser unavailable; install ozagia[shell-graph]") from exc
    return Language(tree_sitter_bash.language())


def build_graph(source: str) -> dict[str, Any]:
    """Parse Bash with no shell invocation, expansion or environment access.

    Edges point from parent to child. Each carries the grammar field, when
    present, and the child's ordinal. Anonymous nodes retain operators such
    as `&&` and `|&`; UTF-8 byte spans address the original source exactly.
    """
    language = _language()
    from tree_sitter import Parser

    data = source.encode('utf-8')
    root = Parser(language).parse(data).root_node
    nodes = []
    edges = []
    issues = []
    pending = [(root, None, None, None)]
    while pending:
        syntax, parent, index, field = pending.pop()
        ident = len(nodes)
        node = dict(id=ident, kind=syntax.type, named=syntax.is_named,
                    start_byte=syntax.start_byte, end_byte=syntax.end_byte)
        if not syntax.child_count:
            node['text'] = data[syntax.start_byte:syntax.end_byte].decode('utf-8')
        if syntax.is_error or syntax.is_missing:
            node['issue'] = 'missing' if syntax.is_missing else 'error'
            issues.append(ident)
        nodes.append(node)
        if parent is not None:
            edges.append(dict(source=parent, target=ident, index=index, field=field))
        for i, child in reversed(list(enumerate(syntax.children))):
            pending.append((child, ident, i, syntax.field_name_for_child(i)))
    return dict(schema=SCHEMA, dialect='bash', source=source, root=0,
                status='partial' if root.has_error else 'parsed', issues=issues, nodes=nodes, edges=edges)


def ingest_ocelot(graph, syntax, *, handles=None):
    """Translate a syntax graph into an Ocelot substrate; return the root node.

    The caller supplies the substrate and the grammar for `shell_child`.
    Field names live on edges and source text lives on the root.
    Ocelot rules may reason over them without asking Ozagia to select an intent.
    """
    if handles is None:
        handles = []
    elif handles:
        raise ValueError('syntax handles must be empty before ingestion')
    for node in syntax['nodes']:
        attrs = {key: value for key, value in node.items() if key != 'id'}
        if node['id'] == syntax['root']:
            attrs.update(source=syntax['source'], dialect=syntax['dialect'], status=syntax['status'])
        handles.append(graph.add_node('ShellSyntax', attrs))
    for edge in syntax['edges']:
        attrs = {'index': edge['index']}
        if edge['field'] is not None:
            attrs['field'] = edge['field']
        graph.add_edge(handles[edge['source']], 'shell_child', handles[edge['target']], attrs)
    return handles[syntax['root']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', type=Path, help='Bash source file; omit to read stdin')
    args = parser.parse_args()
    source = args.file.read_bytes() if args.file else sys.stdin.buffer.read()
    try:
        result = build_graph(source.decode('utf-8'))
    except (RuntimeError, UnicodeDecodeError) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
