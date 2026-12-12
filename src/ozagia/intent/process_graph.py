"""Represent an invocation and its embedded programs without executing them."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from ozagia.intent.shell_graph import build_graph

_SHELLS = {'bash', 'sh', 'dash', 'ksh', 'zsh', 'fish'}
_PYTHON = re.compile(r'python(?:\d+(?:\.\d+)?)?\Z')
_LITERAL = re.compile(r'[\w./:+-]+\Z')


def _literal(data, node, children):
    if node['kind'] in {'command_name', 'concatenation'}:
        parts = [_literal(data, child, children) for child in children[node['id']]]
        return ''.join(parts) if parts and all(part is not None for part in parts) else None
    source = data[node['start_byte']:node['end_byte']].decode()
    if node['kind'] == 'raw_string':
        return source[1:-1]
    if node['kind'] == 'string' and not any(char in source[1:-1] for char in '$`\\'):
        return source[1:-1]
    if node['kind'] in {'word', 'number'} and _LITERAL.fullmatch(source):
        return source
    return None


def _embedded(executable, argv):
    name = executable.rsplit('/', 1)[-1]
    if name == 'lua' or re.fullmatch(r'lua5\.[1-4]', name):
        if argv[:1] == ['-e']:
            return 'lua', argv[1] if len(argv) > 1 else None
        return None
    if not (_PYTHON.fullmatch(name) or name in _SHELLS):
        return None
    # Recognize exact -c, or the common shell -lc/-cl forms. Unknown preceding
    # flags can consume a value, so do not guess what later arguments mean.
    python = bool(_PYTHON.fullmatch(name))
    permitted = {'-B', '-E', '-I', '-s', '-S', '-u'} if python else {'-l', '-e', '-u', '-x'}
    for i, arg in enumerate(argv):
        if arg == '-c' or (not python and arg in {'-lc', '-cl'}):
            return ('python' if python else name), (argv[i + 1] if i + 1 < len(argv) else None)
        if arg not in permitted:
            break
    return None


def build_process_graph(source, *, language='bash', max_depth=8, shell_parsers=None):
    """Build a process observation from source text or literal argv.

    The outer language is supplied by the caller. Shells are not interchangeable:
    Bash is provided by default; other dialects may supply parsers that return
    the shell syntax graph schema. Unsupported dialects retain opaque program nodes.
    Python source is delegated to Ocelot's AST adapter at ingestion and does
    not imply that any Python calls ran.
    """
    parsers = {'bash': build_graph, **(shell_parsers or {})}
    nodes, edges = [], []

    def add(kind, **attrs):
        ident = len(nodes)
        nodes.append(dict(id=ident, kind=kind, **attrs))
        return ident

    def link(parent, target, relation, **attrs):
        edges.append(dict(source=parent, target=target, relation=relation, **attrs))

    def invocation(parent, argv, depth):
        executable = argv[0] if argv else None
        child = add('invocation', executable=executable, argv=argv,
                    status='observed' if executable is not None else 'unresolved')
        link(parent, child, 'invokes')
        payload = _embedded(executable, argv[1:]) if executable is not None else None
        if payload:
            dialect, text = payload
            program(child, text, dialect, depth + 1)

    def program(parent, text, dialect, depth):
        status = 'unresolved' if text is None else 'opaque'
        root = add('program', language=dialect, source=text, status=status)
        link(parent, root, 'program')
        if text is None or depth > max_depth:
            return
        if dialect in {'python', 'rust', 'lua'} and dialect not in parsers:
            nodes[root]['status'] = 'pending_native_parse'
        elif dialect in parsers:
            syntax = parsers[dialect](text)
            data = text.encode()
            nodes[root]['status'] = syntax['status']
            handles = [add('shell_syntax', syntax_kind=n['kind'],
                           **{key: value for key, value in n.items() if key not in ('id', 'kind')})
                       for n in syntax['nodes']]
            link(root, handles[syntax['root']], 'syntax')
            children = [[] for _ in handles]
            fields = [[] for _ in handles]
            for edge in syntax['edges']:
                s, t = edge['source'], edge['target']
                link(handles[s], handles[t], 'syntax', field=edge['field'], index=edge['index'])
                child = syntax['nodes'][t]
                children[s].append(child)
                fields[s].append((edge['field'], child))
            for node in syntax['nodes']:
                if node['kind'] != 'command':
                    continue
                parts = fields[node['id']]
                name = next((n for field, n in parts if field == 'name'), None)
                if name is not None:
                    arguments = [n for field, n in parts if field == 'argument']
                    argv = [_literal(data, n, children) for n in [name, *arguments]]
                    invocation(handles[node['id']], argv, depth)

    root = add('observation', input_type='source' if isinstance(source, str) else 'argv')
    if isinstance(source, str):
        program(root, source, language, 0)
    elif isinstance(source, (list, tuple)) and source and all(isinstance(word, str) for word in source):
        invocation(root, list(source), 0)
    else:
        raise ValueError('process input must be source text or nonempty string argv')
    return dict(schema='ozagia.process_intent.v1', root=root, nodes=nodes, edges=edges)


def ingest_process_graph(substrate, process, *, handles=None):
    """Load process observations using the caller's `process_relation` grammar."""
    if handles is None:
        handles = []
    elif handles:
        raise ValueError('process handles must be empty before ingestion')
    native_programs = []
    for node in process['nodes']:
        attrs = {key: value for key, value in node.items() if key not in ('id', 'kind')}
        attrs['process_kind'] = node['kind']
        handles.append(substrate.add_node('ProcessEvidence', attrs))
        if node.get('status') == 'pending_native_parse':
            native_programs.append((handles[-1], node['language'], node['source']))
    for edge in process['edges']:
        attrs = {key: value for key, value in edge.items() if key not in ('source', 'target') and value is not None}
        substrate.add_edge(handles[edge['source']], 'process_relation', handles[edge['target']], attrs)
    installed = set()
    for program, language, source in native_programs:
        try:
            if language == 'python':
                from domains import ast_to_term

                if 'python' not in installed:
                    ast_to_term.open_ast_productions(substrate)
                    installed.add('python')
                parsed = ast_to_term.ingest_ast(substrate, source)
                substrate.add_edge(program, 'process_ast', parsed['root'])
                status = 'parsed'
            else:
                from domains import ts_ingest

                if 'cst' not in installed:
                    ts_ingest.open_cst_productions(substrate)
                    installed.add('cst')
                parsed = ts_ingest.ingest_source(substrate, source, language)
                substrate.add_edge(program, 'process_cst', parsed['root'])
                # Ocelot's adapter preserves the CST but does not report
                # whether Tree-sitter recovered from errors in this version.
                status = 'syntax_ingested'
        except (SyntaxError, RecursionError):
            status = 'partial'
        except (ImportError, ValueError):
            status = 'opaque'
        substrate.set_attr(program, 'status', status)
    return handles[process['root']]


def native_process_views(substrate, agent, process, handles, ocelot_root):
    """Expose supported pure functions to Ocelot's existing Program view rules.

    This is an offline experiment on a dedicated substrate. No invocation,
    module body, shell, or arbitrary source is evaluated. A view describes
    the supported function body, not the effect of launching its interpreter.
    """
    from hashlib import sha256

    from domains import ast_to_term

    seed_bytes = (Path(ocelot_root) / 'seeds/process_schema.json').read_bytes()
    manifest = json.loads(seed_bytes)
    installed = substrate.load_seed_manifest(manifest, agent)
    if installed.get('rules_skipped'):
        raise RuntimeError(f'Ocelot process seed did not install cleanly: {installed}')
    policy, = substrate.neighbours(agent, 'has_process_schema_policy')
    substrate.set_attr(policy, 'enabled', 1.0)
    substrate.add_production({
        'src': {'type': 'Program', 'var': 'src'}, 'edge_type': 'ir_subgraph',
        'tgt': {'type': 'Term.ProgSeq', 'var': 'tgt'}, 'provenance': 'ozagia:process_observation',
    })
    records = []
    for node in process['nodes']:
        language = node.get('language')
        if language not in {'python', 'rust', 'lua'}:
            continue
        observation = handles[node['id']]
        record = {'observation': node['id'], 'language': language, 'status': 'effect_unresolved'}
        records.append(record)
        supported = (_python_return(substrate, observation, ast_to_term) if language == 'python'
                     else _cst_return(substrate, observation, language))
        if supported is None:
            continue
        name, term = supported
        # Use the common exact integer subset, including Rust i32 bounds.
        if not _closed_integer_term(term):
            continue
        native = substrate.add_node('Program', {
            'name': name, 'owner_agent': agent, 'source_epoch': 1,
            'frame_epoch': 1, 'model_epoch': 1, 'probe_epoch': 1,
            'source_observation': observation,
        })
        ir = substrate.add_term_subgraph({'type': 'ProgSeq', 'stmts': [{'type': 'ProgReturn', 'value': term}]})
        substrate.add_edge(native, 'ir_subgraph', ir)
        record.update(name=name, program=native)
    substrate.run_rules(64)
    schemas = {substrate.node(view)['attrs'].get('realised_by'): view
               for view in substrate.neighbours(agent, 'has_process_schema')}
    for record in records:
        native = record.pop('program', None)
        if native is not None and native in schemas:
            view = schemas[native]
            # ProcessApply needs the result field interned by the native term
            # decoder; keep this a pure read of the admitted, bounded IR.
            substrate.intern('result')
            result = substrate.evaluate(
                {'type': 'ProcessApply', 'p': {'type': 'Var', 'name': 'process'},
                 'state': {'type': 'Var', 'name': 'state'}}, {'process': view, 'state': {}},
            )
            record.update(schema=str(view), status='native_view' if result is not None else 'effect_unresolved')
            if result is not None:
                record.update(result=result, effect='pure_function_return')
    return {'records': records, 'process_seed_sha256': sha256(seed_bytes).hexdigest()}


def _python_return(substrate, observation, ast_to_term):
    roots = substrate.neighbours(observation, 'process_ast')
    if not roots:
        return None
    module, = roots
    statements = substrate.neighbours(module, 'child')
    if len(statements) != 1:
        return None
    function, = statements
    attrs = substrate.node(function)['attrs']
    if attrs['ast_type'] != 'FunctionDef':
        return None
    fields = [(substrate.node(child)['attrs']['child_field'], child)
              for child in substrate.neighbours(function, 'child')]
    if sorted(field for field, _ in fields) != ['args', 'body']:
        return None
    args = dict(fields)['args']
    if substrate.neighbours(args, 'child'):
        return None
    emitter = ast_to_term.AstTermEmitter(substrate, held_leaves={}, module_root=module)
    try:
        return attrs['name'], emitter.emit_function(function)
    except ast_to_term.EmitError:
        return None


def _cst_return(substrate, observation, language):
    from domains import prog_ir_lua, prog_ir_rust

    roots = substrate.neighbours(observation, 'process_cst')
    if not roots:
        return None
    root, = roots
    functions = substrate.neighbours(root, 'child')
    if len(functions) != 1:
        return None
    function, = functions
    expected = 'function_item' if language == 'rust' else 'function_declaration'
    if substrate.node(function)['attrs']['kind'] != expected:
        return None
    pending = [function]
    while pending:
        current = pending.pop()
        attrs = substrate.node(current)['attrs']
        kind = attrs['kind']
        if kind == 'ERROR' or attrs.get('text') == '' or (kind in {'number', 'integer_literal'}
                                                        and not re.fullmatch(r'[0-9]+', attrs.get('text', ''))):
            return None
        pending.extend(substrate.neighbours(current, 'child'))
    if language == 'rust':
        return_types = [substrate.node(n)['attrs'] for n in substrate.neighbours(function, 'child')
                        if substrate.node(n)['attrs']['field'] == 'return_type']
        if len(return_types) != 1 or return_types[0].get('text') != 'i32':
            return None
    reader = prog_ir_rust if language == 'rust' else prog_ir_lua
    read = reader.read_fn_node(substrate, function)
    if not read['ok'] or read['params']:
        return None
    ir = read['ir']
    if ir['type'] == 'ProgSeq' and len(ir['stmts']) == 1:
        ir = ir['stmts'][0]
    return (read['name'], ir['value']) if ir['type'] == 'ProgReturn' else None


def _closed_integer_term(term):
    def bound(node):
        kind = node['type']
        if kind == 'Lit' and type(node.get('value')) is int:
            return abs(node['value']).bit_length()
        if kind == 'Minus':
            return 1 + max(bound(node['a']), bound(node['b']))
        if kind == 'Plus':
            return 1 + max(map(bound, node['items']))
        if kind == 'Times':
            return sum(map(bound, node['items']))
        return 32

    return bound(term) <= 31


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', type=Path)
    parser.add_argument('--language', default='bash', help='language of source input')
    parser.add_argument('--argv-json', help='literal argv as a JSON array, instead of source input')
    args = parser.parse_args()
    if args.file and args.argv_json is not None:
        parser.error('choose source input or --argv-json')
    try:
        if args.argv_json is not None:
            source = json.loads(args.argv_json)
            if not isinstance(source, list):
                parser.error('--argv-json must be a JSON array')
        else:
            source = (args.file.read_bytes() if args.file else sys.stdin.buffer.read()).decode()
        graph = build_process_graph(source, language=args.language)
    except (RuntimeError, ValueError) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps(graph, indent=2))


if __name__ == '__main__':
    main()
