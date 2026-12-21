"""Compare interrupted local SDK writes on either side of the provider commit."""
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tarfile
import tempfile

from ozagia.core import migration_delivery, sdk_local_dispatch, sdk_provider_matrix as matrix
from ozagia.core.work_generation import digest

KIND = 'sdk-lost-ack-v1'
RESULT = '50b5433a0580fcdd9d4a5eebe84a6a00d82c2ca92d1a6b86ef8619483608a4da'
REV = '88827c635b10607c96fa1e627b8104a397d89c3e'
ARCHIVE = '3fe6d2b73efb19e1833937638ae31257c235ea4fa7ddbba8ee564b460b217229'
FILES = ['python/ozma_sdk/' + name + '.py' for name in
         '__init__ delta_dispatch delta_lease delta_provider delta_recipe delta_workflow infra_lock'.split()]
PENDING = {'publish': 'running', 'consume': 'pending'}
WORKER = '''import hashlib,json,os,sys
sys.path.insert(0,'/source/python')
from ozma_sdk.delta_dispatch import Dispatch
from ozma_sdk.delta_lease import Leases
from ozma_sdk.delta_provider import FencedBlob
phase,window=sys.argv[1:]
body=sys.stdin.buffer.read()
scope='private-review:s3'
clock=[100]
leases=Leases('/state/grants.db',clock=lambda:clock[0])
target=FencedBlob('/state/target.db',leases)
recipe={'schema':'org.ozma.delta-workflow/1','run':'patch-transfer','nodes':{
    'publish':dict(scope=scope,parents=[],forward='write',compensate='undo'),
    'consume':dict(scope='private-review:reader',parents=['publish'],forward='read',compensate='forget')}}
dispatch=Dispatch('/state/work.db',recipe,leases,owner=phase,ttl_ns=10)
def forbidden(*args):raise RuntimeError('unexpected invocation')
def write(name,lease):
    if lease.fence!=1 or name!=scope:raise RuntimeError('wrong grant')
    if window=='before':os._exit(41)
    if target.put(scope,0,body,lease)!=(1,hashlib.sha256(body).hexdigest()):raise RuntimeError('write mismatch')
    os._exit(42)
if phase=='writer':
    dispatch.run({'write':write,'read':forbidden})
    raise RuntimeError('interruption missing')
def held():
    result=dispatch.run({'write':forbidden,'read':forbidden})
    if result!={'publish':'running','consume':'pending'}:raise RuntimeError('ambiguous effect replay')
    return result
held()
clock[0]=109
try:leases.acquire(scope,phase,10)
except ValueError as error:
    if 'already has an active lease' not in str(error):raise
else:raise RuntimeError('premature takeover')
clock[0]=110
successor=leases.acquire(scope,phase,10)
if successor.fence!=2:raise RuntimeError('invalid fence')
try:
    held()
    if target.read(scope)!=((0,None) if window=='before' else (1,body)):
        raise RuntimeError('provider mismatch')
finally:leases.release(successor)
print(json.dumps(held()))'''


def summary(key, result):
    matrix.require(digest(result) == RESULT)
    return dict(record=key, revision=REV, patch=matrix.PATCH, windows=result,
                scope='disposable SQLite and synthetic clock', status='operator_reconciliation_required',
                **matrix.sdk_expiry.LIMITS)


def scope():
    return [REV, ARCHIVE, RESULT, matrix.PATCH, digest(Path(__file__).read_text())]


def register(work, stages, member):
    if work.snapshot != migration_delivery.V76 or 'sdk_local_dispatch' not in stages:
        return
    parent = stages['sdk_local_dispatch']['record']
    export = stages['sdk_provider_matrix']['record']
    matrix.validate(work.results[export])
    matrix.require(digest(work.results[parent]) == sdk_local_dispatch.RESULT)
    queue = dict(snapshot=work.snapshot, sdk_provider_matrix=stages['sdk_provider_matrix'])
    key = work.add('ozma-sdk', KIND, scope(), lambda: run(Path(member['root']), work.state, queue),
                   parents=[parent, export], heavy=True)
    if key in work.results:
        stages['sdk_lost_ack'] = summary(key, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    parents = {}
    for name, module in [('sdk_local_dispatch', sdk_local_dispatch), ('sdk_provider_matrix', matrix)]:
        key = queue[name]['record']
        row = read(key, module.KIND)
        matrix.require(row['digest'] == digest(row['result']) == module.RESULT)
        parents[key] = module.RESULT
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents=parents))
    row = read(key, KIND)
    matrix.require(digest(row['scope']) == key and row['digest'] == RESULT and digest(summary(key, row['result']))
                   == digest(stages['sdk_lost_ack']) == digest(queue['sdk_lost_ack']))


def rows(state, name, query):
    db = sqlite3.connect((state / (name + '.db')).as_uri() + '?mode=ro', uri=True)
    try:
        return db.execute(query).fetchall()
    finally:
        db.close()


def readback(state, window, patch, released):
    scope = 'private-review:s3'
    nodes = rows(state, 'work', 'SELECT name,status FROM workflow_nodes')
    grants = rows(state, 'grants', 'SELECT scope,owner,fence,expires_ns FROM active_leases')
    fences = rows(state, 'grants', 'SELECT scope,fence FROM lease_fences')
    objects = rows(state, 'target', 'SELECT scope,version,fence,body FROM fenced_blob')
    matrix.require(len(nodes) == 2 and dict(nodes) == PENDING
                   and grants == ([] if released else [(scope, 'writer', 1, 110)])
                   and fences == [(scope, 2 if released else 1)]
                   and objects == ([] if window == 'before' else [(scope, 1, 1, patch)]))
    return dict(nodes=dict(nodes), active=len(grants), fence=fences[0][1], version=len(objects),
                body=sha256(objects[0][3]).hexdigest() if objects else None)


def run(repo, state, queue):
    matrix.require(matrix.current(state, queue))
    patch = matrix._read(state, queue['sdk_provider_matrix']['file'])
    matrix.require(sha256(patch).hexdigest() == matrix.PATCH)
    raw = migration_delivery.original(repo, 'archive', REV, '--', *FILES)
    matrix.require(sha256(raw).hexdigest() == ARCHIVE)
    result = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        source = tmp / 'src'
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            matrix.require(all(item.isfile() or item.isdir() for item in archive))
            archive.extractall(source, filter='data')
        for window, code in [('before', 41), ('after', 42)]:
            local = tmp / window
            local.mkdir()
            cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
                   '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
                   '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--ro-bind', source, '/source',
                   '--bind', local, '/state', '--chdir', '/tmp', '/usr/bin/python3', '-IB', '-c', WORKER]
            writer = subprocess.run([*cmd, 'writer', window], input=patch, capture_output=True, timeout=30)
            matrix.require(writer.returncode == code and not writer.stdout and not writer.stderr)
            interrupted = readback(local, window, patch, False)
            successor = subprocess.run([*cmd, 'successor', window], input=patch, capture_output=True,
                                       timeout=30, check=True)
            matrix.require(json.loads(successor.stdout) == PENDING)
            result[window] = dict(exit=code, interrupted=interrupted, reopened=readback(local, window, patch, True))
    return result
