"""One disposable test repair for the mixed SDK Q04 receipt control."""
import difflib
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import diagnostic_suite, sdk_drift, storage_combined as combined
from ozagia.core.cursor_boundary import LIMITS, REV, SOURCE, V76
from ozagia.core.proposal_reconciliation import replay
from ozagia.core.storage_boundaries import CONTROLS
from ozagia.core.work_generation import digest

PARENT = '193fcecfde00853d972edac544bb147476b806a0d63be3c678d661e959f936fb'
KIND = 'storage-receipt-repair-v1'
CHECK = 'storage-receipt-check-v1'
FILE = 'conformance/suites/core/test_authority_boundaries.py'
PIN = '93c85b83f0b0ce5c51e66bfea280a174c15c8b1f8bce46706f56de307ec9b8d5'
OLD = "                    self.assertEqual(store.receipt(caller, 'request-1'), receipt)\n"
NEW = '''                    self.assertEqual(receipt, ('committed', '1'))
                    try:
                        observed = store.receipt(caller, 'request-1')
                    except Refused as exc:
                        if str(exc) != 'not_found':
                            raise
                        self.fail('committed receipt missing for the original caller')
                    self.assertEqual(observed, receipt)
'''
CASE = "test_authority_boundaries.AuthorityBoundaries.test_receipt (case='Q04-same-instance')"


def scope():
    return [REV, PIN, CONTROLS[48], digest(Path(__file__).read_text()), digest(diagnostic_suite.RUN)]


def source(graph):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if graph['snapshot_digest'] != V76 or member['revision'] != REV:
        raise ValueError('unreviewed receipt projection')
    root = Path(member['root'])
    raw = sdk_drift.delivery.original(root, 'cat-file', 'blob', REV + ':' + FILE)
    if sha256(raw).hexdigest() != PIN or raw.decode().count(OLD) != 1:
        raise ValueError('changed receipt test')
    return root, raw.decode()


def propose(graph, parent):
    combined.validate(parent)
    _, text = source(graph)
    candidate = text.replace(OLD, NEW)
    patch = ''.join(difflib.unified_diff(text.splitlines(True), candidate.splitlines(True), 'a/' + FILE, 'b/' + FILE))
    return dict(attempt=1, file=FILE, base=PIN, revision=REV, patch=patch,
                candidate=sha256(candidate.encode()).hexdigest(), **LIMITS)


def validate(parent, evidence):
    combined.validate(parent)
    control = parent['controls']['48']
    failures = [CASE, *control['failed_tests']]
    expected = dict(baseline=parent['candidate'], control=dict(control, failures=2, failed_tests=failures,
                                                               errors=[], details=[]),
                    scope='private Q04 test repair only', coverage_credit=False, **LIMITS)
    if digest(evidence) != digest(expected):
        raise ValueError('changed receipt repair evidence')


def verify(graph, parent, proposal, packages, state):
    root, text = source(graph)
    candidate = replay(text, proposal['patch'], FILE, True)
    if candidate != text.replace(OLD, NEW) or digest(proposal) != digest(propose(graph, parent)):
        raise ValueError('unexpected receipt repair')
    raw = sdk_drift.delivery.original(root, 'archive', REV, '--', *sdk_drift.NAMES)
    if sha256(raw).hexdigest() != sdk_drift.ARCHIVES[REV]:
        raise ValueError('changed SDK archive')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('unexpected SDK entry')
            archive.extractall(tmp, members=[m for m in archive if m.name != FILE], filter='data')
        with (tmp / FILE).open('x') as output:
            output.write(candidate)
        with (tmp / FILE).with_name(combined.MODULE + '.py').open('x') as output:
            output.write(parent['supplement'])
        mounts = {name: tmp / name for name in sdk_drift.NAMES}
        mounts['packages'] = packages
        modules = [*combined.MODULES, combined.MODULE]
        lines = (tmp / SOURCE).read_bytes().splitlines(True)
        lines[47] = lines[47].replace(b'not in', b'in')
        mutant = b''.join(lines)
        if sha256(mutant).hexdigest() != CONTROLS[48]:
            raise ValueError('changed receipt control')
        result = dict(baseline=diagnostic_suite.run_suite(mounts, modules, [], tmp),
                      control=diagnostic_suite.run_suite(mounts, modules, [], tmp, overlay=(SOURCE, mutant)),
                      scope='private Q04 test repair only', coverage_credit=False, **LIMITS)
    validate(parent, result)
    return result


def register(work, graph, mounts):
    if work.snapshot != V76 or PARENT not in work.results:
        return
    parent = work.results[PARENT]
    key = work.add('ozma-sdk', KIND, scope(), lambda: propose(graph, parent), parents=[PARENT])
    if key in work.results:
        work.add('ozma-sdk', CHECK, scope(),
                 lambda: verify(graph, parent, work.results[key], mounts['packages'], work.state),
                 parents=[PARENT, key], heavy=True)


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    parent = read(PARENT, combined.KIND)
    parents = {PARENT: parent['digest']}
    for kind in (KIND, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        if (row['scope']['project'] != 'ozma-sdk' or row['scope']['parents'] != parents
                or row['scope']['inputs'] != digest(scope())):
            raise ValueError('unbound receipt repair')
        if kind == KIND:
            if row['digest'] != digest(propose(graph, parent['result'])):
                raise ValueError('changed receipt patch')
            parents[key] = row['digest']
        else:
            validate(parent['result'], row['result'])
