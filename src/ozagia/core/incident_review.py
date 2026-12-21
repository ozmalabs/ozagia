"""Read-only regression review. Never import the inspected code or grant approval."""
import ast
from hashlib import sha256
import json

from ozagia.core import code_review as git


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


RULES = {
    'ozma-sdk': dict(id='optional-delegation', version=1, dimension='claims',
                     incident='https://github.com/ozmalabs/ozma-sdk/actions/runs/50738951991',
                     path='conformance/suites/python/test_delta_evolution.py',
                     question='Does the delegation test explicitly guard its optional signing dependency?',
                     condition='Only skip when cryptography is unavailable; retain the Ed25519 import.',
                     bad='b8502b415cd5081ec548b8209c84f60227849dab', good='b661dbf661db769b32a610f1e34bd82caf15b8f3'),
    'ozagia': dict(id='suite-path', version=1, dimension='resource_lifecycle',
                   incident='Four deferred SDK imports lost their path after suite discovery',
                   path='src/ozagia/core/sdk_range.py',
                   question='Does suite cleanup remove its own path entry after importing a test?',
                   condition='Filter by inserted object identity; never pop a position shared with imports.',
                   bad='439dba113e20e57a229a4f142ea25d9fb8b6dd7c', good='371f61d5c38c555c1f6e4565e8ae5c5a94d43187'),
}


def delegation(tree):
    cls, = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Evolution']
    fn, = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'test_delegation']
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and
               n.module == 'cryptography.hazmat.primitives.asymmetric.ed25519']
    if (len(imports) != 1 or imports[0] not in fn.body or imports[0].level
            or [alias.name for alias in imports[0].names] != ['Ed25519PrivateKey']
            or cls.decorator_list or any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                         and n.func.attr == 'skipTest' for n in ast.walk(fn))):
        return 'hold', fn.lineno
    if not fn.decorator_list:
        return 'fail', imports[0].lineno
    guard = fn.decorator_list[0]
    if (len(fn.decorator_list) == 1 and isinstance(guard, ast.Call) and len(guard.args) == 2
            and not guard.keywords and ast.unparse(guard.func) == 'unittest.skipUnless'
            and ast.unparse(guard.args[0]) == "importlib.util.find_spec('cryptography')"
            and any(ast.unparse(n) == 'import importlib.util' for n in tree.body if isinstance(n, ast.Import))):
        return 'pass', guard.lineno
    return 'hold', guard.lineno


def cleanup(tree):
    suite, = [n for n in tree.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == 'SUITE']
    code = ast.literal_eval(suite.value)
    if not isinstance(code, str) or '\n' not in code:
        raise ValueError('unknown suite')
    loop, = [n for n in ast.parse(code).body if isinstance(n, ast.For) and
             any(ast.unparse(stmt) == 'module = __import__(p.stem)' for stmt in n.body)]
    for node in ast.walk(loop):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == 'sys.path.pop':
            return 'fail', suite.lineno + node.lineno - 1
    statements = [ast.unparse(n) for n in loop.body]
    writes = [n for n in ast.walk(loop) if isinstance(n, ast.Name) and n.id == 'suite_dir'
              and isinstance(n.ctx, (ast.Store, ast.Del))]
    if (len(writes) == 1 and statements[:4] == ['p = Path(path)', 'suite_dir = str(p.parent.resolve())', 'sys.path.insert(0, suite_dir)',
                           'module = __import__(p.stem)'] and
            statements[-1] == 'sys.path[:] = [entry for entry in sys.path if entry is not suite_dir]'):
        return 'pass', suite.lineno + loop.body[-1].lineno - 1
    return 'hold', suite.lineno


def inspect(project, source):
    try:
        return {'ozma-sdk': delegation, 'ozagia': cleanup}[project](ast.parse(source))
    except (ValueError, SyntaxError, TypeError, RecursionError, LookupError):
        return 'hold', None


def review(root, project, revisions):
    root = git._repository_root(root)
    base, head = [git._resolve_commit(root, rev, 'revision') for rev in git.parse_range(revisions)]
    rule = RULES[project]
    path = rule['path']
    checks = []
    for commit in (base, head):
        entry = git._git_required(root, ['ls-tree', '-z', commit, '--', path])
        if not entry.startswith((b'100644 blob ', b'100755 blob ')):
            checks.append(dict(outcome='hold', score=0, line=None, blob=None))
            continue
        oid = entry.split(b'\t')[0].split()[-1].decode()
        size = int(git._git_required(root, ['cat-file', '-s', oid]))
        if size > 1_000_000:
            checks.append(dict(outcome='hold', score=0, line=None, blob=None))
            continue
        raw = git._git_required(root, ['cat-file', 'blob', oid])
        outcome, line = inspect(project, raw)
        checks.append(dict(outcome=outcome, score=2 if outcome != 'hold' else 0,
                           line=line, blob=sha256(raw).hexdigest()))
    return dict(schema='ozma.incident-review/1', project=project, base=base, head=head,
                criterion=rule.copy(), fingerprint=digest([project, rule['id'], path]),
                before=checks[0], after=checks[1], approval=None)


def calibrate(root, project):
    rule = RULES[project]
    packet = review(root, project, rule['bad'] + '..' + rule['good'])
    if (packet['before']['outcome'], packet['after']['outcome']) != ('fail', 'pass'):
        raise ValueError('historical calibration failed')
    return packet
