"""Isolate first-write and replay semantics from historical storage setup errors."""
import ast
import difflib
from hashlib import sha256
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import coverage_probe, diagnostic_suite, sdk_drift, sdk_expiry, sdk_interaction_tests
from ozagia.core import storage_bundle, storage_delivery, storage_owner, storage_review
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

TASK = 'ozma-sdk-coherence:sdk-coherence-01:C3'
KIND = 'sdk-receipt-tests-v1'
RESULT = 'd331c6f321668eeae56bfca4df3c0392c0e32e9dc02351a1dcf9e1767b4a490c'
PATCH = '1de569c3add9acbd80f08cc3a0f2555234e70ca93fe64b2a0a7261a8f3f0c808'
PARENT = 'da18e8a8ca3ff5ac1505cf18e85d9545527befca591513c5f274c05a0afe63ea'
BUNDLE = '8890cc542f51244ebf80156802f3efe832375c8be4c78fb934533aca503ca947'
CONTROLS = '31e07dedce948f61fe266b90f1f717245b85bd69622e39eb19e9f8d53e7072d2'
PATH = 'tools/storage_reference.py'
MODULE = 'test_receipt_recovery'
TEST = 'conformance/suites/core/' + MODULE + '.py'
LINES = (29, 31, 34, 48, 57, 65, 84)
SOURCE = '''# SPDX-License-Identifier: MIT
"""Reference-model checks only. No persistence or crash guarantee."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from storage_reference import Collection, Refused


class ReceiptRecovery(unittest.TestCase):
    owner = ('home', 'alice', 'first')
    other = ('home', 'alice', 'second')

    def first_write(self):
        store = Collection(lambda *_: True, lambda _: 1)
        try:
            # Deliberately discard the reply. Recover using only public operations.
            store.commit(self.owner, 'r', 'doc', None, b'A')
        except KeyError as exc:
            if exc.args != ((self.owner, 'r'),):
                raise
            self.fail('first commit attempted to read a nonexistent receipt')
        return store

    def test_lost_reply_and_retry(self):
        store = self.first_write()
        try:
            receipt = store.receipt(self.owner, 'r')
        except Refused as exc:
            if str(exc) != 'not_found':
                raise
            self.fail('first receipt not found')
        self.assertEqual(receipt, ('committed', '1'))
        try:
            retry = store.commit(self.owner, 'r', 'doc', None, b'A')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('exact retry conflicted')
        self.assertEqual(retry, receipt)
        with self.assertRaisesRegex(Refused, '^conflict$'):
            store.commit(self.owner, 'r', 'doc', None, b'B')
        self.assertEqual(store.receipt(self.owner, 'r'), receipt)
        self.assertEqual(store.commit(self.owner, 'next', 'doc', '1', b'C'), ('committed', '2'))
        self.assertEqual(store.commit(self.owner, 'r', 'doc', None, b'A'), receipt)
        self.assertEqual(store.page(self.owner, None), ((('doc', '2'),), None))

    def test_handle_belongs_to_original_instance(self):
        store = self.first_write()
        try:
            handle, revision = store.open(self.owner, 'doc')
        except Refused as exc:
            if str(exc) != 'unavailable':
                raise
            self.fail('committed document unavailable')
        self.assertEqual(revision, '1')
        with self.assertRaisesRegex(Refused, '^denied$'):
            store.read(self.other, handle)
        self.assertEqual(store.read(self.owner, handle), ('1', b'A'))
'''


def require(ok):
    if not ok:
        raise ValueError('unexpected storage retry comparison')


def controls(root, *, parallel_pages=False):
    raw = (root / PATH).read_bytes()
    if parallel_pages:
        require(sha256(raw).hexdigest() == 'a4a282c60f7c303d16ee49ac6bf55e8ac2206133a65a55cb2f79548f3b7f7118')
    tree = ast.parse(raw)
    rows = []
    for line in LINES:
        if parallel_pages:
            line += 3
        node, = [n.test for n in ast.walk(tree) if isinstance(n, ast.If) and n.test.lineno == line
                 and isinstance(n.test, ast.Compare)]
        probe = dict(line=line, column=node.col_offset, operator=type(node.ops[0]).__name__,
                     source_sha256=sha256(raw).hexdigest())
        rows.append((line, coverage_probe.change(raw, probe)))
    expected = '0e7d52f108ab445aaf076eced2b643e35c3b10a0b72c543c51abbab9ed67246d' if parallel_pages else CONTROLS
    require(digest([(n, sha256(data).hexdigest()) for n, data in rows]) == expected)
    return rows


def detected(row, tests):
    require(row.get('tests') == tests and len(set(tests)) == len(tests) == 2
            and not row['errors'] and not row['details'] and not row['excluded']
            and row['failures'] == len(row['failed_tests']) == len(set(row['failed_tests'])) > 0
            and set(row['failed_tests']) <= set(tests))
    return row['failed_tests']


def compare(repo, state, packages, queue):
    require(storage_review.current(state, queue))
    base = _read(state, queue['storage_review']['file'])
    require(sha256(base).hexdigest() == storage_bundle.PIN)
    patch = ''.join(difflib.unified_diff([], SOURCE.splitlines(True), '/dev/null', 'b/' + TEST))
    results = {}
    for rev, pin in sdk_interaction_tests.ARCHIVES.items():
        raw = sdk_drift.delivery.original(repo, 'archive', rev, '--', *sdk_drift.NAMES)
        require(sha256(raw).hexdigest() == pin)
        with tempfile.TemporaryDirectory(dir=state) as scratch:
            root = Path(scratch)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(root, filter='data')
            mounts = {name: root / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            before = storage_bundle.tree_files(root)

            def apply(data, *args):
                subprocess.run(['git', 'apply', '--whitespace=error', *args, '-'], input=data, cwd=root,
                               env=dict(PATH='/usr/bin', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
                                        GIT_CEILING_DIRECTORIES=str(root.parent)), timeout=15, check=True)

            apply(base)
            modules = [*storage_owner.MODULES, storage_delivery.combined.MODULE]
            prior = diagnostic_suite.run_suite(mounts, modules, [], root)
            apply(patch.encode())
            after = diagnostic_suite.run_suite(mounts, modules + [MODULE], [], root)
            require(prior['count'] == 34 and after['count'] == 36 and prior['tests'] == after['tests'][:34]
                    and all(not r['errors'] and not r['failures'] and not r['excluded'] for r in (prior, after)))
            failures = {}
            for line, data in controls(root):
                row = diagnostic_suite.run_suite(mounts, [MODULE], [], root, overlay=(PATH, data))
                failures[str(line)] = detected(row, after['tests'][34:])
            apply(patch.encode(), '--reverse')
            apply(base, '--reverse')
            require(storage_bundle.tree_files(root) == before)
            results[rev] = dict(tests=after['tests'], failures=failures)
    require(len({digest(row) for row in results.values()}) == 1)
    return dict(task=TASK, revisions=results, patch=patch, **sdk_expiry.LIMITS)


def scope():
    return [TASK, sdk_interaction_tests.ARCHIVES, storage_bundle.PIN, CONTROLS, digest(Path(__file__).read_text())]


def summary(key, result):
    require(digest(result) == RESULT and sha256(result['patch'].encode()).hexdigest() == PATCH)
    return dict(record=key, task=TASK, file='receipt-tests-' + key + '.patch', patch=PATCH,
                revisions=list(sdk_interaction_tests.ARCHIVES), storage_patch=storage_bundle.PIN,
                original_tests=34, added_tests=2, supplemental_controls_detected=7, coverage_credit=False,
                status='awaiting_independent_review', scope='reference model only; no durability claim',
                **sdk_expiry.LIMITS)


def register(work, graph, stages):
    if work.snapshot != storage_review.V76:
        return
    parent = stages.get('dependent_evidence', {}).get('candidates', {}).get(TASK)
    bundle = stages.get('storage_review', {}).get('record')
    if parent not in work.results or bundle not in work.results:
        return
    require(digest(work.results[parent]) == PARENT and digest(work.results[bundle]) == BUNDLE)
    member, = [v for v in graph['members'] if v['id'] == 'ozma-sdk-coherence']
    require(member['revision'] == sdk_drift.delivery.BASE)
    packages = work.state.parents[2] / '.sdk-delivery-build/conformance-ci/lib/python3.12/site-packages'

    def run():
        result = compare(Path(member['root']), work.state, packages, stages)
        link = summary(key, result)
        storage_delivery.export(work.state / link['file'], result['patch'].encode())
        return result

    key = work.add('ozma-sdk-coherence', KIND, scope(), run, parents=[parent, bundle], heavy=True)
    if key in work.results:
        stages['sdk_receipt_tests'] = summary(key, work.results[key])


def audit(state, graph, stages, queue, read):
    if graph['snapshot_digest'] != storage_review.V76:
        return
    parent = queue['dependent_evidence']['candidates'][TASK]
    bundle = queue['storage_review']['record']
    for address, kind, pin in [(parent, 'dependent-evidence-v1', PARENT), (bundle, storage_bundle.KIND, BUNDLE)]:
        proof = read(address, kind)
        require(proof['digest'] == digest(proof['result']) == pin)
    key = digest(dict(project='ozma-sdk-coherence', kind=KIND, snapshot=storage_review.V76,
                      inputs=digest(scope()), parents={parent: PARENT, bundle: BUNDLE}))
    row = read(key, KIND)
    link = summary(key, row['result'])
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(link)
            == digest(stages['sdk_receipt_tests']) == digest(queue['sdk_receipt_tests']))
    storage_delivery.verify_patch(state / link['file'], row['result']['patch'].encode())
