"""Exercise native HLS delivery using the controller's disposable ASGI test."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from ozagia.core import media_hls_review as media
from ozagia.core.work_generation import digest

KIND = 'controller-hls-delivery-v1'
ARCHIVE = 'e33e8b94143ed535850c6245bf7faa38eedd2ecd8fa4723601567bdfef092393'
ROUTE = '/api/v1/media/hls/{session_id}/{asset_path:path}'
VERSIONS = dict(fastapi='0.165.2', starlette='1.10.0', pydantic='2.14.4')

TEST = 'tests/unit/controller/test_media_catalog_runtime.py'
CASE = 'test_native_media_offer_serves_authenticated_single_byte_ranges'
RUN = '''import sys,json,shutil
from pathlib import Path
shutil.copytree('/src','/tmp/project')
sys.path[:0]=['/tmp/project','/packages']
import pytest,fastapi,starlette,pydantic
class Record:
    def __init__(self): self.phases=[]
    def pytest_runtest_logreport(self,report):
        self.phases.append([report.nodeid.split('::')[-1],report.when,report.outcome])
record=Record()
rc=pytest.main(['-p','no:cacheprovider','--rootdir=/tmp/project','--confcutdir=/tmp/project','-q','--tb=short',sys.argv[1]],plugins=[record])
for path in Path('/src').rglob('*'):
    if path.is_file() and path.read_bytes()!=(Path('/tmp/project')/path.relative_to('/src')).read_bytes():
        raise ValueError('changed projected source')
print(json.dumps(dict(phases=record.phases, fastapi=fastapi.__version__,starlette=starlette.__version__,
                      pydantic=pydantic.__version__)))
raise SystemExit(rc)'''


def execute(tmp, packages, *, case=CASE, selection=None):
    script=RUN
    targets=['/tmp/project/'+TEST+'::'+case]
    if selection is not None:
        script=RUN.replace('sys.argv[1]', '*sys.argv[1:]')
        targets=['/tmp/project/'+item for item in selection]
        if not targets or any(not item.startswith('tests/unit/controller/test_') or '..' in item for item in selection):
            raise ValueError('invalid controller test selection')
    cmd = ['taskset', '-c', str(min(os.sched_getaffinity(0))), 'bwrap', '--unshare-all', '--die-with-parent',
           '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
           '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--clearenv', '--setenv', 'HOME', '/tmp',
           '--setenv', 'PATH', '/usr/bin', '--setenv', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1',
           '--symlink', '/usr/lib/x86_64-linux-gnu/atlas/libblas.so.3', '/etc/alternatives/libblas.so.3-x86_64-linux-gnu',
           '--symlink', '/usr/lib/x86_64-linux-gnu/atlas/liblapack.so.3', '/etc/alternatives/liblapack.so.3-x86_64-linux-gnu',
           '--ro-bind', '/etc/fonts', '/etc/fonts', '--ro-bind', sys.base_prefix, '/python',
           '--ro-bind', Path(packages).resolve(), '/packages', '--ro-bind', tmp, '/src', '--chdir', '/tmp',
           '/python/bin/python3.13', '-IB', '-c', script, *targets]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=150)


def expected(control):
    return dict(VERSIONS, phases=[[CASE, step, 'failed' if control and step == 'call' else 'passed']
                                  for step in ('setup', 'call', 'teardown')])


def inspect(proc, control):
    result = json.loads(proc.stdout.splitlines()[-1])
    if proc.returncode != int(control) or result != expected(control):
        raise ValueError('unexpected controller HLS test result')
    if control and not all(line in proc.stdout for line in (
            (TEST + ':1888: in ' + CASE).encode(), b'assert variant.status_code == 200',
            b'E   assert (404 == 200)', b'<Response [404 Not Found]>.status_code')):
        raise ValueError('unrelated controller test failure')
    return result


def compare(root, state, packages, *, guard=None):
    if any(sha256(Path('/usr/bin', k).read_bytes()).hexdigest() != v for k, v in media.TOOLS.items()):
        raise ValueError('changed FFmpeg tools')
    raw = media.impact.original(root, 'archive', media.impact.inventory.PIN, '--', 'controller',
                                'tests/conftest.py', 'tests/unit/conftest.py', TEST)
    if sha256(raw).hexdigest() != ARCHIVE:
        raise ValueError('changed controller HLS archive')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect controller input')
            archive.extractall(tmp, filter='data')
        source = tmp / 'controller/api.py'
        before = source.read_text()
        if before.count(ROUTE) != 1 or sha256(source.read_bytes()).hexdigest() != media.impact.SOURCES['controller/api.py']:
            raise ValueError('changed native HLS route')
        if guard is not None:
            guard()
        baseline = inspect(execute(tmp, packages), False)
        if guard is not None:
            guard()
        source.write_text(before.replace(ROUTE, ROUTE.replace(':path', '')))
        control = inspect(execute(tmp, packages), True)
    return dict(baseline=baseline, control=control)


def scope():
    return [ARCHIVE, media.TOOLS, ROUTE, VERSIONS, digest(Path(__file__).read_text())]


def summary(key):
    return dict(record=key, revision=media.impact.inventory.PIN, route=ROUTE, versions=VERSIONS,
                case=CASE, variant_status=200, single_segment_control=404,
                scope='isolated native ASGI controller, CPU media and reopened index only',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def register(work, stages, member, packages):
    if work.snapshot not in media.impact.DELIVERY_SNAPSHOTS or 'media_hls' not in stages:
        return
    key = work.add('ozma-controller', KIND, scope(), lambda: compare(Path(member['root']), work.state, packages),
                   parents=[stages['media_hls']['record']], heavy=True)
    if key in work.results:
        stages['controller_hls'] = summary(key)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] not in media.impact.DELIVERY_SNAPSHOTS:
        if 'controller_hls' in stages or 'controller_hls' in queue:
            raise ValueError('unsupported controller evidence')
        return
    parent = queue['media_hls']['record']
    binding = dict(project='ozma-controller', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(scope()),
                   parents={parent: read(parent, media.KIND)['digest']})
    key = digest(binding)
    row = read(key, KIND)
    proof = dict(baseline=expected(False), control=expected(True))
    if (digest(row['scope']) != key or not digest(row['result']) == row['digest'] == digest(proof)
            or any(digest(src.get('controller_hls')) != digest(summary(key)) for src in (stages, queue))):
        raise ValueError('changed controller HLS evidence')
