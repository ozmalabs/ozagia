"""Bounded mutation checks for Python unittest suites in a host-approved inventory."""
import ast
from hashlib import sha256

from ozagia.core.regression_review import sandbox


REVERSE = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
           ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In}


def probes(plan, index, limit=6):
    if not plan['evidence'] or 'ambiguous suite' in plan['gaps']:
        return []
    test = plan['evidence'][0]['path']
    if not test.startswith('conformance/suites/core/test_'):
        return []
    modules = set(index[test]['imports'].values())
    modules.update(n.module for n in index[test]['tree'].body if isinstance(n, ast.ImportFrom))
    candidates = []
    for module in sorted(m for m in modules if m):
        source = f'tools/{module}.py'
        if source not in index:
            continue
        for fn in ast.walk(index[source]['tree']):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for stmt in ast.walk(fn):
                if not isinstance(stmt, ast.If) or not isinstance(stmt.test, ast.Compare):
                    continue
                node = stmt.test
                if len(node.ops)!=1 or type(node.ops[0]) not in REVERSE or node.end_lineno!=node.lineno:
                    continue
                op = type(node.ops[0])
                candidates.append(dict(source=source, function=fn.name, line=node.lineno,
                    column=node.col_offset, operator=op.__name__, alternative=REVERSE[op].__name__,
                    source_sha256=index[source]['digest'], test=test, test_sha256=index[test]['digest']))
    candidates.sort(key=lambda x: (x['operator'] not in ('Lt','Gt','LtE','GtE'), x['source'], x['line']))
    return candidates[:limit]


def change(raw, probe):
    if sha256(raw).hexdigest() != probe['source_sha256']:
        raise ValueError('stale source')
    tree = ast.parse(raw)
    matches = [n for n in ast.walk(tree) if isinstance(n, ast.Compare)
               and (n.lineno,n.col_offset)==(probe['line'],probe['column'])]
    if len(matches)!=1 or type(matches[0].ops[0]).__name__ != probe['operator']:
        raise ValueError('unbound comparison')
    node = matches[0]
    node.ops[0] = REVERSE[type(node.ops[0])]()
    lines = raw.splitlines(keepends=True)
    line = lines[node.lineno-1]
    lines[node.lineno-1] = line[:node.col_offset]+ast.unparse(node).encode()+line[node.end_col_offset:]
    data = b''.join(lines)
    if ast.dump(ast.parse(data)) != ast.dump(tree):
        raise ValueError('unexpected syntax change')
    return data


def measure(files, probe, scratch):
    source, test = probe['source'], probe['test']
    if sha256(files[test]).hexdigest()!=probe['test_sha256']:
        raise ValueError('stale suite')
    inputs = {p:b for p,b in files.items() if p==test or p.startswith('tools/')}
    altered = change(files[source], probe)
    baseline = sandbox(inputs, test, scratch)
    if baseline['errors'] or baseline['failures']:
        raise ValueError('baseline unavailable')
    control = sandbox({**inputs, source:altered}, test, scratch)
    if control['count'] != baseline['count']:
        raise ValueError('changed test count')
    outcome = 'survived' if control==baseline else 'detected'
    return dict(probe=probe, baseline=baseline, control=control, outcome=outcome,
                mutant_sha256=sha256(altered).hexdigest(), approval=None, dispatch_authorized=False)
