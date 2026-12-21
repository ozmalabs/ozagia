"""Exercise the reviewed SDK's local dispatcher on disposable engineering effects."""
from hashlib import sha256
import json
from pathlib import Path
import select
import shutil
import sqlite3
import subprocess
import tempfile

from ozagia.core import migration_delivery, sdk_optional, sdk_provider_matrix as matrix, sdk_range, sdk_successors
from ozagia.core.work_generation import digest

KIND = 'sdk-local-dispatch-v1'
RESULT = 'cb3f9aeeeaf32593fc45a1dd1539672bf2551de42d5d33d1eb7d5ece44e247e6'
REV = 'c307e20ddf6c703d2e615994fd41259444d79852'
BASE = 'c4fb2cb1e7c448ce39e458307416beeb5f4886f7'
TREE = 'a9ea73bdb8eb32ff186a560e46a7c7dd4f06ce66'
CHECK = '8b32093d6b618edee738c32928f62c90c1ec755130c24a56abe87fb18578d6fd'
FULL = '3a6c3f2d201ca040eddb8d00274c43ed6d982ec15d99889b82995f3ad4f89ca5'
NODES = ('apply', 'verify', 'consume')
PHASES = ('forward', 'reopen', 'reverse', 'recheck')
WORKER = '''import sys,json
sys.path.insert(0,'/source/python')
from ozma_sdk.delta_dispatch import Dispatch
from ozma_sdk.delta_lease import Leases
phase=sys.argv[1]
recipe=json.loads(sys.stdin.readline())
path='/state/local.db'
leases=Leases(path)
ttl=180_000_000_000
job=Dispatch(path,recipe,leases,owner=phase,ttl_ns=ttl)
other=Dispatch(path,recipe,Leases(path),owner='contender',ttl_ns=ttl)
undo=phase in ('reverse','recheck')
def effect(name,scope,lease):
    try: other.leases.acquire(scope,'contender',ttl)
    except ValueError as exc:
        if 'already has an active lease' not in str(exc): raise
    else: raise ValueError('duplicate grant')
    try: other.run({key:forbidden for key in recipe['nodes']})
    except BlockingIOError: pass
    else: raise ValueError('concurrent workflow')
    print(json.dumps([name,scope,lease.owner,lease.fence]),flush=True)
    if sys.stdin.readline()!='done\\n': raise ValueError('effect not confirmed')
    return True
def forbidden(*args):raise ValueError('unexpected replay')
handlers={name:(lambda scope,lease,n=name:effect(n,scope,lease)) for name in recipe['nodes']}
if phase in ('reopen','recheck'):handlers={name:forbidden for name in handlers}
if undo: result=job.compensate({'reverse-'+k:v for k,v in handlers.items()})
else: result=job.run(handlers)
if phase=='recheck':
    try:job.run(handlers)
    except ValueError as exc:
        if str(exc)!='forward execution closed':raise
    else:raise ValueError('forward reopened')
print(json.dumps(result),flush=True)'''


def expected(phase):
    if phase in ('reopen', 'recheck'):
        return []
    reverse = phase == 'reverse'
    return [[name, 'private-sdk:' + name, phase, 2 if reverse else 1]
            for name in (reversed(NODES) if reverse else NODES)]


def validate(events):
    matrix.require(digest(events) == digest({phase: expected(phase) for phase in PHASES}))


def dispatch(source, state, phase, effect):
    recipe = dict(schema='org.ozma.delta-workflow/1', run=REV, nodes={
        name: dict(scope='private-sdk:' + name, parents=list(NODES[max(0, i-1):i]),
                   forward=name, compensate='reverse-' + name) for i, name in enumerate(NODES)})
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--ro-bind', source, '/source',
           '--bind', state, '/state', '--chdir', '/tmp', '/usr/bin/python3', '-IB', '-c', WORKER, phase]
    events = []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
        def receive():
            if not select.select([proc.stdout], [], [], 30)[0]:
                raise TimeoutError('SDK dispatch did not respond')
            return json.loads(proc.stdout.readline(4096))

        try:
            proc.stdin.write(json.dumps(recipe).encode() + b'\n')
            for request in expected(phase):
                event = receive()
                matrix.require(digest(event) == digest(request))
                db = sqlite3.connect((state / 'local.db').as_uri() + '?mode=ro', uri=True)
                try:
                    active = db.execute('SELECT scope,owner,fence FROM active_leases').fetchall()
                    matrix.require(active == [tuple(request[1:])])
                finally:
                    db.close()
                effect(event[0], phase == 'reverse')
                events.append(event)
                proc.stdin.write(b'done\n')
            status = 'compensated' if phase in ('reverse', 'recheck') else 'succeeded'
            matrix.require(receive() == dict.fromkeys(NODES, status) and proc.wait(timeout=15) == 0
                           and not proc.stdout.read())
        finally:
            if proc.poll() is None:
                proc.kill()
    db = sqlite3.connect((state / 'local.db').as_uri() + '?mode=ro', uri=True)
    try:
        matrix.require(db.execute('SELECT count(*) FROM active_leases').fetchone() == (0,))
        fences = dict(db.execute('SELECT scope,fence FROM lease_fences'))
        matrix.require(fences == {'private-sdk:' + n: 2 if status == 'compensated' else 1 for n in NODES})
    finally:
        db.close()
    return events


def run(repo, state, queue, packages, original):
    matrix.require(matrix.current(state, queue) and matrix.sdk_lease_review.current(state, queue))
    patches = [matrix._read(state, queue[name]['file']) for name in ('lease_review', 'sdk_provider_matrix')]
    matrix.require([sha256(p).hexdigest() for p in patches] == [matrix.sdk_lease_review.PATCH, matrix.PATCH])
    selected = sdk_successors.selection(sdk_successors.SECOND, original) + [
        'conformance/suites/python/test_delta_' + k + '.py' for k in 'blocks graph_sync history renew word_patch xlsx'.split()]
    results = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        root, local, source = tmp / 'sdk', tmp / 'state', tmp / 'engine'
        root.mkdir()
        local.mkdir()
        extra = tmp / 'extra'
        home = Path.home()
        subprocess.run([home / '.local/bin/uv', '--no-config', 'pip', 'install', '--offline', '--no-build',
                        '--no-deps', '--link-mode', 'copy', '--python', '/usr/bin/python3', '--target', extra,
                        *sdk_optional.PINS], cwd=tmp, env=dict(HOME=str(home), PATH='/usr/bin', TMPDIR=str(tmp)),
                       capture_output=True, timeout=60, check=True)
        sdk_optional.verify(extra)
        merged = shutil.copytree(packages, tmp / 'packages', symlinks=True)
        matrix.require(not any(p.is_symlink() for p in merged.rglob('*')))
        for package in extra.iterdir():
            if package.is_dir() and package.name != 'bin':
                shutil.copytree(package, merged / package.name)
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(tmp))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        def check(tree):
            matrix.require(git('write-tree') == tree and not git('diff', '--name-only')
                           and not git('ls-files', '--others'))

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), REV)
        git('checkout', '--detach', REV)
        matrix.require(git('rev-parse', 'HEAD^') == sdk_successors.SECOND and not git('remote'))
        check(BASE)
        shutil.copytree(root / 'python', source / 'python')

        def effect(name, undo):
            if name == 'apply':
                check(TREE if undo else BASE)
                for patch in (reversed(patches) if undo else patches):
                    git('apply', '--index', '--reverse' if undo else '--whitespace=error', '-', data=patch)
                check(BASE if undo else TREE)
                return
            check(TREE)
            if not undo:
                files = ['conformance/suites/python/test_delta_lease.py', sdk_range.TEST] if name == 'verify' else selected
                result = sdk_range.selected_tests(root, merged, files, repaired=True)
                matrix.require(digest(result) == (CHECK if name == 'verify' else FULL))
                results[name] = result
            check(TREE)

        events = {}
        for phase in PHASES:
            events[phase] = dispatch(source, local, phase, effect)
            check(TREE if phase in ('forward', 'reopen') else BASE)
        validate(events)
    return dict(events=events, **results)


def scope():
    return [REV, BASE, TREE, RESULT, digest(Path(__file__).read_text())]


def summary(key, result):
    validate(result['events'])
    matrix.require(digest(result) == RESULT and digest(result['verify']) == CHECK and digest(result['consume']) == FULL)
    return dict(record=key, revision=REV, tree=TREE, restored=BASE, events=result['events'],
                focused_passed=15, suite_passed=253, skipped=result['consume']['skipped'],
                scope='disposable SDK Dispatch and SQLite only', **matrix.sdk_expiry.LIMITS)


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_authority' not in stages:
        return
    source = stages['sdk_range']['record']
    parent = stages['sdk_authority']['record']
    matrix.require(digest(work.results[source]) == sdk_range.RESULT
                   and digest(work.results[parent]) == sdk_successors.PINS[sdk_successors.SECOND][-1])
    queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                 sdk_provider_matrix=stages['sdk_provider_matrix'])
    key = work.add('ozma-sdk', KIND, scope(), lambda: run(Path(member['root']), work.state, queue, packages,
                                                        work.results[source]['selected']),
                   parents=[source, parent], heavy=True)
    if key in work.results:
        stages['sdk_local_dispatch'] = summary(key, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    parents = {}
    for name, kind, pin in [('sdk_range', sdk_range.KIND, sdk_range.RESULT),
                            ('sdk_authority', sdk_successors.KIND, sdk_successors.PINS[sdk_successors.SECOND][-1])]:
        key = queue[name]['record']
        row = read(key, kind)
        matrix.require(row['digest'] == digest(row['result']) == pin)
        parents[key] = pin
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents=parents))
    row = read(key, KIND)
    matrix.require(digest(row['scope']) == key and row['digest'] == RESULT and digest(summary(key, row['result']))
                   == digest(stages['sdk_local_dispatch']) == digest(queue['sdk_local_dispatch']))
