"""Derive bounded evidence and regression plans from a trusted source inventory."""
import ast
from hashlib import sha256
import re


def terms(value):
    return {s[:-1] if s.endswith('s') and not s.endswith(('ss','as','is')) else s
            for s in re.findall('[a-z]{4,}', value.lower())} - {
        'test', 'with', 'from', 'that', 'when', 'check', 'require', 'unknown', 'core'}


def inventory(files):
    """Files and their bytes are supplied by the host, never by the task."""
    result = {}
    for path, raw in sorted(files.items()):
        if not path.endswith('.py') or len(raw) > 131072:
            continue
        tree = ast.parse(raw)
        imports = {n.asname or n.name: n.name for stmt in tree.body if isinstance(stmt, ast.Import)
                   for n in stmt.names}
        cases = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')]
        result[path] = dict(digest=sha256(raw).hexdigest(), cases=cases, imports=imports, tree=tree)
    return result


def plan(packet, index):
    summary = packet['task']['summary']
    words = terms(summary)
    matches = []
    for path, item in index.items():
        if not item['cases']:
            continue
        overlap = words & terms(' '.join(item['cases']))
        named = words & terms(path.split('/')[-1])
        if len(overlap | named) < 2:
            continue
        matches.append((len(named)*4 + len(overlap), path, sorted(overlap | named)))
    matches.sort(key=lambda x: (-x[0], x[1]))
    result = dict(task=packet['task']['id'], revision=packet['revision'], snapshot=packet['snapshot'],
                  criteria=[s.strip() for s in re.split(r'[.;] +', summary) if s.strip()],
                  evidence=[], capability='evidence_map', gaps=['candidate evidence only; semantic review required'])
    for score, path, matched in matches[:3]:
        item = index[path]
        result['evidence'].append(dict(path=path, sha256=item['digest'], matched=matched,
            tests=[name for name in item['cases'] if words & terms(name)], executed=False))
    if not matches:
        result['gaps'] = ['no matching test evidence in approved inventory']
        return result
    if len(matches)>1 and matches[0][0] == matches[1][0]:
        result['gaps'].append('ambiguous suite')
        return result
    path = matches[0][1]
    item = index[path]
    options = []
    for alias, module in item['imports'].items():
        source = 'tools/' + module + '.py'
        if source not in index or not words & terms(module):
            continue
        for fn in index[source]['tree'].body:
            if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith('parse_'):
                continue
            if len(fn.args.args)-len(fn.args.defaults) != 1 or fn.args.kwonlyargs:
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Try) or not any(isinstance(n, ast.Call) and
                        ast.unparse(n.func) == 'json.loads' for n in ast.walk(node)):
                    continue
                for handler in node.handlers:
                    if isinstance(handler.type, ast.Tuple) and any(isinstance(n, ast.Name) and
                            n.id == 'RecursionError' for n in handler.type.elts):
                        options.append((source, alias, fn.name, handler.lineno))
    if len(options)==1:
        source, alias, name, line = options[0]
        capability = ('comparison_coverage' if any('excessive_json_depth' in n for n in item['cases'])
                      else 'exception_regression')
        result.update(capability=capability, source=source, test=path, alias=alias,
                      function=name, line=line, source_sha256=index[source]['digest'])
    return result


def regression(text, proposal):
    """Insert a test into the one unittest class identified by the AST."""
    tree = ast.parse(text)
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and
               any(ast.unparse(b)=='unittest.TestCase' for b in n.bases)]
    if len(classes)!=1 or any(not proposal[k].isidentifier() for k in ('alias','function')):
        raise ValueError('ambiguous test target')
    # The accelerated decoder's stack limit varies by platform. Exercise the
    # standard library's recursive Python scanner with real nested JSON.
    method = ast.parse('''def test_excessive_json_depth_is_a_validation_error(self):
    import json as _depth_json
    from unittest.mock import patch as _depth_patch
    _decoder = _depth_json.JSONDecoder()
    _decoder.scan_once = _depth_json.scanner.py_make_scanner(_decoder)
    with _depth_patch.object(_depth_json, '_default_decoder', _decoder), _depth_patch.object(_depth_json.scanner, 'make_scanner', _depth_json.scanner.py_make_scanner):
        with self.assertRaises(ValueError):
            module.parser('[' * 25000 + ']' * 25000)
''').body[0]
    call = method.body[-1].body[0].body[0].value.func
    call.value.id, call.attr = proposal['alias'], proposal['function']
    lines = text.splitlines(keepends=True)
    newline = '\r\n' if '\r\n' in text else '\n'
    lines.insert(classes[0].end_lineno, newline + ''.join('    '+s+newline for s in ast.unparse(method).splitlines()))
    candidate = ''.join(lines)
    ast.parse(candidate)
    return candidate


def mutant(text, proposal):
    tree = ast.parse(text)
    matches = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.lineno==proposal['line']]
    if len(matches)!=1 or not isinstance(matches[0].type, ast.Tuple):
        raise ValueError('missing handler')
    handler = matches[0].type
    handler.elts = [n for n in handler.elts if ast.unparse(n) != 'RecursionError']
    if not handler.elts:
        raise ValueError('empty handler')
    return ast.unparse(tree)
