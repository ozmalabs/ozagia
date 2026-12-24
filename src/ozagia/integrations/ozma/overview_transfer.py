"""Transfer one private repair ref between local workers. No upstream writes."""

from contextlib import closing
import json
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from . import overview_bundle, overview_integration, sdk_events
from ._authority_sdk.delta_role_lease import RoleLeases
from .local_authority import digest, require
from .role_session import RoleSession

REF = 'refs/ozagia/overview'
ROLES = {'producer': 'writer', 'successor': 'writer', 'checker': 'review'}


def follow(root, folder, event, controls, checkpoint):
    """Keep the verified local result with its source evidence for the transfer drill."""
    folder = Path(folder).absolute()
    proof = event['overview_integration']
    require(proof['status'] == 'matched' and proof['published'] is False)
    raw = json.dumps(dict(ozagia=event['ozagia'], overview_integration=proof), sort_keys=True,
                     allow_nan=False).encode()
    with sdk_events.owner(folder):
        filename = overview_integration.merge_tests.retain(folder, raw, checkpoint)
    pin = overview_integration.sha256(raw).hexdigest()
    result = transfer(root, folder, folder / filename, pin, controls, checkpoint)
    return dict(result, input_report=filename, input_sha256=pin)


def participant(folder, key, epoch, name, stopped):
    scope = 'overview.' + key
    end = epoch + 900000
    registry = dict(scope=scope, graph=key, epoch=epoch, maxTtl=60000, expiresAt=end,
                    sessions={n: dict(agent=n, expiresAt=end) for n in ROLES},
                    agents={n: dict(controller='mock.' + n, parents=[], generation=0,
                                    roles=[role], expiresAt=end) for n, role in ROLES.items()})
    session = RoleSession(scope=scope, authenticated=lambda: name, registry=lambda: registry,
                          checkpoint=lambda: digest(registry))
    return RoleLeases(folder / 'roles.sqlite', scope=scope, authenticate=session.agent,
                      policy=lambda: dict(session.control(), scope=scope,
                                          roles=dict(writer=['stage'], review=['compare']),
                                          conflicts=[['writer', 'review']]),
                      eligible=session.eligible, stopped=stopped)


def step(folder, key, epoch, phase, base, commit, tree, controls):
    repo = folder / 'private.git'
    actor = {'stage': 'producer', 'exclude': 'successor', 'release': 'producer',
             'claim': 'successor', 'stale': 'producer', 'rollback': 'successor',
             'restore': 'successor', 'finish': 'successor', 'verify': 'checker'}[phase]

    def stopped():
        return any(os.path.lexists(d / k) for d in (folder, folder.parent, repo, controls)
                   for k in ('STOP', 'PAUSE'))

    require(not stopped() and folder.resolve(strict=True) == folder and repo.resolve(strict=True) == repo
            and folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)
    require(key == digest([base, commit, tree]) and all(re.fullmatch('[a-f0-9]{40}', v) for v in (base, commit, tree)))
    require(epoch <= time.time_ns() // 1000000 < epoch + 900000)
    leases = participant(folder, key, epoch, actor, stopped)

    def claim():
        return leases.acquire(ROLES[actor], 60000, request_id='claim.' + actor)

    if phase == 'exclude':
        try:
            claim()
        except PermissionError:
            require(not stopped())
            return 'excluded'
        raise ValueError('overlapping writer')
    lease = claim()
    require(lease['generation'] == (2 if actor == 'successor' else 1))
    if phase in ('release', 'finish'):
        return leases.release(lease, request_id='release.' + actor)['action']

    def git(*args):
        require(not stopped())
        return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args],
                                       cwd=repo, timeout=15, stderr=subprocess.PIPE,
                                       env=dict(PATH='/usr/bin:/bin', GIT_CONFIG_GLOBAL=os.devnull,
                                                GIT_CONFIG_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1',
                                                GIT_ALLOW_PROTOCOL='file')).decode().strip()

    def apply(generation, revision):
        require(revision == 1 and git('rev-parse', '--is-bare-repository') == 'true'
                and not git('remote') and not os.path.lexists(repo / 'objects/info/alternates'))
        require(git('show', '-s', '--format=%H %P %T', commit).split() == [commit, base, tree])
        require(git('diff', '--no-renames', '--name-only', base, commit) == overview_bundle.TARGET)
        old, new = {'stage': ('0' * 40, commit), 'rollback': (commit, base),
                    'restore': (base, commit)}.get(phase, (commit, commit))
        if old != new:
            require(time.time_ns() // 1000000 + 16000 < lease['expiresAt'])
            git('update-ref', '--no-deref', '--create-reflog', REF, new, old)
        require(git('rev-parse', REF) == new)
        return [generation, new]

    if phase == 'stale':
        try:
            leases.fenced(lease, 'stage', lambda *_: None)
        except PermissionError:
            require(not stopped())
            return 'fenced'
        raise ValueError('old writer still active')
    result = leases.fenced(lease, 'compare' if actor == 'checker' else 'stage', apply)
    if actor == 'checker':
        leases.release(lease, request_id='release.checker')
    return result


def audit(folder, key, base, commit):
    for path in (folder / 'roles.sqlite', folder / 'private.git/logs' / REF):
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    # A read-only WAL connection still writes SQLite shared memory. Only
    # inspect a settled ledger, never ignore an outstanding transaction.
    def settled():
        from ozagia.core.consumer_intake import stamp
        database = folder / 'roles.sqlite'
        wal = folder / 'roles.sqlite-wal'
        require(not os.path.lexists(folder/'roles.sqlite-journal'))
        if os.path.lexists(wal):
            require(wal.resolve(strict=True)==wal and wal.is_file() and wal.stat().st_size==0)
        return stamp(database),stamp(wal),stamp(folder/'roles.sqlite-shm')

    before=settled()
    with closing(sqlite3.connect((folder / 'roles.sqlite').as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        rows = [json.loads(raw) for raw, in db.execute('SELECT ref FROM delta_ledger ORDER BY seq')]
        current = db.execute('SELECT scope,role,generation,lease FROM role_current ORDER BY role').fetchall()
        requests = {k: json.loads(v) for k, v in db.execute('SELECT request,result FROM role_requests')}
    require(settled()==before)
    scope = 'overview.' + key
    require(current == [(scope, 'review', 1, None), (scope, 'writer', 2, None)])
    require([(r['agent'], r['role'], r['action']) for r in rows] == [
        (actor, role, action) for actor, role in ROLES.items() for action in ('acquire', 'release')])
    require(requests == {row['request']:row['result'] for row in rows} and len(requests) == 6)
    require(len({row['result']['epoch'] for row in rows[::2]}) == 1)
    for start, end in zip(rows[::2], rows[1::2]):
        lease = start['result']
        require(lease['scope'] == scope and lease['holder']['agent'] == start['agent']
                and lease['role'] == start['role'] and lease['generation'] == (2 if start['agent']=='successor' else 1)
                and lease['revision'] == 1 and end['result'] == dict(action='release',id=lease['id'],revision=1))
    history = (folder / 'private.git/logs' / REF).read_text().splitlines()
    require([line.split()[:2] for line in history] == [['0' * 40, commit], [commit, base], [base, commit]])
    return dict(transitions=len(rows), effects=len(history), vacant=True, ledger=digest(rows))


def transfer(root, folder, report, pin, controls, checkpoint, *, replay_only=False):
    """A verified, unmodified source checkout and a separately pinned listener report are required."""
    root = Path(root).absolute()
    folder = Path(folder).absolute()
    controls = Path(controls).absolute()
    require(folder.resolve(strict=True) == folder and controls.resolve(strict=True) == controls and controls.is_dir())
    identities = {p: p.lstat() for p in (root, folder, controls)}

    def guard():
        checkpoint()
        require(all(os.path.samestat(p.lstat(), info) for p, info in identities.items()))
        require(not any(os.path.lexists(d / k) for d in (folder, controls, Path(root), Path(root) / '.ozagia')
                        for k in ('STOP', 'PAUSE')))

    raw, recheck = overview_integration.pinned_report(report, pin, guard)
    event = json.loads(raw, object_pairs_hook=overview_integration.unique)
    proof = event['overview_integration']
    require(proof['status'] == 'matched' and re.fullmatch('[0-9a-f]{64}',proof['report_sha256'])
            and proof['report_file'] == proof['report_sha256'] + '-tests.json')
    result = overview_integration.verify(root, report, pin, folder, guard,
        replay=(folder / proof['report_file'], proof['report_sha256']))
    require(all(result[k] == proof[k] for k in ('base', 'revision', 'tree', 'inventory', 'tests')))
    base, commit, tree = (result[k] for k in ('base', 'revision', 'tree'))
    key = digest([base, commit, tree])
    target = folder / ('transfer-' + key)
    with sdk_events.owner(folder), sdk_events.owner(root):
        recheck()
        reuse = os.path.lexists(target)
        require(reuse or not replay_only)
        if not reuse:
            target.mkdir(mode=0o700)
        require(target.resolve(strict=True) == target and target.stat().st_uid == os.geteuid()
                and not target.stat().st_mode & 0o077)
        repo = target / 'private.git'
        def current():
            recheck()
            require(not any(os.path.lexists(d / k) for d in (target, repo) for k in ('STOP','PAUSE')))
            require(overview_integration.original(root, 'rev-parse', 'HEAD').decode().strip() == base
                    and not overview_integration.original(root, 'status', '--porcelain'))
        current()
        if not reuse:
            bundle = event['ozagia']['overview_bundle']
            data, check_bundle = overview_integration.pinned_report(folder / bundle['bundle'], bundle['sha256'], guard)
            with (target / 'repair.bundle').open('xb') as output:
                output.write(data)
            env = dict(PATH='/usr/bin:/bin', HOME=str(target), GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file', GIT_NO_REPLACE_OBJECTS='1')
            for args in (['init', '--bare', '-q', '--template=', str(repo)],
                         ['-C', str(repo), 'fetch', '-q', '--no-tags', '--depth=1', str(root), base],
                         ['-C', str(repo), 'fetch', '-q', '--no-tags', str(target / 'repair.bundle'), overview_bundle.REF]):
                current()
                check_bundle()
                subprocess.check_call(['git', '-c', 'core.hooksPath=/dev/null', *args], env=env, timeout=90)
            epoch = time.time_ns() // 1000000
            phases = {}
            for phase in ('stage', 'exclude', 'release', 'claim', 'stale', 'rollback', 'restore', 'finish', 'verify'):
                current()
                check_bundle()
                cmd = [sys.executable, '-IB', '-m', __spec__.name, str(target), key, str(epoch), phase,
                       base, commit, tree, str(controls)]
                phases[phase] = json.loads(subprocess.check_output(cmd, cwd=target, env=env, timeout=45))
            recheck()
            with (target / 'phases.json').open('x') as f:
                json.dump(phases, f)
        recheck()
        require((target / 'phases.json').is_file() and not (target / 'phases.json').is_symlink())
        phases = json.loads((target / 'phases.json').read_bytes(), object_pairs_hook=overview_integration.unique)
        require(phases == dict(stage=[1, commit], exclude='excluded', release='release', claim=[2, commit],
                stale='fenced', rollback=[2, base], restore=[2, commit], finish='release', verify=[1, commit]))
        require(repo.resolve(strict=True) == repo and not overview_integration.original(repo, 'remote')
                and not os.path.lexists(repo / 'objects/info/alternates'))
        require(overview_integration.original(repo, 'rev-parse', REF).decode().strip() == commit)
        require(overview_integration.original(repo, 'show', '-s', '--format=%H %P %T', commit).decode().split()
                == [commit, base, tree])
        checked = audit(target, key, base, commit)
        current()
        return dict(checked, revision=commit, tree=tree, scope=key, reused=reuse, provider='local-mock',
                    approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def stage_review(root,folder,report,pin,controls,checkpoint,destination):
    """Stage the verified repair for supervised review in an isolated local checkout."""
    from ozagia.core.consumer_intake import load,parse
    from ozagia.core.project_backup import _publish_no_replace
    import tempfile
    root,folder,report,controls,destination=[Path(p).absolute() for p in
                                           (root,folder,report,controls,destination)]
    require(destination.resolve(strict=True)==destination and destination.name!='ozagia')
    for other in (root,folder,controls,report.parent):
        require(destination!=other and destination not in other.parents and other not in destination.parents)
    info=destination.lstat()
    target=destination/'ozagia'
    def guard():
        checkpoint()
        now=destination.lstat()
        require(destination.resolve(strict=True)==destination and os.path.samestat(info,now)
                and now.st_uid==os.geteuid() and not now.st_mode&0o077)
        require(not any(os.path.lexists(d/n) for d in (destination,target,target/'.ozagia',controls,controls.parent,
                        root,root/'.ozagia',folder,report.parent) for n in ('STOP','PAUSE')))
    guard()
    with sdk_events.owner(destination):
        raw,stable=overview_integration.pinned_report(report,pin,guard)
        event=json.loads(raw,object_pairs_hook=overview_integration.unique)
        saved=event['overview_transfer']
        proof=event['overview_integration']
        checked=transfer(root,folder,report,pin,controls,stable,replay_only=True)
        require(checked['reused'] and all(saved[k]==v for k,v in checked.items() if k!='reused'))
        require(checked['vacant'] and checked['effects']==3 and checked['transitions']==6)
        scope=checked['scope']
        source=folder/('transfer-'+scope)/'private.git'
        base=proof['base']
        head=checked['revision']
        tree=checked['tree']
        record=dict(scope=scope,base=base,head=head,tree=tree,report=pin,ledger=checked['ledger'],
                    inventory=proof['inventory'],tests=proof['tests'],published=False,approval=None,
                    acceptance=None,dispatch_authorized=False)
        def current():
            stable()
            require(source.resolve(strict=True)==source and not any(os.path.lexists(d/n) for d in
                    (source,source.parent) for n in ('STOP','PAUSE')))
            require(overview_integration.original(root,'rev-parse','HEAD').decode().strip()==base)
            require(overview_integration.original(source,'rev-parse',REF).decode().strip()==head)
        def git(path,*args):
            current()
            return subprocess.check_output(['git','-c','core.hooksPath=/dev/null',*args],cwd=path,
                env=dict(PATH='/usr/bin:/bin',HOME=str(destination),GIT_CONFIG_NOSYSTEM='1',
                         GIT_CONFIG_GLOBAL=os.devnull,GIT_ALLOW_PROTOCOL='file',GIT_NO_REPLACE_OBJECTS='1',
                         GIT_OPTIONAL_LOCKS='0'),timeout=90,stderr=subprocess.PIPE).decode().strip()
        def validate(path):
            current()
            require(path.resolve(strict=True)==path and (path/'.git').resolve(strict=True)==path/'.git'
                    and (path/'.git').is_dir() and not os.path.lexists(path/'.git/objects/info/alternates'))
            require(not git(path,'remote') and not git(path,'status','--porcelain','--untracked-files=all'))
            require(git(path,'show','-s','--format=%H %P %T','HEAD').split()==[head,base,tree])
            require(git(path,'rev-parse','--abbrev-ref','HEAD')=='HEAD'
                    and git(path,'diff','--no-renames','--name-only',base,head)==overview_bundle.TARGET)
            require(git(path,'merge-base',event['ozagia']['base'],head)==event['ozagia']['base'])
            require(parse(load(path/'.git/ozagia-stage.json'))==record)
            current()
        reused=os.path.lexists(target)
        if not reused:
            require(not any(destination.iterdir()))
            with tempfile.TemporaryDirectory(dir=destination) as tmp:
                work=Path(tmp)/'ozagia'
                work.mkdir(mode=0o700)
                git(work,'init','-q','--template=')
                git(work,'fetch','--no-tags',str(root),base)
                bundle=source.parent/'repair.bundle'
                require(bundle.resolve(strict=True)==bundle and bundle.is_file())
                require(git(work,'bundle','list-heads',str(bundle)).split()==[head,overview_bundle.REF])
                git(work,'fetch','--no-tags',str(bundle),overview_bundle.REF)
                require(git(work,'rev-parse','FETCH_HEAD')==head)
                git(work,'checkout','-q','--detach',head)
                with (work/'.git/ozagia-stage.json').open('x') as out:
                    json.dump(record,out,sort_keys=True)
                    out.flush()
                    os.fsync(out.fileno())
                validate(work)
                _publish_no_replace(work,target)
                fd=os.open(destination,os.O_DIRECTORY|os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        require(list(destination.iterdir())==[target])
        validate(target)
        return dict(record,reused=reused,path=str(target))


def reconcile(root, folder, report, pin, controls, checkpoint, merged):
    """Match a completed private drill to the verified merged tree and inventory."""
    raw, recheck = overview_integration.pinned_report(report, pin, checkpoint)
    event = json.loads(raw, object_pairs_hook=overview_integration.unique)
    proof = event['overview_integration']
    saved = event['overview_transfer']
    local = merged['local_tests']
    require(merged['integration']=='matched' and merged['passed'] is True and local['status']=='matched'
            and merged['merge']==local['merge'] and local['base']==event['ozagia']['base']
            and merged['revision']==local['head']==saved['revision']==proof['revision']
            and merged['tree']==local['tree']==saved['tree']==proof['tree']
            and local['inventory']==proof['inventory'] and local['passed']==proof['tests'])
    key = digest([proof['base'],proof['revision'],proof['tree']])
    require(saved['scope']==key)
    checked = transfer(root,folder,report,pin,controls,recheck,replay_only=True)
    recheck()
    require(checked['reused'] and all(saved[k]==v for k,v in checked.items() if k!='reused'))
    return dict(checked,status='matched',merge=merged['merge'],inventory=local['inventory'],
                report_sha256=pin,tests=local['passed'],capture=merged['capture_digest'])


if __name__ == '__main__' and sys.argv[1:2] == ['--transfer']:
    _, root, folder, report, pin, controls, lock = sys.argv[1:]
    with Path(lock).open('rb') as capacity:
        fcntl.flock(capacity, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def checkpoint():
            require(os.path.samestat(Path(lock).lstat(), os.fstat(capacity.fileno())))

        print(json.dumps(transfer(root, folder, report, pin, controls, checkpoint)))
elif __name__ == '__main__':
    folder, key, epoch, phase, base, commit, tree, controls = sys.argv[1:]
    print(json.dumps(step(Path(folder), key, int(epoch), phase, base, commit, tree, Path(controls))))
