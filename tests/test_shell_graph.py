import pytest

from ozagia.intent.shell_graph import build_graph, ingest_ocelot

pytest.importorskip('tree_sitter')
pytest.importorskip('tree_sitter_bash')


def test_complex_shell_keeps_structure_and_original_byte_spans():
    source = '''for name in *.txt; do
  printf '%s' "$(cat "$name")" 2>&1 | tail -n 2
done && cat <<'EOF'
λ && this is literal
EOF
'''
    graph = build_graph(source)
    assert graph['source'] == source
    assert graph['status'] == 'parsed'
    assert {'for_statement', 'command_substitution', 'file_redirect', 'pipeline', 'heredoc_redirect'} <= {
        n['kind'] for n in graph['nodes']
    }
    assert sum(n.get('text') == '&&' for n in graph['nodes']) == 1
    nodes = graph['nodes']
    assert any(nodes[e['source']]['kind'] == 'command' and e['field'] == 'argument'
               for e in graph['edges'])
    data = source.encode()
    for node in nodes:
        if 'text' in node:
            assert node['text'].encode() == data[node['start_byte']:node['end_byte']]


def test_recovered_parse_is_distinct_from_an_empty_script():
    broken = build_graph('echo "unfinished')
    assert broken['status'] == 'partial'
    assert broken['issues']
    assert build_graph('')['status'] == 'parsed'


def test_ocelot_adapter_preserves_operator_and_argument_relations():
    native = pytest.importorskip('substrate_rs._native')
    graph = native.Substrate()
    graph.add_production({
        'src': {'type': 'ShellSyntax', 'var': 's'}, 'edge_type': 'shell_child',
        'tgt': {'type': 'ShellSyntax', 'var': 't'}, 'provenance': 'test:shell-syntax',
    })
    syntax = build_graph('rg -F "a && b" README.md | tail -3')
    root = ingest_ocelot(graph, syntax)
    assert graph.node(root)['attrs']['source'] == syntax['source']
    assert graph.edge_count() == len(syntax['edges'])
    pipeline, = graph.neighbours(root, 'shell_child')
    children = [graph.node(n)['attrs'] for n in graph.neighbours(pipeline, 'shell_child')]
    assert any(n.get('text') == '|' for n in children)
    assert not any(n.get('text') == '&&' for n in children)
