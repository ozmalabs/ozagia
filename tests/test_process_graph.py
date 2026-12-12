from pathlib import Path

import pytest

from ozagia.intent.process_graph import build_process_graph, ingest_process_graph, native_process_views


def test_process_graph_does_not_assume_a_shell_for_argv():
    graph = build_process_graph(['fish', '-c', 'echo $name'])
    assert [(n['language'], n['source'], n['status']) for n in graph['nodes'] if n['kind'] == 'program'] == [
        ('fish', 'echo $name', 'opaque'),
    ]
    assert build_process_graph('echo test', language='unknown')['nodes'][1]['status'] == 'opaque'


def test_embedded_python_is_transferred_to_the_native_ast_ingester():
    pytest.importorskip('tree_sitter_bash')
    pytest.importorskip('substrate_rs._native')
    pytest.importorskip('domains.ast_to_term')
    from ozagia.eval.shell_interpretation import Graph

    graph = build_process_graph('bash -lc \'python3 -c "print(1 + 2)" | tail -1\'')
    assert [n['language'] for n in graph['nodes'] if n['kind'] == 'program'] == ['bash', 'bash', 'python']
    substrate = Graph({'facts': [], 'interpretations': {}, 'version': '1'}).graph
    handles = []
    ingest_process_graph(substrate, graph, handles=handles)
    python = next(n for n in graph['nodes'] if n.get('language') == 'python')
    node = handles[python['id']]
    assert substrate.node(node)['attrs']['status'] == 'parsed'
    root, = substrate.neighbours(node, 'process_ast')
    assert substrate.node(root)['attrs']['ast_type'] == 'Module'


def test_unknown_embedded_source_stays_unresolved():
    pytest.importorskip('tree_sitter_bash')
    graph = build_process_graph('python3 -c "$SCRIPT"')
    python = next(n for n in graph['nodes'] if n.get('language') == 'python')
    assert python['source'] is None
    assert python['status'] == 'unresolved'


def test_native_process_view_applies_only_the_supported_function_body():
    pytest.importorskip('substrate_rs._native')
    adapter = pytest.importorskip('domains.ast_to_term')
    from ozagia.eval.shell_interpretation import Graph

    ocelot_root = Path(adapter.__file__).resolve().parents[1]
    for source, expected in [
        ('def calculate():\n    return 6 * 7\n', 42),
        ('def calculate():\n    return 2**60\n', None),
        ('def calculate(x=print("side effect")):\n    return 42\n', None),
        ('def calculate():\n    return 42\nprint(calculate())\n', None),
        ('def calculate():\n    return missing\n', None),
    ]:
        runtime = Graph({'facts': [], 'interpretations': {}, 'version': '1'})
        process = build_process_graph(['python3', '-c', source])
        handles = []
        ingest_process_graph(runtime.graph, process, handles=handles)
        result = native_process_views(runtime.graph, runtime.agent, process, handles, ocelot_root)
        record, = result['records']
        assert record['status'] == ('effect_unresolved' if expected is None else 'native_view')
        assert record.get('result') == expected


@pytest.mark.parametrize(('language', 'source'), [('rust', 'fn f() -> i32 { 42 }'), ('lua', 'return 42')])
def test_existing_ocelot_cst_ingester_is_used(language, source):
    pytest.importorskip(f'tree_sitter_{language}')
    pytest.importorskip('substrate_rs._native')
    pytest.importorskip('domains.ts_ingest')
    from ozagia.eval.shell_interpretation import Graph

    runtime = Graph({'facts': [], 'interpretations': {}, 'version': '1'})
    process = build_process_graph(source, language=language)
    handles = []
    ingest_process_graph(runtime.graph, process, handles=handles)
    assert runtime.graph.node(handles[1])['attrs']['status'] == 'syntax_ingested'
    cst, = runtime.graph.neighbours(handles[1], 'process_cst')
    assert runtime.graph.node(cst)['type'] == 'CstNode'


@pytest.mark.parametrize(('language', 'source', 'expected'), [
    ('rust', 'fn calc() -> i32 { 6 * 7 }', 42),
    ('lua', ['lua', '-e', 'function calc() return 6 * 7 end'], 42),
    ('rust', 'fn calc() -> u8 { 256 }', None),
    ('rust', 'fn calc() -> i32 { 6 * 7', None),
    ('lua', 'function calc() return 2 ^ 10 end', None),
    ('lua', 'function calc() return 42 end\nprint(calc())', None),
])
def test_correspondence_readers_drive_native_effect(language, source, expected):
    pytest.importorskip(f'tree_sitter_{language}')
    pytest.importorskip('substrate_rs._native')
    adapter = pytest.importorskip('domains.ts_ingest')
    from ozagia.eval.shell_interpretation import Graph

    runtime = Graph({'facts': [], 'interpretations': {}, 'version': '1'})
    process = build_process_graph(source, language=language)
    handles = []
    ingest_process_graph(runtime.graph, process, handles=handles)
    result = native_process_views(runtime.graph, runtime.agent, process, handles,
                                  Path(adapter.__file__).resolve().parents[1])
    record, = result['records']
    assert record['language'] == language
    assert record['status'] == ('effect_unresolved' if expected is None else 'native_view')
    assert record.get('result') == expected
