"""Propose a bounded repair for simultaneous pages in the SDK reference model."""
from hashlib import sha256
from pathlib import Path
import tempfile

from ozagia.core import diagnostic_suite, supervised
from ozagia.core.migration_delivery import original
from .local_authority import require
from .storage_isolation import MODEL, MODULE, TARGET, CURSOR_BLOB

REVISION = '7397bc64bef9321492d5c49f4bfadf282f29450d'
CONTRACT = 'spec/contracts/item-catalog-draft-1.json'
FILES = {MODEL: '45f537d5753855a76198470f05794911d537db40', TARGET: CURSOR_BLOB,
         CONTRACT: '6231de293ed2abd59595e31b76644294861037f0'}
TEST = MODULE + '.StorageSupplement.test_simultaneous_collection_cursors'
CASE = '''
    def test_simultaneous_collection_cursors(self):
        stores = [Collection(lambda *_: True, lambda _: 1) for _ in range(2)]
        cursors = []
        for prefix, store in zip(('left', 'right'), stores):
            store.commit('a', 'one', prefix + '1', None, b'x')
            store.commit('a', 'two', prefix + '2', None, b'y')
            rows, cursor = store.page('a', 'text/plain')
            self.assertEqual(rows, ((prefix + '1', '1'),))
            self.assertIsNotNone(cursor)
            cursors.append(cursor)
        for index, store in enumerate(stores):
            with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
                store.page('a', 'text/plain', cursor=cursors[1 - index])
        for prefix, store, cursor in zip(('left', 'right'), stores, cursors):
            self.assertIsInstance(cursor, str)
            self.assertTrue(cursor)
            self.assertEqual(store.page('a', 'text/plain', cursor=cursor),
                             (((prefix + '2', '2'),), None))
'''


def repair(text, failures):
    anchor = 'next_cursor = len(self.cursors) + 1'
    require(failures == (TEST,) and text.count(anchor) == text.count('class Refused(') == 1)
    return text.replace('class Refused(', 'from uuid import uuid4\n\n\nclass Refused(').replace(
        anchor, 'next_cursor = uuid4().hex')


def propose(root, scratch, guard):
    guard()
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        folder = Path(tmp)
        for name, blob in FILES.items():
            require(original(root, 'ls-tree', REVISION, '--', name) ==
                    f'100644 blob {blob}\t{name}\n'.encode())
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original(root, 'cat-file', 'blob', blob))
        mounts = {k: folder / k for k in ('tools', 'conformance')}
        model = (folder / MODEL).read_bytes()
        suite = (folder / TARGET).read_bytes()
        base = sha256(model).hexdigest()
        guard()
        parent = diagnostic_suite.run_suite(mounts, [MODULE], [], folder)
        require(parent['count'] == 25 and not parent['errors'] and not parent['failures'])
        (folder / TARGET).write_bytes(suite + CASE.encode())

        def check(raw):
            guard()
            result = diagnostic_suite.run_suite(mounts, [MODULE], [], folder, overlay=(MODEL, raw))
            guard()
            require(result['count'] == 26 and not result['errors'] and not result['excluded']
                    and sorted(result['tests']) == sorted([*parent['tests'], TEST])
                    and result['failures'] == len(result['failed_tests']))
            return result['failed_tests']

        packet = dict(task=dict(id='catalog-simultaneous-pages'), snapshot=original(
            root, 'rev-parse', REVISION + '^{tree}').decode().strip(), revision=REVISION)
        report, text = supervised.propose(folder, MODEL, base, packet, check, [('opaque cursor', repair)])
        require(report['baseline'] == [TEST] and report['status'] == 'review_required')
        require(check(model) == [TEST] and check(text.encode()) == [])
        return dict(report, test=TEST, test_base=sha256(suite).hexdigest(), addition=CASE,
                    inventory=sorted([*parent['tests'], TEST]), contract=FILES[CONTRACT],
                    rollback_detected=True, applied=False, acceptance=None), text


RECEIPTS = ['test_receipt_recovery.ReceiptRecovery.test_handle_belongs_to_original_instance',
            'test_receipt_recovery.ReceiptRecovery.test_lost_reply_and_retry']


def rollback(root, revision, current, storage):
    """Check the merged model against the prior model using the same new suite."""
    require(revision == current() == storage['revision'] and storage['status'] == 'passed')
    require(storage['tests'][:2] == RECEIPTS and storage['controls']['32'] == RECEIPTS)
    binding = original(root, 'show', '-s', '--format=%P %T', revision).decode().split()
    from . import stream_ci, span_revision, scene_revision
    if revision==scene_revision.TIP:
        scene_revision.verify(original,root,[revision,*binding])
    elif revision==span_revision.MERGED:
        span_revision.verify(original,root,[revision,*binding])
    elif [revision, *binding] in ([stream_ci.MERGED, stream_ci.BASE, stream_ci.TREE],
                                [stream_ci.QUERY_MERGED, stream_ci.MERGED, stream_ci.QUERY_TREE],
               [stream_ci.JSON_MERGED, stream_ci.QUERY_MERGED, stream_ci.JSON_TREE]):
        require(original(root, 'diff', '--name-only', '--no-renames', '-z', binding[0], revision) ==
                b'typescript/src/web-service.ts\0typescript/test/web-service.test.ts\0')
    elif (binding == ['1052cb7241d7934eb8a0612f1c85417f9ffd4aac', 'babe157d2958a1555ec1cec58bd30b0c57b5ee73']
            or [revision, *binding] == ['1b2a03ff7bb1cbb579761e2cf21c21a42157cf26',
                                       'c0c8636cd927a49347de0bc691f25a369d14a201',
                                       'a76a4ac44c07f49d8744c309706c71b333cb05b5']):
        require(original(root, 'diff', '--name-only', '--no-renames', '-z', binding[0], revision) ==
                b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/ozagia.rs\0')
    elif binding == ['cd8ac6cdf83321c35fdd50e0b4814a4b1fc162cb', '5c10fa3d7f38001853c041c062e4e96e55074894']:
        require(original(root, 'diff', '--name-only', '--no-renames', '-z', binding[0], revision) ==
                b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/hosts.rs\0')
    else:
        require(binding == [REVISION, '950e79acc57d979088fa4bf911345a8444faf472'])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name in (MODEL, TARGET):
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original(root, 'show', revision + ':' + name))
        mounts = {key: folder / key for key in ('tools', 'conformance')}
        prior = original(root, 'show', REVISION + ':' + MODEL)
        for expected, overlay in (([TEST], (MODEL, prior)), ([], None)):
            require(current() == revision)
            row = diagnostic_suite.run_suite(mounts, [MODULE], [], folder, overlay=overlay)
            require(row['tests'] == storage['tests'][2:] and row['count'] == 26
                    and not row['errors'] and not row['excluded'] and row['failed_tests'] == expected
                    and row['failures'] == len(expected))
        require(current() == revision)
        return dict(status='matched', revision=revision, rollback=[TEST], passed=26,
                    approval=None, acceptance=None, dispatch_authorized=False)


def check_transitions(rows, current, proofs):
    from .local_sdk_workers import SCOPE, ROLES, digest
    require(current == [('review', 1, None), ('writer', 2, None)] and len(rows) == 6 and len(proofs) == 3)
    for i, (role, generation) in enumerate([('writer', 1), ('review', 1), ('writer', 2)]):
        start, end = rows[2*i:2*i+2]
        receipt = start['result']
        proof = proofs[i]
        require(start['action'] == 'acquire' and end['action'] == 'release'
                and start['role'] == end['role'] == receipt['role'] == role
                and start['agent'] == end['agent'] == proof['agent'] == receipt['holder']['agent'] == 'mock.' + role
                and receipt['scope'] == SCOPE and receipt['operations'] == [ROLES[role]]
                and receipt['generation'] == proof['generation'] == generation and receipt['revision'] == 1
                and end['result'] == dict(action='release', id=receipt['id'], revision=1)
                and proof['provider'] == 'local-mock' and proof['receipt'] == digest(receipt)
                and proof['dispatch_authorized'] is False and proof['acceptance'] is None)
    require(rows[0]['result']['epoch'] == rows[2]['result']['epoch'])
    require(len({row['result']['id'] for row in rows[::2]}) == 3)


def reconcile(root, folder, manifest, pin, evidence_pin, controls, lock):
    """Wait for a paired integration, then compare a completed local repair read-only."""
    from contextlib import closing
    import os
    import sqlite3
    from ozagia.core.consumer_intake import stamp, load, parse
    from ozagia.core.work_generation import digest
    from .sdk_history_check import compare, wait_inventory
    from .sdk_premerge import capacity_slot
    from .sdk_events import owner
    repo = folder / 'repo'
    dirs = {root, folder, folder.parent, repo, controls, controls.parent, manifest.parent.parent}
    names = ['writer.json', 'review.json', 'candidate.json', 'mock-leases.sqlite']
    with owner(folder):
        guard, capacity = wait_inventory(manifest, dirs, lock, 1800)
        with capacity_slot(lock, folder, controls, True) as info:
            require(os.path.samestat(capacity, info))
            db = folder / names[-1]
            stamps = {folder / name: stamp(folder / name) for name in names}

            def stable():
                guard()
                require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)
                require(not any(os.path.lexists(repo / '.ozagia' / n) for n in ('STOP', 'PAUSE')))
                require(all(stamp(path) == prior and path.resolve(strict=True) == path for path, prior in stamps.items()))
                require(not os.path.lexists(str(db) + '-journal'))
                wal = Path(str(db) + '-wal')
                require(not os.path.lexists(wal) or (wal.resolve(strict=True) == wal and wal.is_file() and not wal.stat().st_size))

            stable()
            require(digest({p.name: sha256(p.read_bytes()).hexdigest() for p in stamps}) == evidence_pin)
            proofs = [parse(load(folder / name)) for name in names[:3]]
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1', uri=True)) as conn:
                rows = [parse(ref.encode()) for kind, ref in conn.execute('SELECT kind,ref FROM delta_ledger ORDER BY seq')
                        if kind == 'org.ozma.role-transition/1']
                check_transitions(rows, conn.execute('SELECT role,generation,lease FROM role_current ORDER BY role').fetchall(), proofs)
            stable()
            delivery = compare(root, manifest, pin)['deliveries'][-1]
            first, second, head = [proof['value'] for proof in proofs]
            tree = first['tree']
            require(first['base'] == delivery['base'] == REVISION and head == delivery['head']
                    and tree == second['tree'] == delivery['tree'] and first['pid'] != second['pid']
                    and second['passed'] == 27 and sorted(second['rollback']) == sorted(
                        [TEST, 'test_parallel.Parallel.test_interleaved']) and second['approval'] is None)
            require(original(repo, 'show', '-s', '--format=%H %P %T', 'HEAD').decode().split() == [head, REVISION, tree])
            require(first['files'] == {name: sha256(original(repo, 'show', head+':'+name)).hexdigest()
                                       for name in (MODEL, TARGET)})
            require(delivery['ci']['verified'] is True and delivery['branch_checks']['revision'] == head)
            stable()
            return dict(status='matched', history=pin, evidence=evidence_pin, tree=tree, head=head,
                        merged=delivery['ci']['revision'], transitions=6, vacant=True, provider='local-mock',
                        verified_tests=second['passed'], branch_steps=delivery['branch_checks']['steps'],
                        main_steps=delivery['ci']['steps'], approval=None, acceptance=None,
                        dispatch_authorized=False, live_handover=False)
