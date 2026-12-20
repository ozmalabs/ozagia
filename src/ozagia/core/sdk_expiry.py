"""Propose and test retirement of an observed expired SDK lease in isolation."""
import difflib
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import diagnostic_suite, sdk_delta, sdk_drift
from ozagia.core.proposal_reconciliation import replay
from ozagia.core.work_generation import digest

SOURCE = 'python/ozma_sdk/delta_lease.py'
TEST = 'conformance/suites/python/test_delta_lease.py'
BASE = {SOURCE: '10968203b28ec85332f67e2e84782fa0a3fb2eb3c2f4572fa2c43ee6a6b4a120',
        TEST: '204a31241be45e9971062fe13695b6494ac4b6e9774a979817421ed9a009cd72'}
KIND = 'sdk-lease-expiry-proposal-v1'
CHECK = 'sdk-lease-expiry-check-v1'
PROPOSAL = 'be17568ab375fd4acd5c34c40cb8777adc7bda9d58b2ed4948a0385a19be0247'
EVIDENCE = '186bd8a9f0526fd10a8b0ab975159b490f15d4e33a050e91c395b5014c2342b2'
LIMITS = dict(applied=False, acceptance=None, publication_authorized=False, dispatch_authorized=False,
              approval=None, live_handover=False)

TESTS = '''
    def assert_retired(self, operation):
        lease = self.leases.acquire('primary', 'owner', 10)
        other = self.leases.acquire('secondary', 'owner', 50)
        effects = []
        self.now[0] = 110
        with self.assertRaisesRegex(ValueError, 'stale or expired'):
            operation(lease, effects)
        self.now[0] = 101
        reopened = Leases(self.leases.path, clock=lambda: self.now[0])
        with self.assertRaisesRegex(ValueError, 'stale or expired'):
            reopened.fenced(lease, effects.append)
        self.assertEqual(effects, [])
        with self.assertRaises(ValueError):
            reopened.renew(lease, 20)
        successor = reopened.acquire('primary', 'next', 20)
        self.assertGreater(successor.fence, lease.fence)
        with self.assertRaises(ValueError):
            reopened.release(lease)
        self.assertTrue(reopened.check(successor))
        self.assertTrue(reopened.check(other))

    def test_expired_check_survives_clock_rollback(self):
        self.assert_retired(lambda lease, effects: self.leases.check(lease))

    def test_expired_renew_survives_clock_rollback(self):
        self.assert_retired(lambda lease, effects: self.leases.renew(lease, 20))

    def test_expired_release_survives_clock_rollback(self):
        self.assert_retired(lambda lease, effects: self.leases.release(lease))

    def test_expired_callback_survives_clock_rollback(self):
        self.assert_retired(lambda lease, effects: self.leases.fenced(lease, effects.append))
'''

HELPER = '''    @staticmethod
    def _require_active(db, lease, row, now):
        if row is None:
            raise ValueError('lease is stale or expired')
        if row[0] <= now:
            # Expiry is final, even if a later clock reading moves backwards.
            # A concurrent renewal or takeover may have followed a read-only check.
            db.execute(
                """DELETE FROM active_leases
                WHERE scope=? AND owner=? AND fence=? AND token=? AND expires_ns=?""",
                (lease.scope, lease.owner, lease.fence, lease.token, row[0]),
            )
            db.commit()
            raise ValueError('lease is stale or expired')

'''


def propose(root):
    patches = {}
    for name, pin in BASE.items():
        raw = sdk_drift.delivery.original(root, 'cat-file', 'blob', sdk_delta.REV + ':' + name)
        if sha256(raw).hexdigest() != pin:
            raise ValueError('changed lease input')
        source = raw.decode()
        if name == TEST:
            candidate = source + TESTS
        else:
            candidate = source.replace('    def _update(', HELPER + '    def _update(')
            for clock in ('now', 'self.clock()'):
                original = f"            if row is None or row[0] <= {clock}:\n                raise ValueError('lease is stale or expired')"
                candidate = candidate.replace(original, f'            self._require_active(db, lease, row, {clock})')
        patches[name] = ''.join(difflib.unified_diff(source.splitlines(True), candidate.splitlines(True),
                                                     'a/' + name, 'b/' + name))
    return dict(revision=sdk_delta.REV, base=BASE, patches=patches, attempt=1, **LIMITS)


def verify(root, state, packages, proposal):
    if digest(proposal) != digest(propose(root)):
        raise ValueError('changed lease proposal')
    paths = ['conformance/suites/python/' + m + '.py' for m in sdk_delta.MODULES]
    raw = sdk_drift.delivery.original(root, 'archive', sdk_delta.REV, '--', 'python', sdk_delta.EXAMPLE, *paths)
    if sha256(raw).hexdigest() != sdk_delta.ARCHIVE:
        raise ValueError('unreviewed lease archive')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect lease input')
            archive.extractall(tmp, filter='data')
        products = {n: replay((tmp / n).read_text(), p, n, True) for n, p in proposal['patches'].items()}
        (tmp / TEST).write_text(products[TEST])
        (tmp / 'conformance/suites/python').rename(tmp / 'conformance/suites/core')
        mounts = dict(python=tmp / 'python', conformance=tmp / 'conformance', packages=packages)
        example = (tmp / sdk_delta.EXAMPLE).read_bytes()
        before = diagnostic_suite.run_suite(mounts, sdk_delta.MODULES, [], tmp, incident=example)
        (tmp / SOURCE).write_text(products[SOURCE])
        after = diagnostic_suite.run_suite(mounts, sdk_delta.MODULES, [], tmp, incident=example)
    result = dict(before=before, after=after, files={n: sha256(v.encode()).hexdigest() for n, v in products.items()},
                  proposal=digest(proposal), **LIMITS)
    validate(proposal, result)
    return result


def validate(proposal, result):
    if digest(proposal) != PROPOSAL or digest(result) != EVIDENCE:
        raise ValueError('changed SDK lease proposal or evidence')


def scope():
    return [sdk_delta.scope(), BASE, digest(Path(__file__).read_text())]


def register(work, member, packages):
    if work.snapshot != sdk_delta.sdk_successor.V76:
        return
    parents = [k for k, job in work.records.items() if job['kind'] == sdk_delta.KIND and k in work.results]
    if not parents:
        return
    parent, = parents
    sdk_delta.validate(work.results[parent])
    root = Path(member['root'])
    key = work.add('ozma-sdk', KIND, scope(), lambda: propose(root), parents=[parent])
    if key in work.results:
        work.add('ozma-sdk', CHECK, scope(), lambda: verify(root, work.state, packages, work.results[key]),
                 parents=[parent, key], heavy=True)


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != sdk_delta.sdk_successor.V76:
        return
    parent, = [k for k, job in jobs.items() if job['kind'] == sdk_delta.KIND]
    parents = {parent: read(parent, sdk_delta.KIND)['digest']}
    results = []
    for kind in (KIND, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        binding = dict(project='ozma-sdk', kind=kind, snapshot=graph['snapshot_digest'],
                       inputs=digest(scope()), parents=parents)
        if not (digest(binding) == key == digest(row['scope']) and digest(row['result']) == row['digest']):
            raise ValueError('detached SDK lease observation')
        parents[key] = row['digest']
        results.append(row['result'])
    validate(*results)
