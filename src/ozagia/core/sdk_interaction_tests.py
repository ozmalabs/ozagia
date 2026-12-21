"""Private C2 positive contracts, separate from original error diagnostics."""
import ast
import difflib
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import coverage_probe, diagnostic_suite, sdk_drift, sdk_expiry, sdk_lost_ack, storage_delivery
from ozagia.core.work_generation import digest

TASK = sdk_drift.TASK
KIND = 'sdk-interaction-tests-v1'
PARENT = '915f8c4b6ae7bcf4b028915410bfabbf20c53172ce145aa6230e8fbe4b251cbf'
RESULT = '1291ffcb5c61ea56863797955b60cd36b3e7b33f1bdb6a8428af14207b1c5502'
PATCH = 'a5bd6bd02e5ce41f87898bea7e503b730c9a20e643489ae0ec273126c16655df'
ARCHIVES = {
    sdk_drift.delivery.BASE: sdk_drift.ARCHIVES[sdk_drift.delivery.BASE],
    sdk_lost_ack.REV: '5347fb3780a166e43dc5bd585a6197aefe0d6c8a2400005c7b99f577052602f7',
}
SITES = {'tools/schema_registry.py': [10, 32, 37, 39],
         'tools/application_interaction.py': [77, 88, 154, 161, 163, 174, 179, 190, 224, 235, 238, 248, 253]}
CONTROLS = '6f71f73e19e6edaa774733ae89d5ba552575b8d61dff5810ed2fbaac43d3e053'
MODULE = 'test_interaction_contracts'
TEST = 'conformance/suites/core/' + MODULE + '.py'
SOURCE = '''# SPDX-License-Identifier: MIT
"""Positive contract examples for the packaged controller interaction trace."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))


class InteractionContracts(unittest.TestCase):
    @contextmanager
    def valid(self):
        fixture = json.loads((ROOT / 'conformance/golden/application-interaction.json').read_text())
        try:
            from application_interaction import Application
            model = Application(fixture['application'], fixture['contracts'], fixture['hints'])
            yield model, fixture['trace']
        except (KeyError, ValueError) as exc:
            self.fail(f'packaged interaction rejected: {exc!r}')

    def test_registry_paths(self):
        from schema_registry import load_registry
        spec = ROOT / 'spec'
        try:
            index = load_registry(spec)
            path = spec / 'schemas/display/application-draft-1.schema.json'
            document = json.loads(path.read_text())
            self.assertEqual(index[document['$id']], path)
            self.assertEqual(index['storage-open/draft-1'], spec / 'contracts/storage-open-draft-1.json')
        except (KeyError, ValueError) as exc:
            self.fail(f'packaged registry rejected: {exc!r}')

    def test_controller_trace(self):
        with self.valid() as (model, trace):
            self.assertEqual(model.replay(trace[:7]), ({'nodes': ['desk'], 'selected': 'desk'}, {}))
            self.assertEqual(model.replay(trace), ({'nodes': ['desk'], 'selected': 'desk', 'focus': 'desk'}, {}))

    def test_inspect_command(self):
        with self.valid() as (model, trace):
            argv = ['nodes', 'inspect', '--', 'desk']
            self.assertEqual(model.from_argv(argv, '2'), trace[3])
            self.assertEqual(model.argv(trace[3]), argv)

    def test_rpc_request_result_and_denial(self):
        with self.valid() as (model, trace):
            for n, fields in [(0, dict(method='nodes.list', params={})), (1, dict(result=['desk'])),
                              (6, dict(error=dict(code=-32000, message='denied', data='Not granted')))]:
                event = trace[n]
                key = event['request_id']
                frame = dict(jsonrpc='2.0', id=key, **fields)
                self.assertEqual(model.rpc(event), frame)
                pending = {} if n == 0 else {key: event['task']}
                self.assertEqual(model.from_rpc(frame, pending), event)
'''


def require(ok):
    if not ok:
        raise ValueError('unexpected interaction comparison')


def controls(root):
    rows = []
    for path, lines in SITES.items():
        data = (root / path).read_bytes()
        tree = ast.parse(data)
        for line in lines:
            node, = [n.test for n in ast.walk(tree) if isinstance(n, ast.If) and n.test.lineno == line
                     and isinstance(n.test, ast.Compare)]
            probe = dict(line=line, column=node.col_offset, operator=type(node.ops[0]).__name__,
                         source_sha256=sha256(data).hexdigest())
            rows.append((path, line, coverage_probe.change(data, probe)))
    require(digest([(p, n, sha256(data).hexdigest()) for p, n, data in rows]) == CONTROLS)
    return rows


def detected(row, expected):
    require(row.get('tests') == expected and len(set(expected)) == len(expected) == 4
            and not row['errors'] and not row['details'] and not row['excluded']
            and row['failures'] == len(row['failed_tests']) == len(set(row['failed_tests'])) > 0
            and set(row['failed_tests']) <= set(expected))
    return row['failed_tests']


def compare(repo, state, packages):
    patch = ''.join(difflib.unified_diff([], SOURCE.splitlines(True), '/dev/null', 'b/' + TEST))
    results = {}
    for rev, pin in ARCHIVES.items():
        raw = sdk_drift.delivery.original(repo, 'archive', rev, '--', *sdk_drift.NAMES)
        require(sha256(raw).hexdigest() == pin)
        with tempfile.TemporaryDirectory(dir=state) as scratch:
            root = Path(scratch)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(root, filter='data')
            mounts = {name: root / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            original = ['test_application_interaction', 'test_scalar_projection_acceptance']
            exclude = ['test_native_gio_activation']
            before = diagnostic_suite.run_suite(mounts, original, exclude, root)
            with (root / TEST).open('x') as output:
                output.write(SOURCE)
            after = diagnostic_suite.run_suite(mounts, original + [MODULE], exclude, root)
            require(before['count'] == 16 and after['count'] == 20 and before['excluded'] == after['excluded']
                    and before['tests'] == after['tests'][:16] and all(not r['errors'] and not r['failures']
                                                                      for r in (before, after)))
            failures = {}
            for path, line, data in controls(root):
                row = diagnostic_suite.run_suite(mounts, [MODULE], [], root, overlay=(path, data))
                failures[str(line)] = detected(row, after['tests'][16:])
            results[rev] = dict(tests=after['tests'], excluded=after['excluded'], failures=failures)
    require(len({digest(row) for row in results.values()}) == 1)
    return dict(task=TASK, revisions=results, patch=patch, **sdk_expiry.LIMITS)


def scope():
    return [TASK, ARCHIVES, CONTROLS, digest(Path(__file__).read_text())]


def summary(key, result):
    require(digest(result) == RESULT and sha256(result['patch'].encode()).hexdigest() == PATCH)
    return dict(record=key, task=TASK, file='interaction-' + key + '.patch', patch=PATCH,
                revisions=list(ARCHIVES), original_tests=16, added_tests=4, excluded=['test_native_gio_activation'],
                historical_errors=dict(load=4, setup=2, test=11), supplemental_controls_detected=17,
                status='awaiting_independent_review', scope='C2 supplemental contracts only', **sdk_expiry.LIMITS)


def register(work, graph, stages):
    if work.snapshot != sdk_drift.delivery.V76:
        return
    parent = stages.get('dependent_evidence', {}).get('candidates', {}).get(TASK)
    if parent not in work.results:
        return
    require(digest(work.results[parent]) == PARENT)
    member, = [v for v in graph['members'] if v['id'] == 'ozma-sdk-coherence']
    require(member['revision'] == sdk_drift.delivery.BASE)
    packages = work.state.parents[2] / '.sdk-delivery-build/conformance-ci/lib/python3.12/site-packages'

    def run():
        result = compare(Path(member['root']), work.state, packages)
        link = summary(key, result)
        storage_delivery.export(work.state / link['file'], result['patch'].encode())
        return result

    key = work.add('ozma-sdk-coherence', KIND, scope(), run, parents=[parent], heavy=True)
    if key in work.results:
        stages['sdk_interaction_tests'] = summary(key, work.results[key])


def audit(state, graph, stages, queue, read):
    if graph['snapshot_digest'] != sdk_drift.delivery.V76:
        return
    parent = queue['dependent_evidence']['candidates'][TASK]
    proof = read(parent, 'dependent-evidence-v1')
    require(proof['digest'] == digest(proof['result']) == PARENT)
    key = digest(dict(project='ozma-sdk-coherence', kind=KIND, snapshot=sdk_drift.delivery.V76,
                      inputs=digest(scope()), parents={parent: PARENT}))
    row = read(key, KIND)
    link = summary(key, row['result'])
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(link)
            == digest(stages['sdk_interaction_tests']) == digest(queue['sdk_interaction_tests']))
    storage_delivery.verify_patch(state / link['file'], row['result']['patch'].encode())
