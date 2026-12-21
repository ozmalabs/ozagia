"""Read-only B0 evidence matching. Never import a reviewed repository or promote a gate."""
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from ozagia.core import consumer_intake, inventory_brief, migration_delivery
from ozagia.core.work_generation import digest

SDK = 'e0c3c40b8d8bf3afb9e6bccedc2cd2d266c33dcb'
ARCHIVE = '4975b684698c6a8cefd1651208d0160c3dd03dffcfd29b9b25d9c8b6bb35e8dc'
ROLES = ('designation', 'review')
VERIFY = '''import json,sys
sys.path.insert(0, '/sdk')
from ozma_sdk.delta_events import verify_event
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
rows = []
for event, signer, key in json.load(sys.stdin):
    rows.append(verify_event(event, keys={signer: Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))}))
print(json.dumps(rows, allow_nan=False))'''


def require(ok):
    if not ok:
        raise ValueError('unbound inventory evidence')


def subject(export):
    item = export['subject']
    proof = item['evidence']
    expected = inventory_brief.review_subject(export['inventory_brief'], proof['brief'], proof['packet'],
                                              proof['packet_check'], proof['pins'])
    require(digest(item) == digest(expected))
    comparison = export['writer_comparison']
    require(set(comparison) == {*item['boundaries'], 'project journal documentation'} and all(
        row['unchanged'] is True and row['inventory'] == row['runtime'] for row in comparison.values()))
    return dict(task=item['task'], snapshot=item['snapshot'], subject=item['subject'], run=item['run'],
                runtime=proof['pins']['runtime'], boundaries=item['boundaries'], comparison=digest(comparison))


def verify(repo, pairs, *, failure=False):
    raw = migration_delivery.original(repo, 'archive', SDK, '--', 'python/ozma_sdk')
    require(sha256(raw).hexdigest() == ARCHIVE)
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            require(all(m.isfile() or m.isdir() for m in tar))
            tar.extractall(tmp, filter='data')
        cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
               '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
               '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--chdir', '/tmp',
               '--ro-bind', Path(tmp) / 'python', '/sdk', '/usr/bin/python3', '-IB', '-c', VERIFY]
        if failure:
            cmd[-1] = FAILURE
        proc = subprocess.run(cmd, input=json.dumps(pairs, allow_nan=False).encode(), capture_output=True, timeout=20)
        if failure and proc.returncode:
            raise ValueError('unverified failure notification')
        require(proc.returncode == 0)
        return consumer_intake.parse(proc.stdout)


FAILURE = '''import json,sys
sys.path.insert(0, '/sdk')
from ozma_sdk.delta_events import failure_notification
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
event, scope, project, signer, key = json.load(sys.stdin)
print(json.dumps(failure_notification(event, scope=scope, project=project, signer=signer,
    public_key=Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))), allow_nan=False))'''


def inspect(export, policy, events, repo, clock):
    """The host supplies a separately authenticated policy and trusted clock."""
    binding = subject(export)
    require(type(policy) is dict and set(policy) == {'scope', 'epoch', 'writer', 'designation', 'review',
                                                    'revoked', 'valid_from', 'expires_at'})
    require(type(events) is dict and set(events) == set(ROLES))
    require(type(policy['epoch']) is int and policy['epoch'] > 0)
    require(type(policy['revoked']) is list and all(isinstance(p, str) and re.fullmatch('[0-9a-f]{64}', p)
                                                     for p in policy['revoked']))
    require(all(type(policy[k]) is int for k in ('valid_from', 'expires_at')))
    pairs = []
    principals = [policy['writer']]
    for role in ROLES:
        row = policy[role]
        require(type(row) is dict and set(row) == {'principal', 'key'} and isinstance(row['key'], str)
                and re.fullmatch('[0-9a-f]{64}', row['key']))
        principals.append(row['principal'])
        pairs.append([events[role], row['principal'], row['key']])
    require(all(isinstance(p, str) and re.fullmatch('[a-z0-9_.:-]{1,128}', p)
                for p in [*principals, policy['scope']]))
    require(len(set(principals)) == 3 and policy['designation']['key'] != policy['review']['key'])
    records = verify(repo, pairs)
    now = clock()
    require(type(now) is int and 0 <= policy['valid_from'] <= now < policy['expires_at'])
    points = []
    for role, record in zip(ROLES, records, strict=True):
        require(record['scope'] == policy['scope'] and record['kind'] == 'org.ozagia.inventory-' + role + '/1'
                and record['parents'] == points and record['point'] not in policy['revoked'])
        ref = record['ref']
        require(type(ref) is dict and type(ref.get('issued_at')) is int and type(ref.get('expires_at')) is int)
        require(policy['valid_from'] <= ref['issued_at'] <= now < ref['expires_at'] <= policy['expires_at'])
        if points:
            require(ref['issued_at'] >= records[0]['ref']['issued_at'])
        expected = dict(binding, writer=policy['writer'], epoch=policy['epoch'], issued_at=ref['issued_at'],
                        expires_at=ref['expires_at'], decision='designate' if not points else 'accept_inventory')
        require(digest(ref) == digest(expected))
        points.append(record['point'])
    return dict(binding=binding, policy=digest(policy), points=points, status='matched_external_evidence',
                evaluated_at=now,
                expires_at=min(row['ref']['expires_at'] for row in records), approval=None, acceptance=None,
                dispatch_authorized=False, live_handover=False)
