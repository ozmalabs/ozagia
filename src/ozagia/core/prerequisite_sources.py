"""Static source locations for reviewed v76 prerequisites. No target imports or execution."""

import ast
from hashlib import sha256
from pathlib import Path

from ozagia.core.connected_fixture import HANDOVER, V76 as V76
from ozagia.core.write_gate_review import PREFIX, REV

SECRETS = 'src/ozagia/core/secrets.py'
ACCESS = 'src/ozagia/core/access.py'
SECRET_TESTS = 'tests/test_secrets.py'
ACCESS_TESTS = 'tests/test_console_oidc.py'
PINS = {
    SECRETS: '1f0a167624d7dfd85b655c0316b0592729ef695168010bc106b9e57be9e364fa',
    ACCESS: 'd28915603b8e1ef1548b19778089a0007a774e456d15e6bfaf636645291f5ee8',
    SECRET_TESTS: '3631c9c6a02670d8d7ea44c36e16ef0acdf89141e00c76c9bf8db678a4e47f21',
    ACCESS_TESTS: 'c543a7bc6091152c26cb55d56dfd8224a07e3a7e57e3bc7ceaeed6f88b75c0fb',
}
REFERENCES = {
    ('I0p', '`core/secrets.py` source and tests'): ('parse_ref',),
    ('I0q', 'Python `Redactor` source/tests'): ('Redactor',),
    ('I0r', '`SessionSecretStore` capture/lookup source and focused tests'):
        ('SessionSecretStore.capture', 'SessionSecretStore.resolve'),
    ('I0s', '`SessionSecretStore` request methods and lifecycle tests (`tests/test_secrets.py`)'):
        ('SessionSecretStore.request', 'SessionSecretStore.fulfill_request', 'SessionSecretStore.decline_request'),
    ('I0t', '`core/access.py` read/validation and `tests/test_console_oidc.py`'):
        ('read_registry', 'grants_for'),
    ('I0u', '`core/access.py::_mutate`'): ('_mutate',),
    **{('I0u', f'`{name}`'): (name,) for name in ('_locked', '_write', 'grant', 'revoke', 'set_system')},
}


def declarations(tree):
    result = {}
    for item in tree.body:
        if isinstance(item, (ast.ClassDef, ast.FunctionDef)):
            if item.name in result:
                raise ValueError('ambiguous prerequisite declaration')
            result[item.name] = item
    return result


def locations(source, tests, symbol, alias):
    owner, _, method = symbol.partition('.')
    node = declarations(source)[owner]
    if method:
        node = declarations(node)[method]
    calls = []
    for name, test in declarations(tests).items():
        if not name.startswith('test_'):
            continue
        sites = [n for n in ast.walk(test) if isinstance(n, ast.Call)]
        if method and not any(isinstance(n, ast.Assign) and len(n.targets) == 1
                              and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'store'
                              and isinstance(n.value, ast.Call) and ast.unparse(n.value.func) == f'{alias}.{owner}'
                              for n in test.body):
            continue
        target = f'store.{method}' if method else f'{alias}.{owner}'
        calls.extend(dict(test=name, line=n.lineno) for n in sites if ast.unparse(n.func) == target)
    callers = []
    if alias == 'access':
        for name, function in declarations(source).items():
            if isinstance(function, ast.FunctionDef):
                callers.extend(dict(function=name, line=n.lineno) for n in ast.walk(function)
                               if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == symbol)
    return dict(symbol=symbol, line=node.lineno, direct_test_calls=sorted(calls, key=lambda x: x['line']),
                access_callers=sorted(callers, key=lambda x: x['line']))


def inspect(graph, review, git):
    member, = [m for m in graph['members'] if m['id'] == 'ozagia']
    if graph['snapshot_digest'] not in HANDOVER or review['snapshot'] != graph['snapshot_digest'] or member['revision'] != REV:
        raise ValueError('unreviewed prerequisite source')
    trees = {}
    for path, expected in PINS.items():
        raw = git(Path(member['root']), 'cat-file', 'blob', REV + ':' + path)
        if sha256(raw).hexdigest() != expected:
            raise ValueError('changed prerequisite source')
        trees[path] = ast.parse(raw)
    rows = []
    for (local, token), symbols in REFERENCES.items():
        task = PREFIX + local
        row, = [v for v in review['rows'] if v['task'] == task and v['token'] == token]
        if row['category'] != 'manual' or row['resolved'] is not False or row['targets']:
            raise ValueError('unexpected prerequisite decision')
        src, tests, alias = ((ACCESS, ACCESS_TESTS, 'access') if local in ('I0t', 'I0u')
                             else (SECRETS, SECRET_TESTS, 'S'))
        refs = [locations(trees[src], trees[tests], name, alias) for name in symbols]
        rows.append(dict(task=task, token=token, plan_line=row['line'], source=src, tests=tests,
                         declarations=refs, resolved=False))
    return dict(snapshot=graph['snapshot_digest'], revision=REV, files=dict(PINS), rows=rows, executed=False,
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
