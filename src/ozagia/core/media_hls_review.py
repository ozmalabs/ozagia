"""Compare HLS route templates using actual temporary CPU-encoded assets."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from ozagia.core import media_impact as impact
from ozagia.core.work_generation import digest

KIND = 'media-hls-routing-v1'
ARCHIVE = 'fd0d98131566334f17517369fc4928fae58acd8150faf69ea3998830a3d33f5d'
RESULT = '7ee6c92ee30be4d849ab162b7e95ddc70bd9d2f3c67335dbd3cd40bd374b3642'
TOOLS = {'ffmpeg': 'ed16af623947494a72e284b6eb8ff225f2da22b38b5d5069c2fd4b4ba3384e41',
         'ffprobe': '272f6ebc634a63d9c8b4ca68e964119d980f25154e5aa2c35e5487da48e9a58f'}

RUN = '''import sys,json,os
from pathlib import Path
sys.path[:0]=['/src','/packages']
import pytest,starlette
from starlette.routing import compile_path
from controller import media_hls
original = media_hls.package_hls_vod
samples=[]
def capture(*args, **kwargs):
    kwargs['video_encoder']='libx264'
    package=original(*args, **kwargs)
    if len(package.variants)==2:
        assets=sorted(str(p.relative_to(package.root)) for p in package.root.rglob('*') if p.is_file())
        samples.append(assets)
    return package
media_hls.package_hls_vod=capture
class Results:
    def __init__(self):self.rows=[]
    def pytest_runtest_logreport(self,report):
        self.rows.append([report.nodeid.split('::')[-1],report.when,report.outcome])
results=Results()
rc=pytest.main(['-p','no:cacheprovider','-q','--tb=short','/src/tests/unit/controller/test_media_hls.py',
                '-k','not nvenc and not encoder_configuration'],plugins=[results])
if rc:raise SystemExit(rc)
routes=[]
for row in json.loads(sys.argv[1]):
    matches={}
    for key in ('inventory','manifest'):
        pattern=compile_path(row[key])[0]
        prefix=row[key].rsplit('/',1)[0].format(item_id='item',session_id='session',play_session_id='play',hls_session_id='hls')
        matches[key]=[asset for asset in samples[0] if (match:=pattern.fullmatch(prefix+'/'+asset)) and match['asset_path']==asset]
    routes.append(matches)
print(json.dumps(dict(samples=samples,tests=results.rows,routes=routes,starlette=starlette.__version__)))'''


def execute(tmp, packages, converters):
    cmd = ['taskset', '-c', str(min(os.sched_getaffinity(0))), 'bwrap', '--unshare-all', '--die-with-parent',
           '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
           '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--clearenv', '--setenv', 'HOME', '/tmp',
           '--setenv', 'PATH', '/usr/bin', '--setenv', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1',
           '--symlink', '/usr/lib/x86_64-linux-gnu/atlas/libblas.so.3', '/etc/alternatives/libblas.so.3-x86_64-linux-gnu',
           '--symlink', '/usr/lib/x86_64-linux-gnu/atlas/liblapack.so.3', '/etc/alternatives/liblapack.so.3-x86_64-linux-gnu',
           '--ro-bind', '/etc/fonts', '/etc/fonts', '--ro-bind', sys.base_prefix, '/python',
           '--ro-bind', Path(packages).resolve(), '/packages', '--ro-bind', tmp, '/src', '--chdir', '/tmp',
           '/python/bin/python3.13', '-IB', '-c', RUN, json.dumps(converters)]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=150)


def validate(result):
    if digest(result) != RESULT:
        raise ValueError('changed HLS route evidence')


def compare(root, state, packages, converters):
    if {k: sha256(Path('/usr/bin', k).read_bytes()).hexdigest() for k in TOOLS} != TOOLS:
        raise ValueError('changed FFmpeg tools')
    raw = impact.original(root, 'archive', impact.inventory.PIN, '--', 'controller', 'tests/unit/controller/test_media_hls.py')
    if sha256(raw).hexdigest() != ARCHIVE:
        raise ValueError('changed HLS projection')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect HLS source')
            archive.extractall(tmp, filter='data')
        proc = execute(tmp, packages, converters)
        proc.check_returncode()
        result = json.loads(proc.stdout.splitlines()[-1])
        validate(result)
        return result


def scope(converters):
    return [ARCHIVE, TOOLS, converters, digest(Path(__file__).read_text())]


def summary(key):
    return dict(record=key, revision=impact.inventory.PIN, cpu_tests=7, packages=2, files_per_package=7,
                templates=3, inventory_matches_per_template=1, manifest_matches_per_template=7,
                scope='CPU libx264 and Starlette 1.10.0 template matching only; no HTTP delivery or GPU qualification',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def register(work, stages, member, packages):
    if work.snapshot not in impact.DELIVERY_SNAPSHOTS or 'media_impact' not in stages:
        return
    link = stages['media_impact']
    rows = link['source_check']['converters']
    key = work.add('ozma-media', KIND, scope(rows), lambda: compare(Path(member['root']), work.state, packages, rows),
                   parents=[link['record']], heavy=True)
    if key in work.results:
        validate(work.results[key])
        stages['media_hls'] = summary(key)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] not in impact.DELIVERY_SNAPSHOTS:
        if 'media_hls' in stages or 'media_hls' in queue:
            raise ValueError('unsupported media evidence')
        return
    parent = queue['media_impact']['record']
    prior = read(parent, impact.KIND)
    rows = prior['result']['source_check']['converters']
    binding = dict(project='ozma-media', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(scope(rows)),
                   parents={parent: prior['digest']})
    key = digest(binding)
    row = read(key, KIND)
    if (digest(row['scope']) != key or row['digest'] != RESULT
            or any(digest(src.get('media_hls')) != digest(summary(key)) for src in (stages, queue))):
        raise ValueError('detached HLS review')
    validate(row['result'])
