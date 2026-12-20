"""A single test-only repair for expected-success calls in the storage owner suite."""
import difflib
from hashlib import sha256
from pathlib import Path
import tempfile

from ozagia.core import diagnostic_suite, sdk_drift, storage_owner as owner
from ozagia.core.cursor_boundary import CONTROL, LIMITS, SOURCE, V76
from ozagia.core.proposal_reconciliation import replay
from ozagia.core.selection_history import OWNER_SHA, OWNER_TEST
from ozagia.core.storage_boundaries import CONTROLS
from ozagia.core.work_generation import digest

PARENT = '35858605e92fac9600409bdbbe25235b1c34e4decb940676ab9faca6ad6b4aee'
KIND = 'storage-owner-repair-v1'
CHECK = 'storage-owner-repair-check-v1'
HELPER = '''    def expect_success(self, reason, operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Refused as exc:
            if str(exc) != reason:
                raise
            self.fail(f'{operation.__name__} unexpectedly refused: {reason}')

'''
CALLS = {22: ('open', 'unavailable'), 25: ('read', 'denied'), 34: ('commit', 'conflict'),
         39: ('receipt', 'not_found'), 85: ('commit', 'conflict')}


def scope():
    return [OWNER_SHA, owner.PIN, digest(Path(__file__).read_text()), digest(diagnostic_suite.RUN)]


def propose(graph, results):
    root, _ = owner.delivery.repair.source(graph)
    raw = sdk_drift.delivery.original(root, 'cat-file', 'blob', owner.REV + ':' + OWNER_TEST)
    if sha256(raw).hexdigest() != OWNER_SHA or results[PARENT]['patch'] != owner.PIN:
        raise ValueError('changed storage owner source')
    before = raw.decode().splitlines(True)
    lines = before.copy()
    for line, (method, reason) in CALLS.items():
        target = f'self.store.{method}('
        if lines[line - 1].count(target) != 1:
            raise ValueError('ambiguous owner repair')
        lines[line - 1] = lines[line - 1].replace(target, f"self.expect_success('{reason}', self.store.{method}, ")
    lines.insert(20, HELPER)
    candidate = ''.join(lines)
    patch = ''.join(difflib.unified_diff(before, candidate.splitlines(True), 'a/' + OWNER_TEST, 'b/' + OWNER_TEST))
    return dict(file=OWNER_TEST, base=OWNER_SHA, candidate=sha256(candidate.encode()).hexdigest(),
                attempt=1, patch=patch, **LIMITS)


def validate(parent, proposal, evidence):
    expected = {}
    for rev in owner.REVISIONS:
        prior = parent['comparisons'][rev]
        controls = {}
        for line, row in prior['controls'].items():
            # The two receipt subtests finish before their enclosing test fails.
            failures = sorted([*row['failed_tests'], *row['errors']])
            if line == '48':
                failures = [row['failed_tests'][0], *row['errors'], *row['failed_tests'][1:]]
            controls[line] = dict(row, failed_tests=failures, failures=len(failures), errors=[], details=[])
        expected[rev] = dict(baseline=prior['expanded'], controls=controls)
    if digest(evidence) != digest(dict(comparisons=expected, candidate=proposal['candidate'], excluded=[29],
                                       scope='private storage owner tests only', coverage_credit=False, **LIMITS)):
        raise ValueError('changed storage owner repair evidence')


def verify(state, graph, results, proposal, packages):
    if digest(proposal) != digest(propose(graph, results)):
        raise ValueError('changed owner proposal')
    root, patch, files = owner.inputs(state, graph, results)
    comparisons = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        sdk_drift.project(root, tmp)
        for rev in owner.REVISIONS:
            tree = tmp / rev
            path = tree / OWNER_TEST
            if sha256(path.read_bytes()).hexdigest() != OWNER_SHA:
                raise ValueError('changed owner suite')
            repaired = replay(path.read_text(), proposal['patch'], OWNER_TEST, True)
            if sha256(repaired.encode()).hexdigest() != proposal['candidate']:
                raise ValueError('changed owner product')
            path.write_text(repaired)
            repair = owner.delivery.repair
            test = tree / repair.FILE
            test.write_text(replay(test.read_text(), results[owner.delivery.PARENTS[repair.KIND]]['patch'],
                                   repair.FILE, True))
            with (tree / owner.delivery.EXTRA).open('x') as out:
                out.write(results[repair.PARENT]['supplement'])
            if sha256(patch).hexdigest() != owner.PIN or any(
                    sha256((tree / name).read_bytes()).hexdigest() != pin for name, pin in files.items()):
                raise ValueError('changed consumer patch')
            mounts = {name: tree / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            modules = [*owner.MODULES, owner.delivery.combined.MODULE]
            baseline = diagnostic_suite.run_suite(mounts, modules, [], tmp)
            controls = {}
            for line, pin in {**CONTROLS, 84: CONTROL}.items():
                if line == 29:
                    continue
                lines = (tree / SOURCE).read_bytes().splitlines(True)
                lines[line - 1] = lines[line - 1].replace(b'!=', b'==').replace(b'not in', b'in').replace(b'> 1:', b'>= 1:')
                raw = b''.join(lines)
                if sha256(raw).hexdigest() != pin:
                    raise ValueError('changed owner control')
                controls[str(line)] = diagnostic_suite.run_suite(mounts, modules, [], tmp, overlay=(SOURCE, raw))
            comparisons[rev] = dict(baseline=baseline, controls=controls)
    result = dict(comparisons=comparisons, candidate=proposal['candidate'], excluded=[29],
                  scope='private storage owner tests only', coverage_credit=False, **LIMITS)
    validate(results[PARENT], proposal, result)
    return result


def register(work, graph, mounts):
    if work.snapshot != V76 or PARENT not in work.results:
        return
    parents = [PARENT, owner.PATCH, *owner.delivery.PARENTS.values()]
    key = work.add('ozma-sdk', KIND, scope(), lambda: propose(graph, work.results), parents=parents)
    if key in work.results:
        work.add('ozma-sdk', CHECK, scope(),
                 lambda: verify(work.state, graph, work.results, work.results[key], mounts['packages']),
                 parents=[*parents, key], heavy=True)


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    refs = {**owner.delivery.PARENTS, owner.KIND: PARENT, owner.delivery.KIND: owner.PATCH}
    rows = {key: read(key, kind) for kind, key in refs.items()}
    results = {k: v['result'] for k, v in rows.items()}
    proposal = propose(graph, results)
    for kind in (KIND, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
                or row['scope']['parents'] != {k: v['digest'] for k, v in rows.items()}):
            raise ValueError('unbound owner repair')
        if kind == KIND:
            if row['digest'] != digest(proposal):
                raise ValueError('changed owner repair')
            rows[key] = row
        else:
            validate(results[PARENT], proposal, row['result'])
