"""Independent SDK lease patch application and SQLite contention checks."""
import difflib
from hashlib import sha256
import io
from pathlib import Path
import subprocess
import tarfile
import re
import tempfile

from ozagia.core import diagnostic_suite, sdk_delta, sdk_drift, sdk_expiry as expiry
from ozagia.core.proposal_reconciliation import replay
from ozagia.core.work_generation import digest
from ozagia.core.cursor_boundary import V76
from ozagia.core import storage_delivery

KIND = 'sdk-lease-lock-review-v1'
REPAIR = 'sdk-lease-lock-repair-v1'
CHECK = 'sdk-lease-lock-verification-v1'
PRIOR = 'bf48da8cd82fe02a0a41d322fc9751a150a525a1f7416e518be8eb1631e9afc6'
PRODUCT = '347fbb44bd921f0627b4fa8dfcc7c2ed3eee5864a4a93a25c1d2ab3519e3477d'
RESULT = 'cfda92fcb1f25de6229192d89bf08fc3410783f4b6ffde7127c3dd3e9251b69c'
PATCH = '4edfa2c1c4f069855ac4f2b187b3a6ec4c61b177bd5b73f6491d20cba9bf1aa6'

CASES = '''import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from ozma_sdk.delta_lease import Leases

class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'leases.db'
        self.manager = Leases(self.path, clock=lambda: 10)
        self.first = self.manager.acquire('one', 'owner', 5)

    def test_expiry_durable(self):
        with self.assertRaises(ValueError):
            Leases(self.path, clock=lambda: 15).check(self.first)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT scope FROM active_leases').fetchall(), [])
            self.assertEqual(db.execute('SELECT fence FROM lease_fences').fetchall(), [(1,)])

    def test_concurrent_takeover(self):
        current = []
        def clock():
            current.append(Leases(self.path, clock=lambda: 16).acquire('one', 'next', 10))
            return 16
        with self.assertRaises(ValueError):
            Leases(self.path, clock=clock).check(self.first)
        self.assertTrue(self.manager.check(current[0]))

    def test_concurrent_renewal(self):
        current = []
        def clock():
            current.append(self.manager.renew(self.first, 20))
            return 16
        with self.assertRaises(ValueError):
            Leases(self.path, clock=clock).check(self.first)
        self.assertTrue(self.manager.check(current[0]))

    def test_busy_expiry(self):
        class Fast(Leases):
            def _connect(self):
                db = super()._connect()
                db.execute('PRAGMA busy_timeout=1')
                return db
        reader = Fast(self.path, clock=lambda: 16)
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            self.assertTrue(self.manager.check(self.first))
            with self.assertRaisesRegex(ValueError, 'stale or expired'):
                reader.check(self.first)
'''

RETRY = '''
    def test_busy_retry(self):
        class Fast(Leases):
            def _connect(self):
                db = super()._connect()
                db.execute('PRAGMA busy_timeout=1')
                return db
        reader = Fast(self.path, clock=lambda: 16)
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaisesRegex(ValueError, 'retirement pending') as err:
                reader.check(self.first)
            self.assertIsInstance(err.exception.__cause__, sqlite3.OperationalError)
            self.assertEqual(writer.execute('SELECT fence FROM active_leases').fetchall(), [(1,)])
        with self.assertRaisesRegex(ValueError, 'stale or expired'):
            reader.check(self.first)
        with self.assertRaises(ValueError):
            self.manager.fenced(self.first, lambda _: self.fail('expired callback'))
'''

GUARD = '''            now = self.clock()
            if row is not None and row[0] <= now:
                # A read-side expiry check must not wait behind a fenced callback.
                db.execute('PRAGMA busy_timeout=0')
            try:
                self._require_active(db, lease, row, now)
            except sqlite3.OperationalError as exc:
                if (getattr(exc, 'sqlite_errorcode', -1) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                raise ValueError('lease is stale or expired; retirement pending') from exc
'''

REGRESSION = '''
    def test_expiry_check_during_writer_contention(self):
        import sqlite3
        from contextlib import closing

        lease = self.leases.acquire('scope', 'one', 10)
        self.now[0] = 110
        with closing(sqlite3.connect(self.leases.path)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaisesRegex(ValueError, 'retirement pending'):
                self.leases.check(lease)
        with self.assertRaisesRegex(ValueError, 'stale or expired'):
            self.leases.check(lease)
        self.now[0] = 101
        with self.assertRaises(ValueError):
            self.leases.check(lease)
'''


def repair(root, proposal):
    if digest(proposal) != expiry.PROPOSAL:
        raise ValueError('changed expiry input')
    name = expiry.SOURCE
    base = sdk_drift.delivery.original(root, 'cat-file', 'blob', sdk_delta.REV + ':' + name).decode()
    first = replay(base, proposal['patches'][name], name, True)
    call = '            self._require_active(db, lease, row, self.clock())\n            return True'
    if first.count(call) != 1:
        raise ValueError('ambiguous expiry check')
    changed = first.replace(call, GUARD + '            return True')
    patches = dict(proposal['patches'])
    patches[name] = ''.join(difflib.unified_diff(base.splitlines(True), changed.splitlines(True),
                                                'a/' + name, 'b/' + name))
    test = expiry.TEST
    original = sdk_drift.delivery.original(root, 'cat-file', 'blob', sdk_delta.REV + ':' + test).decode()
    expanded = replay(original, patches[test], test, True) + REGRESSION
    patches[test] = ''.join(difflib.unified_diff(original.splitlines(True), expanded.splitlines(True),
                                                'a/' + test, 'b/' + test))
    return dict(proposal, patches=patches, previous=expiry.PROPOSAL, attempt=2)


def run(root, state, proposal, packages, *, retry):
    if digest(proposal) != (PRODUCT if retry else expiry.PROPOSAL):
        raise ValueError('unreviewed SDK input')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        paths = ['conformance/suites/python/' + m + '.py' for m in sdk_delta.MODULES]
        raw = sdk_drift.delivery.original(root, 'archive', sdk_delta.REV, '--', 'python', sdk_delta.EXAMPLE, *paths)
        if sha256(raw).hexdigest() != sdk_delta.ARCHIVE:
            raise ValueError('changed SDK review archive')
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect SDK review input')
            archive.extractall(tmp, filter='data')
        patch = ''.join(proposal['patches'][k] for k in expiry.BASE).encode()
        subprocess.run(['git', 'apply', '--whitespace=error', '-'], input=patch, cwd=tmp, check=True,
                       env=dict(PATH='/usr/bin', GIT_CEILING_DIRECTORIES=str(state.resolve()),
                                GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1'), timeout=10)
        files = {k: sha256((tmp / k).read_bytes()).hexdigest() for k in expiry.BASE}
        core = tmp / 'conformance/suites/core'
        (tmp / 'conformance/suites/python').rename(core)
        (core / 'test_lease_lock.py').write_text(CASES + (RETRY if retry else ''))
        mounts = dict(python=tmp / 'python', conformance=tmp / 'conformance', packages=packages)
        locks = diagnostic_suite.run_suite(mounts, ['test_lease_lock'], [], tmp)
        delta = diagnostic_suite.run_suite(mounts, sdk_delta.MODULES, [], tmp,
                                           incident=(tmp / sdk_delta.EXAMPLE).read_bytes())
        return dict(patch=sha256(patch).hexdigest(), files=files, locks=locks, delta=delta, **expiry.LIMITS)


def checked(prior, product, result):
    if (digest(prior) != PRIOR or digest(product) != PRODUCT or digest(result) != RESULT
            or result['patch'] != PATCH):
        raise ValueError('changed SDK contention evidence')
    patch = ''.join(product['patches'][k] for k in expiry.BASE).encode()
    if sha256(patch).hexdigest() != PATCH:
        raise ValueError('changed SDK patch')
    return patch


def scope():
    return [expiry.scope(), digest(Path(__file__).read_text())]


def summary(key):
    return dict(record=key, file='lease-' + key + '.patch', patch=PATCH, revision=sdk_delta.REV,
                status='awaiting_independent_review', delta_tests=23, contention_checks=5,
                limitation='Busy expiry rejects access but retirement requires a successful write.', **expiry.LIMITS)


def current(state, queue):
    from ozagia.core.renewal_review import _read
    if 'lease_review' not in queue:
        return True
    try:
        link = queue['lease_review']
        key = link['record']
        if (queue['snapshot'] != V76 or not re.fullmatch('[a-f0-9]{64}', key)
                or digest(link) != digest(summary(key))):
            return False
        patch = _read(state, link['file'])
        storage_delivery.verify_patch(state / link['file'], patch)
        return sha256(patch).hexdigest() == PATCH
    except (KeyError, TypeError, OSError, ValueError):
        return False


def register(work, stages, member, packages):
    if work.snapshot != V76:
        return
    keys = []
    for kind in (expiry.KIND, expiry.CHECK):
        found = [k for k, v in work.records.items() if v['kind'] == kind and k in work.results]
        if not found:
            return
        key, = found
        keys.append(key)
    original, witness = (work.results[k] for k in keys)
    expiry.validate(original, witness)
    root = Path(member['root'])
    prior = work.add('ozma-sdk', KIND, scope(), lambda: run(root, work.state, original, packages, retry=False),
                     parents=keys, heavy=True)
    if prior not in work.results:
        return
    if digest(work.results[prior]) != PRIOR:
        raise ValueError('unexpected lease review; manual investigation required')
    product = work.add('ozma-sdk', REPAIR, scope(), lambda: repair(root, original), parents=[*keys, prior])
    if product not in work.results:
        return

    def verify():
        result = run(root, work.state, work.results[product], packages, retry=True)
        patch = checked(work.results[prior], work.results[product], result)
        storage_delivery.export(work.state / summary(check)['file'], patch)
        return result

    check = work.add('ozma-sdk', CHECK, scope(), verify, parents=[*keys, prior, product], heavy=True)
    if check in work.results:
        stages['lease_review'] = summary(check)


def audit(state, jobs, impl, queue, read):
    if queue['snapshot'] != V76:
        return
    parents = {}
    results = []
    for kind in (expiry.KIND, expiry.CHECK, KIND, REPAIR, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        if kind in (KIND, REPAIR, CHECK):
            binding = dict(project='ozma-sdk', kind=kind, snapshot=V76, inputs=digest(scope()), parents=parents)
            if not (digest(binding) == key == digest(row['scope']) and digest(row['result']) == row['digest']):
                raise ValueError('detached SDK contention record')
            results.append(row['result'])
        parents[key] = row['digest']
    patch = checked(*results)
    expected = summary(key)
    if any(digest(v.get('lease_review')) != digest(expected) for v in (impl, queue)):
        raise ValueError('changed SDK contention review')
    storage_delivery.verify_patch(state / expected['file'], patch)
