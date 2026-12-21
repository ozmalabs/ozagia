"""Run SDK console contracts against an isolated Ozagia provider with scripted turns."""
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import sdk_evidence, migration_delivery
from ozagia.core.connected_fixture import DELIVERY_SNAPSHOTS
from ozagia.core.work_generation import digest

KIND = 'ozagia-console-consumer-v1'
PROVIDER = '1cfe6adfc81e6405b35d9d700b011cc634e09fac'
WEB = 'spec/contracts/ozagia-console-web-draft-1.json'
FILES = ['spec/contracts/ozagia-console-draft-1.json', WEB, 'conformance/ozagia_console_provider.py',
         'conformance/golden/ozagia-console-residuals.json']
ARCHIVES = {'provider': 'eb0855c0399a1977bc5dd85648b7c34d5db114b2d45381776e2bab1d07e9b3d8',
            'sdk': 'f8cf98fea146826cdb965e3b0d57586ece36d45bcde7994dce43c0246c655cb2'}
TESTS = ['test_console_inventory', 'test_console_service', 'test_reviewed_request']

RUN = '''import sys
sys.path[:0] = ['/provider/src', '/provider/tests', '/packages']
import pytest,json
class Capture:
    def __init__(self):self.rows=[]
    def pytest_runtest_logreport(self, report):
        self.rows.append([report.nodeid.split('::')[-1],report.when,report.outcome])
capture=Capture()
code=pytest.main(['-p', 'no:cacheprovider', '-o', 'markers=runs_default:provider test mode', '-q', '--tb=short',
                  '/sdk/conformance/ozagia_console_provider.py'],plugins=[capture])
print(json.dumps(capture.rows))
raise SystemExit(code)'''


def execute(tmp, packages):
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--setenv', 'HOME', '/tmp',
           '--setenv', 'PATH', '/usr/bin', '--setenv', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1',
           '--ro-bind', tmp / 'provider', '/provider', '--ro-bind', tmp / 'sdk', '/sdk',
           '--ro-bind', packages, '/packages', '--chdir', '/tmp', '/usr/bin/python3', '-IB', '-c', RUN]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)


def expected(control):
    return [[test, phase, 'failed' if control and test == TESTS[1] and phase == 'call' else 'passed']
            for test in TESTS for phase in ('setup', 'call', 'teardown')]


def inspect(proc, control):
    rows = json.loads(proc.stdout.splitlines()[-1])
    if (proc.returncode != int(control) or rows != expected(control)
            or (control and b"E   AssertionError: ('settings', 200)\nE   assert 200 == 201\n" not in proc.stdout)):
        raise ValueError('unexpected console provider results')
    return rows


def scope():
    return [PROVIDER, sdk_evidence.CURRENT, ARCHIVES, digest(Path(__file__).read_text())]


def report():
    return dict(provider=PROVIDER, sdk=sdk_evidence.CURRENT, archives=ARCHIVES, routes=16,
                baseline=expected(False), control=expected(True), changed_status=['settings', 200, 201],
                scope='isolated console HTTP and event stream with scripted turns', owner_authenticated=False,
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def compare(state, members, packages):
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        for name, project, revision, files in [('provider', 'ozagia', PROVIDER, ['src', 'tests']),
                                               ('sdk', 'ozma-sdk', sdk_evidence.CURRENT, FILES)]:
            member = members[project]
            if member['revision'] != revision:
                raise ValueError('changed provider binding')
            raw = migration_delivery.original(Path(member['root']), 'archive', revision, '--', *files)
            if sha256(raw).hexdigest() != ARCHIVES[name]:
                raise ValueError('changed console archive')
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                if not all(m.isfile() or m.isdir() for m in archive):
                    raise ValueError('indirect provider source')
                archive.extractall(tmp / name, filter='data')
        path = tmp / 'sdk' / WEB
        web = json.loads(path.read_bytes())
        if len(web['routes']) != 16 or web['routes']['settings']['status'] != 200:
            raise ValueError('changed console routes')
        baseline = inspect(execute(tmp, packages), False)
        web['routes']['settings']['status'] = 201
        path.write_text(json.dumps(web))
        control = inspect(execute(tmp, packages), True)
        return dict(report(), baseline=baseline, control=control)


def register(work, stages, members, packages):
    entry = stages['requirements'].get(sdk_evidence.G07, {})
    if work.snapshot not in DELIVERY_SNAPSHOTS or 'verification' not in entry:
        return
    key = work.add('ozagia', KIND, scope(), lambda: compare(work.state, members, packages),
                   parents=[entry['verification']], heavy=True)
    if key in work.results:
        stages['console_contract'] = dict(record=key, **work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] not in DELIVERY_SNAPSHOTS:
        if 'console_contract' in stages or 'console_contract' in queue:
            raise ValueError('unsupported console evidence')
        return
    parent = stages['requirements'][sdk_evidence.G07]['verification']
    binding = dict(project='ozagia', kind=KIND, inputs=digest(scope()), snapshot=graph['snapshot_digest'],
                   parents={parent: read(parent, 'independent-check-v1')['digest']})
    key = digest(binding)
    row = read(key, KIND)
    link = dict(record=key, **report())
    if (digest(row['scope']) != key or not digest(row['result']) == row['digest'] == digest(report())
            or any(digest(src.get('console_contract')) != digest(link) for src in (stages, queue))):
        raise ValueError('changed console evidence')
