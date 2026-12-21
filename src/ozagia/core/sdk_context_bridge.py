"""Exercise the installed SDK against a real isolated Ozagia context provider."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from ozagia.core import migration_delivery, sdk_tip, sdk_provider_matrix as matrix
from ozagia.core.work_generation import digest

PROVIDER = 'a7f6366d1163d5b2c8668704351b675efbc1ab17'
KIND = 'sdk-context-bridge-v1'
RESULT = 'f516fbae26a93439281440d6003e027a18e68e972896aa6dd7242c37981f8b29'
CASE = 'test_repository_context.OzagiaProviderTests.test_installed_sdk_client_against_real_ozagia'
RUN = '''import importlib.metadata, json, pathlib, sys, unittest
sys.path[:0]=['/tmp/installed','/packages','/work/conformance/suites/core']
import ozma_sdk
if pathlib.Path(ozma_sdk.__file__).parent != pathlib.Path('/tmp/installed/ozma_sdk'):
    raise ValueError('unexpected client import')
from hashlib import sha256
files={}
for name in ('delta_lease.py','ozma_s3.py','repository_context.py'):
    raw=(pathlib.Path(ozma_sdk.__file__).parent/name).read_bytes()
    if raw!=(pathlib.Path('/work/python/ozma_sdk')/name).read_bytes():raise ValueError('wrong installed SDK')
    files[name]=sha256(raw).hexdigest()
import test_repository_context as module
class Result(unittest.TextTestResult):
    def addSuccess(self,test):
        super().addSuccess(test)
        passed.append(test.id())
passed=[]
suite=unittest.defaultTestLoader.loadTestsFromModule(module)
result=unittest.TextTestRunner(resultclass=Result,verbosity=2).run(suite)
if not result.wasSuccessful() or result.testsRun!=len(passed) or result.skipped:raise SystemExit(1)
print(json.dumps(dict(passed=sorted(passed),files=files,version=importlib.metadata.version('ozma-sdk'))))'''


def compare(repo, state, packages, queue):
    matrix.require(matrix.current(state, queue) and matrix.sdk_lease_review.current(state, queue))
    provider = Path(__file__).resolve().parents[3]
    venv = Path(sys.executable).parent.parent
    python = Path(sys.executable).resolve().parents[1]
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        root = tmp / 'sdk'
        root.mkdir()
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(tmp))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), sdk_tip.REV)
        git('checkout', '--detach', sdk_tip.REV)
        matrix.require(git('write-tree') == sdk_tip.BASE)
        for name in ('lease_review', 'sdk_provider_matrix'):
            patch = matrix._read(state, queue[name]['file'])
            matrix.require(sha256(patch).hexdigest() == queue[name]['patch'])
            git('apply', '--index', '--whitespace=error', '-', data=patch)
        matrix.require(git('write-tree') == sdk_tip.BOTH)
        src = tmp / 'provider'
        src.mkdir()
        archive = subprocess.check_output(['git', '-C', provider, 'archive', PROVIDER, 'src/ozagia'], env=env, timeout=30)
        subprocess.run(['tar', '-xf', '-', '-C', src], input=archive, check=True, timeout=30)
        wrapper = tmp / 'provider-python'
        wrapper.write_text('#!/bin/sh\nexport OZAGIA_LANGUAGE_AUTOINSTALL=0\nexec "' + str(sys.executable) + '" "$@"\n')
        wrapper.chmod(0o700)
        cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
               '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--symlink', 'usr/bin', '/bin',
               '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--setenv', 'PATH', '/usr/bin',
               '--setenv', 'HOME', '/tmp', '--setenv', 'LC_ALL', 'C.UTF-8', '--setenv', 'OPENSSL_CONF', '/dev/null',
               '--ro-bind', root, '/work', '--ro-bind', packages, '/packages', '--chdir', '/tmp']
        install = '''import os,shutil,sys,runpy
os.environ['PYTHONPATH']='/packages'
shutil.copytree('/work/python','/tmp/client')
sys.path.insert(0,'/packages')
sys.argv=['pip','install','--disable-pip-version-check','--no-index','--no-build-isolation','--no-deps',
          '--no-cache-dir','--target=/tmp/installed','/tmp/client']
runpy.run_module('pip',run_name='__main__')'''
        alias = venv.joinpath('bin/python').readlink().parents[1]
        cmd.extend(['--ro-bind', python, alias, '--ro-bind', venv, venv,
                    '--ro-bind', src / 'src', provider / 'src', '--ro-bind', wrapper, '/provider-python',
                    '--setenv', 'OZAGIA_PYTHON', '/provider-python', '/bin/sh', '-ec',
                    '/provider-python -IB -c "$3"\n/usr/bin/python3 -IB -c "$1" >&2\nexec /usr/bin/python3 -IB -c "$2"',
                    'bridge', install, RUN, 'import ozagia,pathlib; assert pathlib.Path(ozagia.__file__).parent == '
                    + 'pathlib.Path(' + repr(str(provider / 'src/ozagia')) + ')'])
        proc = subprocess.run(cmd, capture_output=True, timeout=120, check=True)
        result = json.loads(proc.stdout)
        matrix.require(CASE in result['passed'])
        return result


def reconcile(previous, result):
    matrix.require(digest(previous) == sdk_tip.RESULT and digest(result) == RESULT)
    prior = previous['both']
    covered = {name for name in prior['passed'] if name.startswith('test_repository_context.')}
    matrix.require([name for name, _ in prior['skipped'] if name == CASE] == [CASE]
                   and result['passed'] == sorted(covered | {CASE}) and CASE not in covered)
    return sorted(name for name, _ in prior['skipped'] if name != CASE)


def summary(key, previous, result):
    remaining = reconcile(previous, result)
    return dict(record=key, revision=sdk_tip.REV, tree=sdk_tip.BOTH, provider=PROVIDER,
                installed=result['version'], passed=len(result['passed']), additional=CASE,
                remaining_skips=remaining, scope='isolated loopback repository context', **matrix.sdk_expiry.LIMITS)


def scope():
    return [PROVIDER, sdk_tip.BOTH, RESULT, digest(Path(__file__).read_text())]


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or stages.get('sdk_tip', {}).get('tracking') != sdk_tip.REV:
        return
    parent = stages['sdk_tip']['record']
    prior = work.results[parent]
    matrix.require(digest(prior) == sdk_tip.RESULT)

    def run():
        queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                     sdk_provider_matrix=stages['sdk_provider_matrix'])
        result = compare(Path(member['root']), work.state, packages, queue)
        reconcile(prior, result)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, parents=[parent], heavy=True)
    if key in work.results:
        stages['sdk_context_bridge'] = summary(key, prior, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    if queue['sdk_tip']['tracking'] != sdk_tip.REV:
        matrix.require(all('sdk_context_bridge' not in source for source in (stages, queue)))
        return
    parent = queue['sdk_tip']['record']
    prior = read(parent, sdk_tip.KIND)
    matrix.require(prior['digest'] == sdk_tip.RESULT)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents={parent: sdk_tip.RESULT}))
    row = read(key, KIND)
    expected = summary(key, prior['result'], row['result'])
    matrix.require(digest(row['scope']) == key and row['digest'] == RESULT and digest(expected)
                   == digest(stages['sdk_context_bridge']) == digest(queue['sdk_context_bridge']))
