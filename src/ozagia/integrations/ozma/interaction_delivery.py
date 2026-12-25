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


def successor(prior, result, *, web=False, snapshot=False, stream=False, query=False, response=False):
    """Join C2 to the exact storage predecessor, keeping their CI receipts distinct."""
    require(not response or query)
    require(not query or stream)
    if stream:
        require(snapshot and web and result['task'] == ('json-response' if response else 'stream-query' if query else 'stream-subject'))
        row = prior
        chain = ('decoded-snapshot', 'web-subject', 'C2')
        if query:
            chain = ('stream-subject', *chain)
        if response:
            chain = ('stream-query', *chain)
        for task in chain:
            require(row['task'] == task and set(row['main']['runs'] + row['branch']['runs']).isdisjoint(
                    result['main']['runs'] + result['branch']['runs']))
            if task != 'C2':
                row = row['predecessor']
    elif snapshot:
        require(web and prior['task'] == 'web-subject')
        previous = prior['predecessor']
        require(previous['task'] == 'C2')
        for row in (prior, previous):
            require(set(row['main']['runs'] + row['branch']['runs']).isdisjoint(
                result['main']['runs'] + result['branch']['runs']))
    elif web:
        require(prior['task'] == 'C2' and set(prior['main']['runs'] + prior['branch']['runs']).isdisjoint(
            result['main']['runs'] + result['branch']['runs']))
    require(stream or result['task'] == ('decoded-snapshot' if snapshot else 'web-subject' if web else 'C2'))
    require(result['status'] == prior['status'] == 'matched'
            and result['base'] == prior['merged'] and result['vacant'] is prior['vacant'] is True
            and result['branch']['revision'] == result['head'] and result['main']['revision'] == result['merged']
            and result['main']['verified'] is True and result['approval'] is result['acceptance'] is None
            and result['live_handover'] is result['dispatch_authorized'] is False)
    return dict(result, predecessor=prior, history=prior['history'])


def append_stream(sdk, prior, inputs, guard, *, query=False, response=False):
    candidate, captures, evidence_pin, branch_pin, plan_pin = inputs
    row = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin,
                  guard, web=True, snapshot=True, stream=True, query=query, response=response)
    return successor(prior, row, web=True, snapshot=True, stream=True, query=query, response=response)


def reopen(sdk, comparison, inputs, guard, web_inputs=None, snapshot_inputs=None, stream_inputs=None, query_inputs=None, response_inputs=None,span_inputs=None):
    if span_inputs:
        from . import span_delivery
        require(response_inputs)
        prior = comparison['predecessor']
        storage = reopen(sdk,prior,inputs,guard,web_inputs,snapshot_inputs,stream_inputs,query_inputs,response_inputs)
        require(span_delivery.append(sdk,prior,span_inputs,guard)==comparison)
        return storage
    if response_inputs:
        require(query_inputs)
        prior = comparison['predecessor']
        storage = reopen(sdk, prior, inputs, guard, web_inputs, snapshot_inputs, stream_inputs, query_inputs)
        require(append_stream(sdk, prior, response_inputs, guard, query=True, response=True) == comparison)
        return storage
    if query_inputs:
        require(stream_inputs)
        prior = comparison['predecessor']
        storage = reopen(sdk, prior, inputs, guard, web_inputs, snapshot_inputs, stream_inputs)
        require(append_stream(sdk, prior, query_inputs, guard, query=True) == comparison)
        return storage
    if stream_inputs:
        require(snapshot_inputs and web_inputs)
        prior = comparison['predecessor']
        storage = reopen(sdk, prior, inputs, guard, web_inputs, snapshot_inputs)
        candidate, captures, evidence_pin, branch_pin, plan_pin = stream_inputs
        stream = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin,
                         guard, web=True, snapshot=True, stream=True)
        require(successor(prior, stream, web=True, snapshot=True, stream=True) == comparison)
        return storage
    candidate, captures, evidence_pin, branch_pin, plan_pin = inputs
    result = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin, guard)
    require(not snapshot_inputs or web_inputs)
    latest = comparison['predecessor'] if snapshot_inputs else comparison
    interaction = latest['predecessor'] if web_inputs else latest
    require(successor(interaction['predecessor'], result) == interaction)
    if web_inputs:
        candidate, captures, evidence_pin, branch_pin, plan_pin = web_inputs
        web = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin, guard, web=True)
        require(successor(interaction, web, web=True) == latest)
    if snapshot_inputs:
        candidate, captures, evidence_pin, branch_pin, plan_pin = snapshot_inputs
        snapshot = compare(sdk, Path(candidate), Path(captures), evidence_pin, branch_pin, plan_pin,
                           guard, web=True, snapshot=True)
        require(successor(latest, snapshot, web=True, snapshot=True) == comparison)
    return interaction['predecessor']


def validate(proofs, pr, merged, *, web=False, snapshot=False):
    writer, review, final = (p['value'] for p in proofs)
    require(not snapshot or web)
    branch = ('dev/decoded-snapshot-subject' if snapshot else 'dev/web-subject-comparison'
              if web else 'dev/native-interaction-replay')
    require(pr['state'] == 'MERGED' and pr['isCrossRepository'] is False and pr['baseRefName'] == 'main'
            and pr['mergeCommit']['oid'] == merged and pr['headRefOid'] == final
            and pr['baseRefOid'] == writer['base'] and pr['headRefName'] == branch)
    require(writer['tree'] == review['tree'] and writer['pid'] != review['pid']
            and review['approval'] is None)
    if snapshot:
        require(pr['number'] == 75 and review['passed'] == 6 and review['cases'] == 32 and review['rejected'] == 16
                and review['matrix'] == '01831583fa9a570b59bc6786e59131431f1479ebc51df992f83ca411d8c7cb06'
                and review['mutation'] == ['rendered_console_snapshots', 'route_distinguishes_snapshots_from_control_frames',
                                            'route_uses_configured_subject_inside_frame_only'])
    elif web:
        require(pr['number'] == 74 and review['passed'] == 4 and review['cases'] == 32 and review['rejected'] == 16
                and review['matrix'] == '01831583fa9a570b59bc6786e59131431f1479ebc51df992f83ca411d8c7cb06'
                and review['mutation'] == ['inspect_and_snapshot_match_only_the_requested_run',
                                            'rendered_console_snapshots', 'subject_uses_declared_fields_and_requires_both'])
    else:
        require(review['passed'] == 7 and review['cases'] == 43 and review['rejected'] == 24 and review['matrix'] ==
                '75bd0f927a5e73d61fb592a4286599d5750770ab62296433a9a319cc2d189457')
    paths = reviewed_paths(writer['base'], final, writer['tree'], 'decoded-snapshot' if snapshot else 'web-subject' if web else True)
    require(sorted(writer['files']) == paths.decode().split('\0')[:-1])
    return paths


def compare(root, folder, captures, evidence_pin, branch_pin, plan_pin, guard, *, web=False, snapshot=False, stream=False, query=False, response=False):
    from . import stream_ci
    require(not response or query)
    require(not query or stream)
    require(not stream or (web and snapshot))
    candidate = folder / ('detached' if web else 'sdk')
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
    if stream:
        require(digest(plan) == plan_pin and merged == (stream_ci.JSON_MERGED if response else stream_ci.QUERY_MERGED if query else stream_ci.MERGED))
    else:
        sdk_tracking_ci.reviewed_input(plan, plan_pin, merged)
    require(capture['proposed_pin'] == plan_pin and capture['status'] == 'review_required'
            and capture['approval'] is capture['acceptance'] is None and capture['dispatch_authorized'] is False
            and capture['run_file'] == plan['capture'] + '-runs.json')
    pr = capture['pr']
    paths = stream_ci.validate(proofs, pr, merged, query=query, response=response) if stream else validate(proofs, pr, merged, web=web, snapshot=snapshot)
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
    branch = (stream_ci.inventory if stream else inventory)(before, head, pr['headRefName'])
    runs = parse(read(captures / capture['run_file']))
    main = (stream_ci.inspect(runs, merged, plan, plan_pin) if stream else
            sdk_tracking_ci.inspect(runs, tracking=merged, plan=plan, pin=plan_pin))
    require(branch == capture['branch_checks'] and main['verified'] is True
            and set(main['runs']).isdisjoint(branch['runs']))
    stable()
    if stream:
        return dict(status='matched', task='json-response' if response else 'stream-query' if query else 'stream-subject', base=base, head=head, tree=tree, merged=merged,
                    branch=branch, main=main, oracle=proofs[1]['value']['oracle'], comparisons=12, rejected=6,
                    baseline_failed=1, passed=proofs[1]['value']['passed'],  provider='local-mock', transitions=6, vacant=True,
                    live_handover=False, approval=None, acceptance=None, dispatch_authorized=False)
    details = dict(comparisons=32, rejected=16, mutation=proofs[1]['value']['mutation']) if web else dict(traces=43, rejected=24)
    return dict(status='matched', task='decoded-snapshot' if snapshot else 'web-subject' if web else 'C2', base=base, head=head, tree=tree, merged=merged,
                branch=branch, main=main, matrix=proofs[1]['value']['matrix'], **details,
                provider='local-mock', transitions=6, vacant=True, live_handover=False, approval=None,
                acceptance=None, dispatch_authorized=False)
