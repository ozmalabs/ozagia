"""Reopen the C2 native replay delivery, local comparison and paired CI checks."""
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from ozagia.core import sdk_tracking_ci
from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from .catalog_cursor import check_transitions
from .local_authority import require
from .sdk_branch_inventory import inventory
from .sdk_premerge import reviewed_paths


def successor(prior, result):
    """Join C2 to the exact storage predecessor, keeping their CI receipts distinct."""
    require(result['task'] == 'C2' and result['status'] == prior['status'] == 'matched'
            and result['base'] == prior['merged'] and result['vacant'] is prior['vacant'] is True
            and result['branch']['revision'] == result['head'] and result['main']['revision'] == result['merged']
            and result['main']['verified'] is True and result['approval'] is result['acceptance'] is None
            and result['live_handover'] is result['dispatch_authorized'] is False)
    return dict(result, predecessor=prior, history=prior['history'])


def reopen(sdk, comparison, inputs, guard):
    candidate, captures, evidence_pin, branch_pin, plan_pin = inputs
    result = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin, guard)
    require(successor(comparison['predecessor'], result) == comparison)


def validate(proofs, pr, merged):
    writer, review, final = (p['value'] for p in proofs)
    require(pr['state'] == 'MERGED' and pr['isCrossRepository'] is False and pr['baseRefName'] == 'main'
            and pr['mergeCommit']['oid'] == merged and pr['headRefOid'] == final
            and pr['baseRefOid'] == writer['base'] and pr['headRefName'] == 'dev/native-interaction-replay')
    require(writer['tree'] == review['tree'] and writer['pid'] != review['pid']
            and review['approval'] is None and review['passed'] == 7 and review['cases'] == 43
            and review['rejected'] == 24 and review['matrix'] ==
            '75bd0f927a5e73d61fb592a4286599d5750770ab62296433a9a319cc2d189457')
    paths = reviewed_paths(writer['base'], final, writer['tree'], True)
    require(sorted(writer['files']) == paths.decode().split('\0')[:-1])
    return paths


def compare(root, folder, captures, evidence_pin, branch_pin, plan_pin, guard):
    candidate = folder / 'sdk'
    dirs = (root, root / '.git', folder, candidate, captures)
    identities = {d: d.lstat() for d in dirs}
    files = {}

    def stable():
        guard()
        for d, info in identities.items():
            require(d.resolve(strict=True) == d and os.path.samestat(info, d.lstat()) and d.is_dir())
            require(not any(os.path.lexists(f / n) for f in (d, d / '.ozagia') for n in ('STOP', 'PAUSE')))
        require(all(stamp(path) == before for path, before in files.items()))

    def read(path):
        stable()
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
        files[path] = stamp(path)
        raw = load(path)
        stable()
        return raw

    db = folder / 'mock-leases.sqlite'
    names = ['writer.json', 'review.json', 'candidate.json', db.name]
    data = {name: read(folder / name) for name in names}
    require(digest({k: sha256(v).hexdigest() for k, v in data.items()}) == evidence_pin)
    proofs = [parse(data[name]) for name in names[:3]]
    wal = Path(str(db) + '-wal')
    for path in (wal, Path(str(db)+'-shm'), Path(str(db)+'-journal')):
        files[path] = stamp(path)
    require(not os.path.lexists(str(db)+'-journal') and (not os.path.lexists(wal) or
            (wal.resolve(strict=True) == wal and wal.is_file() and wal.stat().st_size == 0)))
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1', uri=True)) as conn:
        rows = [parse(ref.encode()) for ref, in conn.execute('SELECT ref FROM delta_ledger ORDER BY seq')]
        check_transitions(rows, conn.execute('SELECT role,generation,lease FROM role_current ORDER BY role').fetchall(), proofs)
        require(len({row['result']['epoch'] for row in rows[::2]}) == 1)
    stable()
    capture = parse(read(captures / 'proposed.json'))
    plan = capture['plan']
    merged = plan['revision']
    sdk_tracking_ci.reviewed_input(plan, plan_pin, merged)
    require(capture['proposed_pin'] == plan_pin and capture['status'] == 'review_required'
            and capture['approval'] is capture['acceptance'] is None and capture['dispatch_authorized'] is False
            and capture['run_file'] == plan['capture'] + '-runs.json')
    pr = capture['pr']
    paths = validate(proofs, pr, merged)
    base, head, tree = pr['baseRefOid'], pr['headRefOid'], proofs[0]['value']['tree']
    for repo, revision in ((root, head), (root, merged), (candidate, head)):
        stable()
        require(original(repo, 'show', '-s', '--format=%H %P %T', revision).decode().split() == [revision, base, tree])
        require(original(repo, 'diff', '--name-only', '--no-renames', '-z', base, revision) == paths)
    require(original(candidate, 'rev-parse', 'HEAD').decode().strip() == head)
    for name, checksum in proofs[0]['value']['files'].items():
        require(sha256(original(root, 'show', merged + ':' + name)).hexdigest() == checksum)
    before = parse(read(captures / 'premerge.json'))
    require(digest(before) == branch_pin)
    branch = inventory(before, head, pr['headRefName'])
    main = sdk_tracking_ci.inspect(parse(read(captures / capture['run_file'])), tracking=merged,
                                   plan=plan, pin=plan_pin)
    require(branch == capture['branch_checks'] and main['verified'] is True
            and set(main['runs']).isdisjoint(branch['runs']))
    stable()
    return dict(status='matched', task='C2', base=base, head=head, tree=tree, merged=merged,
                branch=branch, main=main, matrix=proofs[1]['value']['matrix'], traces=43, rejected=24,
                provider='local-mock', transitions=6, vacant=True, live_handover=False, approval=None,
                acceptance=None, dispatch_authorized=False)
