"""Turn a surviving comparison into a checked test using a host-owned interval policy."""
import ast
from dataclasses import dataclass
from hashlib import sha256

from ozagia.core.coverage_probe import change
from ozagia.core.regression_review import sandbox


@dataclass(frozen=True)
class Interval:
    fixture: str
    rows: str
    start: str
    end: str
    method: str
    clock: str
    success: str


def generate(text, policy, case):
    if not all(isinstance(s, str) and s.isidentifier() for s in vars(policy).values()):
        raise ValueError('invalid interval binding')
    tree = ast.parse(text)
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and
               any(ast.unparse(b)=='unittest.TestCase' for b in n.bases)]
    if len(classes)!=1 or not any(isinstance(n,ast.FunctionDef) and n.name==policy.fixture for n in tree.body):
        raise ValueError('missing fixture or ambiguous suite')
    methods = {n.name for n in classes[0].body if isinstance(n, ast.FunctionDef)}
    if policy.method not in methods or 'test_'+case in methods:
        raise ValueError('unavailable method or duplicate test')
    body = [f'document = {policy.fixture}()', f'row = document[{policy.rows!r}][0]']
    if case == 'empty_interval_is_invalid':
        body += [f'row[{policy.end!r}] = row[{policy.start!r}]', 'with self.assertRaises(ValueError):',
                 f'    self.{policy.method}(document)']
    elif case == 'interval_start_is_inclusive':
        body += [f'result = self.{policy.method}(document, {policy.clock}=row[{policy.start!r}])',
                 f'self.assertTrue(result[{policy.success!r}])']
    else:
        raise ValueError('unknown boundary')
    method = ast.parse('def test_'+case+'(self):\n'+'\n'.join('    '+line for line in body)).body[0]
    lines = text.splitlines(keepends=True)
    nl = '\r\n' if '\r\n' in text else '\n'
    lines.insert(classes[0].end_lineno, nl+''.join('    '+line+nl for line in ast.unparse(method).splitlines()))
    result = ''.join(lines)
    ast.parse(result)
    return result


def propose_boundary(files, record, policy, scratch, *, prior=None):
    probe = record['probe']
    source, test = probe['source'], probe['test']
    if record['outcome'] != 'survived' or sha256(files[test]).hexdigest()!=probe['test_sha256']:
        raise ValueError('expected a current surviving comparison')
    altered = change(files[source], probe)
    if sha256(altered).hexdigest()!=record['mutant_sha256']:
        raise ValueError('control changed')
    text = files[test].decode() if prior is None else prior
    inputs = {p:b for p,b in files.items() if p.startswith('tools/')}
    def pair(candidate):
        data = {**inputs, test:candidate.encode()}
        return sandbox(data,test,scratch), sandbox({**data,source:altered},test,scratch)
    baseline, control = pair(text)
    if baseline != control or baseline['failures'] or baseline['errors']:
        raise ValueError('control no longer survives')
    attempts = []
    for case in ('empty_interval_is_invalid','interval_start_is_inclusive'):
        try:
            candidate = generate(text, policy, case)
        except ValueError:
            continue
        original, changed = pair(candidate)
        attempts.append(dict(case=case,original=original,control=changed))
        if (original['count']==changed['count']==baseline['count']+1 and not original['errors']
                and not original['failures'] and not changed['errors'] and changed['failures']==1):
            return dict(status='review_required',file=test,base=probe['test_sha256'],attempts=attempts,
                        candidate=candidate,sha256=sha256(candidate.encode()).hexdigest(),
                        dispatch_authorized=False, approval=None)
    return dict(status='blocked',attempts=attempts,dispatch_authorized=False,approval=None)
