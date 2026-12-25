"""Rehearse one reviewed test-only repair against its original held CI result, offline."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import overview_transfer, sdk_events
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot

BASE = '3eb6ad93d5cdb12bed226cd05fdec18e5e0f207c'
REPAIR = '9392073c1d7dc16abe77e8faed1c5c66f86b4278'
TREE = 'eb7833c2d00d67f781fcb2b958a03f921c054189'
PATCH = 'f332a517c53d57b127b38411b1fc6c54ac76c37a8105d941ad1f82bbd8d4f50a'
HOLD = 'c807a90fb77301c600a061085da6477a1beba066433fffe566bb37472889d1ce'
TEST = 'tests/test_github_ci.py::test_ci_completion_routes_once'
CAPACITY = 'tests/test_delivery_capacity.py'
FAILURES = [TEST + '[' + mode + ']' for mode in ('changed', 'conflict', 'held', 'pass', 'pause', 'promote', 'replaced')]
KEY = digest([BASE, REPAIR, TREE, PATCH, HOLD])

# Only the disposable test interpreter sees this missing dependency. The parent's
# capacity monitor and the actual host binaries remain unchanged.
PROBE = '''
import pytest, subprocess, sys
original = subprocess.Popen
class MissingMonitor(original):
    def __init__(self, args, *a, **kw):
        if isinstance(args, list) and args[:5] == ['setpriv','--pdeathsig','TERM','--','inotifywait']:
            args = [*args[:4], '/dev/null/unavailable-monitor', *args[5:]]
        super().__init__(args, *a, **kw)
subprocess.Popen = MissingMonitor
sys.exit(pytest.main(sys.argv[1:]))
'''


def probe(repo, folder, *, repaired):
    result = subprocess.run([sys.executable, '-B', '-c', PROBE, '-q', '-p', 'no:cacheprovider', TEST],
                            cwd=repo, timeout=12, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=dict(PATH='/usr/bin:/bin', HOME=str(folder), PYTHONPATH=str(repo/'src'),
                                     PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', LC_ALL='C.UTF-8'))
    lines = result.stdout.decode().splitlines()
    failures = sorted(line.split()[1] for line in lines if line.startswith('FAILED '))
    if repaired:
        require(result.returncode == 0 and not failures and lines[-1].startswith('8 passed in '))
    else:
        require(result.returncode == 1 and failures == FAILURES and lines[-1].startswith('7 failed, 1 passed in ')
                and b"require(line.strip()==b'Watches established.')" in result.stdout)
    return dict(failed=failures, output=sha256(result.stdout).hexdigest())


def check(held, diagnosis):
    require(digest(held) == HOLD == diagnosis['hold'] and held['revision'] == diagnosis['revision'] == BASE
            and held['run'] == diagnosis['run'] and held['status'] == diagnosis['status'] == 'held'
            and held['repair_authorized'] is diagnosis['repair_authorized'] is False)
    reports = diagnosis['reports']
    require(set(reports) == {str(job['job']) for job in held['jobs']} and len(reports) == 2)
    require(all(row['monitor_startup'] is True and row['failed'] == FAILURES for row in reports.values()))


def git(repo, *args, data=None):
    return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo, input=data,
        env=dict(PATH='/usr/bin:/bin', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                 GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file'), timeout=30, stderr=subprocess.PIPE)


def audit(entries, epoch):
    require(len(entries) == 4)
    for i, (actor, role) in enumerate((('producer', 'writer'), ('checker', 'review'))):
        first, last = entries[i*2:i*2+2]
        require(first['agent'] == last['agent'] == actor and first['role'] == last['role'] == role
                and first['action'] == 'acquire' and last['action'] == 'release'
                and first['request'] == 'claim.'+actor and last['request'] == 'release.'+actor)
        lease = first['result']
        require(lease['graph'] == KEY and lease['scope'] == 'overview.'+KEY and lease['epoch'] == epoch
                and lease['role'] == role and lease['holder']['agent'] == actor
                and lease['revision'] == lease['generation'] == 1
                and last['result'] == dict(action='release', id=lease['id'], revision=1))
    require(entries[0]['result']['id'] != entries[2]['result']['id'])


def worker(folder, controls, actor):
    repo = folder/'checkout'
    start = parse(load(folder/'start.json'))
    require(actor in ('producer', 'checker') and start['key'] == KEY and start['parent'] == os.getppid())
    require(folder.resolve(strict=True) == folder and folder.stat().st_uid == os.geteuid()
            and not folder.stat().st_mode & 0o077)

    def stopped():
        return (start['parent'] != os.getppid() or parse(load(folder/'start.json')) != start or
                any(os.path.lexists(d/k) for d in (controls, controls.parent, folder, folder.parent, repo, repo/'.ozagia')
                    for k in ('STOP', 'PAUSE')))

    def apply(generation, revision):
        require(not stopped() and generation == revision == 1 and repo.resolve(strict=True) == repo)
        require(not git(repo, 'remote') and git(repo, 'rev-parse', 'HEAD').decode().strip() == BASE)
        patch = load(folder/'review.patch')
        require(sha256(patch).hexdigest() == PATCH)
        if actor == 'producer':
            require(not git(repo, 'status', '--porcelain'))
            original = git(repo, 'rev-parse', 'HEAD^{tree}')
            git(repo, 'apply', '--check', '--index', '-', data=patch)
            for reverse in (False, True, False):
                require(not stopped() and time.time_ns()//1000000 + 31000 < lease['expiresAt'])
                git(repo, 'apply', '--index', *(['--reverse'] if reverse else []), '-', data=patch)
                actual = git(repo, 'write-tree')
                require(actual == original if reverse else actual.decode().strip() == TREE)
                require(not git(repo, 'diff', '--name-only'))
            extra = dict(rollback=original.decode().strip(), restored=TREE)
        else:
            require(parse(load(folder/'producer.json'))['pid'] != os.getpid())
            require(git(repo, 'write-tree').decode().strip() == TREE)
            require(not stopped() and time.time_ns()//1000000 + 40000 < lease['expiresAt'])
            extra = dict(probe=probe(repo, folder, repaired=True))
            require(not stopped() and time.time_ns()//1000000 + 26000 < lease['expiresAt'])
            result = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                                     TEST, CAPACITY], cwd=repo, timeout=25, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, env=dict(PATH='/usr/bin:/bin', HOME=str(folder),
                                    PYTHONPATH=str(repo/'src'), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', LC_ALL='C.UTF-8'))
            require(result.returncode == 0 and b'10 passed in ' in result.stdout)
        require(not stopped() and not git(repo, 'diff', '--name-only') and git(repo, 'write-tree').decode().strip() == TREE)
        return dict(pid=os.getpid(), role=actor, tree=TREE, passed=10 if actor=='checker' else None, **extra)

    with sdk_events.owner(repo):
        leases = overview_transfer.participant(folder, KEY, start['epoch'], actor, stopped)
        lease = leases.acquire(overview_transfer.ROLES[actor], 60000, request_id='claim.'+actor)
        try:
            result = leases.fenced(lease, 'stage' if actor=='producer' else 'compare', apply)
            require(time.time_ns()//1000000 < lease['expiresAt'] and not stopped())
        finally:
            leases.release(lease, request_id='release.'+actor)
        require(not stopped())
        return result


def rehearse(source, evidence, folder, controls, lock):
    repo = folder/'checkout'
    fixed = {p: stamp(p) for p in (evidence/'ci-hold.json', evidence/'diagnosis.json')}
    dirs = {d:d.lstat() for d in (source, evidence, folder, folder.parent, controls, controls.parent)}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
        require(not any(os.path.lexists(d/k) for d in (*dirs, repo, repo/'.ozagia', source/'.ozagia') for k in ('STOP','PAUSE')))
        require(all(p.resolve(strict=True) == p and stamp(p) == identity for p, identity in fixed.items()))
        require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)

    guard()
    with sdk_events.owner(folder), capacity_slot(lock, folder, controls, True):
        guard()
        require(not any(folder.is_relative_to(d) or d.is_relative_to(folder) for d in (source, evidence, controls)))
        held = parse(load(evidence/'ci-hold.json'))['held']
        diagnosis = parse(load(evidence/'diagnosis.json'))
        check(held, diagnosis)
        require(git(source, 'show', '-s', '--format=%P %T', REPAIR).decode().split() == [BASE, TREE])
        patch = git(source, 'diff', '--full-index', '--no-ext-diff', '--no-textconv', '--no-renames', BASE, REPAIR)
        require(sha256(patch).hexdigest() == PATCH)
        done = folder/'result.json'
        if not os.path.lexists(done):
            require(not any(folder.iterdir()))
            start = dict(key=KEY, epoch=time.time_ns()//1000000, parent=os.getpid(), diagnosis=digest(diagnosis))
            retain(folder, 'start.json', json.dumps(start).encode(), guard)
            retain(folder, 'review.patch', patch, guard)
            git(folder, 'init', '-q', '--template=', 'checkout')
            guard()
            git(repo, 'fetch', '-q', '--no-tags', '--depth=1', str(source), BASE)
            git(repo, 'checkout', '-q', '--detach', BASE)
            guard()
            baseline = probe(repo, folder, repaired=False)
            require(not git(repo, 'status', '--porcelain'))
            retain(folder, 'baseline.json', json.dumps(baseline).encode(), guard)
            for actor in ('producer', 'checker'):
                guard()
                raw = subprocess.check_output([sys.executable, '-IB', '-m', 'ozagia.integrations.ozma.delivery_rehearsal',
                    folder, controls, actor], cwd=folder, timeout=55, env=dict(PATH='/usr/bin:/bin', HOME=str(folder)))
                retain(folder, actor+'.json', raw, guard)
        guard()
        start = parse(load(folder/'start.json'))
        require(start['key'] == KEY and start['diagnosis'] == digest(diagnosis) and load(folder/'review.patch') == patch)
        writer, reader = [parse(load(folder/(n+'.json'))) for n in ('producer','checker')]
        require(writer['pid'] != reader['pid'] and writer['tree'] == reader['tree'] == TREE and reader['passed'] == 10
                and writer['role'] == 'producer' and reader['role'] == 'checker')
        require(repo.resolve(strict=True) == repo and not git(repo, 'remote') and not git(repo, 'diff','--name-only')
                and not git(repo, 'ls-files', '--others', '--exclude-standard')
                and not os.path.lexists(repo/'.git/objects/info/alternates'))
        require(git(repo, 'rev-parse', 'HEAD').decode().strip() == BASE and
                git(repo, 'diff', '--cached', '--full-index', '--no-renames', BASE) == patch)
        db = folder/'roles.sqlite'
        require(db.resolve(strict=True) == db and not os.path.lexists(folder/'roles.sqlite-journal')
                and not os.path.lexists(folder/'roles.sqlite-wal'))
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True)) as conn:
            entries = [json.loads(r) for r, in conn.execute('SELECT ref FROM delta_ledger ORDER BY seq')]
            require(conn.execute('SELECT role,generation,lease FROM role_current ORDER BY role').fetchall() ==
                    [('review',1,None), ('writer',1,None)])
        audit(entries, start['epoch'])
        baseline = parse(load(folder/'baseline.json'))
        require(baseline['failed'] == FAILURES and reader['probe']['failed'] == []
                and writer['rollback'] == git(repo, 'rev-parse', BASE+'^{tree}').decode().strip()
                and writer['restored'] == TREE)
        row = dict(scope='offline repair rehearsal', hold=HOLD, tree=TREE, writer=writer, checker=reader, baseline=baseline,
                   ledger=digest(entries), vacant=True, publication_authorized=False, dispatch_authorized=False,
                   approval=None, acceptance=None, live_handover=False)
        data = json.dumps(row, sort_keys=True).encode()
        if not os.path.lexists(done):
            retain(folder, done.name, data, guard)
        require(load(done) == data)
        guard()
        return row


if __name__ == '__main__':
    print(json.dumps(worker(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])))
