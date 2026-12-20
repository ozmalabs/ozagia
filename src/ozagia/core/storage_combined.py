"""Run storage proposals with the pinned consumer suites in a disposable SDK archive."""
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import cursor_boundary as cursor, diagnostic_suite, sdk_drift, storage_boundaries as storage
from ozagia.core.work_generation import digest

KIND = 'storage-consumer-comparison-v1'
MODULES = ['test_authority_boundaries', 'test_ozmafs', 'test_storage_query']
MODULE = 'test_storage_supplement'
BASELINE = '4e3c36dd8a3a8f3d88c97d6195d2c81a8c2d7e06998c5b96a7d97e792fd3fbd4'
PARENTS = {
    cursor.KIND: '5fd145829b991c7f170fe24f1bbaec80a969b3a4407bc680779f2453efb04fa2',
    cursor.CHECK: '20c53d894519eeade63797ae76189c0dd059cdfd07aa991db23d30fafa33bf40',
    storage.KIND: 'e9f907eb66f1acc50c054f02ca4a5850bdc20801a034affc83cdac7b0453ab07',
    storage.CHECK: 'f4e7eb34ddbc5d9dd80b18b85d90b3edd7b66dcf52866cffd83fbaa586b38775',
}
SUPPLEMENT = '''from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class StorageSupplement(unittest.TestCase):
    def setUp(self):
        self.store = Collection(lambda *_: True, lambda _: 1)

    def seed(self):
        self.assertEqual(self.store.commit('a', 'id', 'item', None, b'x'), ('committed', '1'))

    def test_terminal_cursor(self):
        self.assertEqual(self.store.page('a', None), ((), None))
        self.seed()
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))

    def test_final_page(self):
        self.seed()
        self.store.commit('a', 'two', 'next', None, b'y')
        rows, cursor = self.store.page('a', None)
        self.assertEqual(rows, (('item', '1'),))
        self.assertIsNotNone(cursor)
        self.assertEqual(self.store.page('a', None, cursor=cursor), ((('next', '2'),), None))

    def test_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', None, b'y')

    def test_stale(self):
        self.assertEqual(self.store.commit('a', 'id', 'item', 'old', b'x'), ('stale_revision', None))

    def test_receipt(self):
        self.seed()
        try:
            result = self.store.receipt('a', 'id')
        except Refused as exc:
            self.assertNotEqual(str(exc), 'not_found')
            raise
        self.assertEqual(result, ('committed', '1'))

    def test_unavailable(self):
        with self.assertRaisesRegex(Refused, '^unavailable$'):
            self.store.open('a', 'item', revision='absent')

    def test_caller(self):
        self.seed()
        try:
            handle, _ = self.store.open('a', 'item')
        except Refused as exc:
            self.assertNotEqual(str(exc), 'unavailable')
            raise
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.read('b', handle)
'''


def scope():
    return [cursor.REV, sdk_drift.ARCHIVES[cursor.REV], digest(Path(__file__).read_text()),
            digest(diagnostic_suite.RUN)]


def compare(graph, packages, state):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if member['revision'] != cursor.REV or graph['snapshot_digest'] != cursor.V76:
        raise ValueError('unreviewed storage comparison')
    raw = sdk_drift.delivery.original(Path(member['root']), 'archive', cursor.REV, '--', *sdk_drift.NAMES)
    if sha256(raw).hexdigest() != sdk_drift.ARCHIVES[cursor.REV]:
        raise ValueError('changed SDK archive')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('unexpected SDK entry')
            archive.extractall(tmp, filter='data')
        mounts = {name: tmp / name for name in sdk_drift.NAMES}
        mounts['packages'] = packages
        baseline = diagnostic_suite.run_suite(mounts, MODULES, [], tmp)
        with (tmp / 'conformance/suites/core' / (MODULE + '.py')).open('x') as output:
            output.write(SUPPLEMENT)
        modules = [*MODULES, MODULE]
        candidate = diagnostic_suite.run_suite(mounts, modules, [], tmp)
        source = (tmp / cursor.SOURCE).read_bytes()
        controls = {}
        for n, pin in {**storage.CONTROLS, 84: cursor.CONTROL}.items():
            if n == 29:
                continue
            lines = source.splitlines(True)
            lines[n - 1] = lines[n - 1].replace(b'!=', b'==').replace(b'not in', b'in').replace(b'> 1:', b'>= 1:')
            changed = b''.join(lines)
            if sha256(changed).hexdigest() != pin:
                raise ValueError('changed SDK comparison control')
            controls[str(n)] = diagnostic_suite.run_suite(mounts, modules, [], tmp, overlay=(cursor.SOURCE, changed))
    return dict(baseline=baseline, candidate=candidate, controls=controls, excluded=[29],
                supplement=SUPPLEMENT, coverage_credit=False, **cursor.LIMITS)


def validate(result):
    base = result['baseline']
    if digest(base) != BASELINE:
        raise ValueError('changed consumer inventory')
    prefix = MODULE + '.StorageSupplement.test_'
    names = 'caller conflict final_page receipt stale terminal_cursor unavailable'.split()
    tests = [*base['tests'], *(prefix + name for name in names)]
    candidate = dict(base, count=len(tests), tests=tests)
    controls = {}
    for line, failures in {'31': ['conflict'], '34': names[:-1], '48': ['receipt'],
                           '57': ['caller', 'unavailable'], '65': ['caller'],
                           '84': ['final_page', 'terminal_cursor']}.items():
        controls[line] = dict(candidate, failures=len(failures), failed_tests=[prefix + n for n in failures])
    error = "test_authority_boundaries.AuthorityBoundaries.test_receipt (case='Q04-same-instance')"
    controls['48'].update(errors=[error], details=[dict(test=error, stage='test', exception='Refused',
        frames=[['conformance/suites/core/test_authority_boundaries.py', 52], [cursor.SOURCE, 49]])])
    expected = dict(baseline=base, candidate=candidate, controls=controls, excluded=[29],
                    supplement=SUPPLEMENT, coverage_credit=False, **cursor.LIMITS)
    if digest(result) != digest(expected):
        raise ValueError('changed combined storage evidence')


def register(work, graph, mounts):
    if work.snapshot != cursor.V76 or not all(k in work.results for k in PARENTS.values()):
        return

    def run():
        result = compare(graph, mounts['packages'], work.state)
        validate(result)
        return result

    work.add('ozma-sdk', KIND, scope(), run, heavy=True, parents=list(PARENTS.values()))


def audit(snapshot, jobs, read):
    if snapshot != cursor.V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    parents = {k: read(k, kind)['digest'] for kind, k in PARENTS.items()}
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['parents'] != parents
            or row['scope']['inputs'] != digest(scope())):
        raise ValueError('unbound storage supplement')
    validate(row['result'])
