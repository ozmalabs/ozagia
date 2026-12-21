"""Replay the C1 controls against a private dispatch conformance test proposal."""
import ast
import difflib
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import coverage_probe, diagnostic_suite, migration_delivery, sdk_expiry, sdk_lost_ack, storage_delivery
from ozagia.core.work_generation import digest

TASK = 'ozma-sdk-coherence:sdk-coherence-01:C1'
KIND = 'sdk-dispatch-tests-v1'
RESULT = '45d2ae6d391c07b1b291fa19a2c9d76c4ec8f1788454a1a6b71076a4562decfb'
PATCH = '02910fe4e122e3499308e73a7f2c43798461c169990ee7650279d0e20f8627c2'
PARENT = '5d583c8ae22e2b5bb2026314a5107984da077e7536ab8af5547e97672373d26b'
ARCHIVES = {
    '05ebf951180f7b2a18e675c0b0fb3ca76ee49441': '5b0a2261a136b797a2e832d6bb617a99407c229d799f928565e1bef805130c57',
    sdk_lost_ack.REV: '336ab7bae4816d1159217cc837dd93327456bca6f0d0dea395861f15ecc0e24e',
}
SOURCE = 'tools/service_dispatch.py'
TEST = 'conformance/suites/core/test_service_dispatch.py'
PATHS = [SOURCE, TEST, 'spec/schemas/core/service-dispatch-v1.schema.json',
         'conformance/roundtrip/fixtures/service-dispatch.json', 'conformance/roundtrip/fixtures/sshd.socket']
LINES = [20, 42, 49, 51, 63, 68, 73, 90, 93, 108, 123, 165, 168]
CONTROLS = '8445527ab7e56a9ff8ffccc0b4f1188c7a80745f1ce3cd175897f7e720cd7e1e'
HELPERS = '''
    def test_reference_dispatch(self):
        self.assert_dispatch_valid(self.doc)

    def assert_dispatch_valid(self, doc):
        try:
            verify(doc)
        except ValueError as error:
            self.fail(f'valid dispatch rejected: {error}')

    def observe_supported_unit(self, data):
        try:
            return unit_observation(data)
        except Unsupported as error:
            self.fail(f'supported unit rejected: {error}')
'''


def require(ok):
    if not ok:
        raise ValueError('unexpected C1 comparison')


def propose(text):
    lines = text.splitlines(keepends=True)
    require(lines[19].strip() == 'verify(self.doc)')
    for number in (100, 110, 143, 168):
        require(lines[number-1].strip() == 'verify(doc)')
        lines[number-1] = lines[number-1].replace('verify(doc)', 'self.assert_dispatch_valid(doc)')
    for number in (209, 214, 220):
        require('self.assertEqual(unit_observation(' in lines[number-1])
        lines[number-1] = lines[number-1].replace('unit_observation(', 'self.observe_supported_unit(')
    lines[19] = HELPERS
    return ''.join(lines)


def compare(repo, state, packages):
    results = {}
    patches = set()
    for rev, pin in ARCHIVES.items():
        raw = migration_delivery.original(repo, 'archive', rev, '--', *PATHS)
        require(sha256(raw).hexdigest() == pin)
        with tempfile.TemporaryDirectory(dir=state) as scratch:
            root = Path(scratch)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(root, filter='data')
            mounts = dict(tools=root/'tools', spec=root/'spec', conformance=root/'conformance', packages=packages)

            def suite(overlay=None):
                return diagnostic_suite.run_suite(mounts, ['test_service_dispatch'], [], root, overlay=overlay)

            source = (root / SOURCE).read_bytes()
            controls = []
            for line in LINES:
                node, = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.If)
                         and n.test.lineno == line and isinstance(n.test, ast.Compare)]
                probe = dict(line=line, column=node.test.col_offset, operator=type(node.test.ops[0]).__name__,
                             source_sha256=sha256(source).hexdigest())
                controls.append((line, coverage_probe.change(source, probe)))
            require(digest([(n, sha256(data).hexdigest()) for n, data in controls]) == CONTROLS)
            test = root / TEST
            original = test.read_text()
            candidate = propose(original)
            patches.add(''.join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                                    'a/' + TEST, 'b/' + TEST)))
            baseline = suite()
            test.write_text(candidate)
            repaired = suite()
            require(all(not v['errors'] and not v['failures'] and not v['excluded'] for v in (baseline, repaired))
                    and baseline['count'] == 12 and repaired['count'] == 13
                    and sorted(baseline['tests'] + ['test_service_dispatch.ServiceDispatch.test_reference_dispatch'])
                    == sorted(repaired['tests']))
            failures = {}
            for line, data in controls:
                row = suite((SOURCE, data))
                require(row['tests'] == repaired['tests'] and not row['errors'] and not row['details']
                        and row['failures'] == len(row['failed_tests']) > 0)
                failures[str(line)] = row['failed_tests']
            results[rev] = dict(tests=repaired['tests'], failures=failures)
    require(len(patches) == 1 and len({digest(v) for v in results.values()}) == 1)
    return dict(task=TASK, revisions=results, patch=patches.pop(), **sdk_expiry.LIMITS)


def scope():
    return [TASK, ARCHIVES, CONTROLS, digest(Path(__file__).read_text())]


def summary(key, result):
    require(digest(result) == RESULT and sha256(result['patch'].encode()).hexdigest() == PATCH)
    return dict(record=key, task=TASK, file='dispatch-' + key + '.patch', patch=PATCH,
                revisions=list(ARCHIVES), original_tests=12, proposed_tests=13, controls_detected=13,
                control_errors=0, historical_setup_errors=11, status='awaiting_independent_review',
                scope='isolated C1 assertions only', **sdk_expiry.LIMITS)


def register(work, graph, stages):
    if work.snapshot != migration_delivery.V76:
        return
    parent = stages.get('dependent_evidence', {}).get('candidates', {}).get(TASK)
    if parent not in work.results:
        return
    require(digest(work.results[parent]) == PARENT)
    member, = [v for v in graph['members'] if v['id'] == 'ozma-sdk-coherence']
    require(member['revision'] == next(iter(ARCHIVES)))
    packages = work.state.parents[2] / '.sdk-delivery-build/conformance-ci/lib/python3.12/site-packages'

    def run():
        result = compare(Path(member['root']), work.state, packages)
        link = summary(key, result)
        storage_delivery.export(work.state / link['file'], result['patch'].encode())
        return result

    key = work.add('ozma-sdk-coherence', KIND, scope(), run, parents=[parent], heavy=True)
    if key in work.results:
        stages['sdk_dispatch_tests'] = summary(key, work.results[key])


def audit(state, graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    parent = queue['dependent_evidence']['candidates'][TASK]
    proof = read(parent, 'dependent-evidence-v1')
    require(proof['digest'] == digest(proof['result']) == PARENT)
    key = digest(dict(project='ozma-sdk-coherence', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents={parent: PARENT}))
    row = read(key, KIND)
    link = summary(key, row['result'])
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(link)
            == digest(stages['sdk_dispatch_tests']) == digest(queue['sdk_dispatch_tests']))
    storage_delivery.verify_patch(state / link['file'], row['result']['patch'].encode())
