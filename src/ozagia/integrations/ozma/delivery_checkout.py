"""Materialize a private delivery from local objects and separately pinned captures."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core import sdk_tip, sdk_tracking_ci
from ozagia.core.consumer_intake import load, parse
from ozagia.core.project_backup import _publish_no_replace
from ozagia.core.work_generation import digest
from . import sdk_history_check
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_premerge import capacity_slot


def references(history, proposals, *, snapshot=False, stream=False, query=False, response=False, span=False):
    require(not span or response)
    require(not response or query and stream and snapshot)
    rows = history['rows'] + [p['pr'] for p in proposals]
    require([r['number'] for r in rows] == list(range(60, 80 if span else 79 if response else 78 if query else 77 if stream else 76 if snapshot else 75)))
    refs = {}
    for row in rows:
        head = row['headRefOid']
        number = row['number']
        require(re.fullmatch('[a-f0-9]{40}', head) and head not in refs.values())
        key = 'history/' + str(number) if number <= 72 else 'review/sdk' + str(number)
        refs['refs/ozagia/' + key] = head
    return refs


def verify_consumer(scope, result):
    from hashlib import sha256
    raw = load(scope / 'operation/event.json')
    require(sha256(raw).hexdigest() == result['event'])
    row = parse(raw)
    consumer = row['consumer']
    audit = consumer['audit']
    require(row['revision'] == consumer['revision'] == result['delivery'] and row['status'] == 'passed'
            and row['dispatch_authorized'] is False and row['acceptance'] is None)
    require(audit['transitions'] == 5 and audit['last_generation'] == audit['last_revision'] == 2
            and audit['vacant'] is True and re.fullmatch('[a-f0-9]{64}', audit['renewal']))
    require(consumer['phases'] == dict(start=[1, 1], overlap='excluded', release='release', takeover=[2, 1],
            old_write='fenced', old_release='fenced', renew=None, recover=[2, 2], stale='fenced',
            finish='release', repeat_release='release'))
    return dict(audit, provider=consumer['provider'], phases=len(consumer['phases']),
                independent_review=row['independent_review'], live_handover=False)


def verify_repair(scope, result):
    from hashlib import sha256
    from .overview_verifier import CASES
    raw = load(scope / 'operation/maintenance/jobs/result.json')
    require(sha256(raw).hexdigest() == result['result'])
    event = parse(raw)
    repair = event['ozagia']['overview_verification']
    transfer = event['overview_transfer']
    local = result['private_merge']
    require(repair['status'] == 'verified' and repair['rollback'] == 'restored'
            and repair['cases'] == list(CASES) and repair['baseline_failures'] == repair['candidate_passes'] == len(CASES)
            and len(set(repair['processes'])) == len(repair['processes']) == 2)
    require(transfer['vacant'] is True and transfer['effects'] == 3 and transfer['transitions'] == 6
            and transfer['tree'] == repair['candidate_tree'] == local['tree']
            and transfer['ledger'] == local['ledger'] and transfer['revision'] == local['head'])
    require(all(row['dispatch_authorized'] is False and row['acceptance'] is row['approval'] is None
                for row in (repair, transfer, local)))
    return dict(rollback=repair['rollback'], failed_before=repair['baseline_failures'], passed_after=repair['candidate_passes'],
                ledger=transfer['ledger'], vacant=True, transitions=6, effects=3, approval=None, acceptance=None)


def proposal_pairs(args, incoming):
    """Only the latest capture is copied from incoming into the new scope."""
    groups = (args.interaction, args.web_subject, args.decoded_snapshot, args.stream_subject,
              args.stream_query, args.json_response, getattr(args,'span',None))
    active = [group for group in groups if group]
    require(len(active) >= 2 and tuple(active) == groups[:len(active)])
    pairs = [(Path(args.extend_history[2]), args.extend_history[3])]
    for i, group in enumerate(active):
        directory = incoming if i == len(active)-1 else Path(group[1])
        pairs.append((directory/'proposed.json', group[4]))
    paths, pins = zip(*pairs)
    require(len(set(paths)) == len(set(pins)) == len(pairs))
    return paths, pins

def initialize(args, objects, incoming):
    scope = args.folder.parent
    require(args.web_subject and args.interaction and args.private_merge and args.extend_history)
    require(not args.stream_subject or args.decoded_snapshot)
    require(not args.stream_query or args.stream_subject)
    require(not args.json_response or args.stream_query)
    latest = getattr(args,'span',None) or args.json_response or args.stream_query or args.stream_subject or args.decoded_snapshot or args.web_subject
    require(args.folder == scope / 'operation' and args.sdk == scope / 'sdk'
            and Path(latest[1]) == scope / 'captures' and args.history == scope / 'paired/history.json')
    manifest, pin, *_ = args.extend_history
    tip = sdk_tip.tracking(args.controls)
    paths, pins = proposal_pairs(args, incoming)
    dirs = {p: p.lstat() for p in (scope.parent, objects, objects / '.git', args.controls, args.controls.parent,
                                 Path(manifest).parent, *(p.parent for p in paths))}
    require(all(not d.is_relative_to(scope) and not scope.is_relative_to(d) for d in dirs if d != scope.parent))
    files = {}

    def guard():
        for path, info in dirs.items():
            require(path.resolve(strict=True) == path and path.is_dir() and os.path.samestat(info, path.lstat()))
            require(not any(os.path.lexists(path / k) for k in ('STOP', 'PAUSE')))
        require(not any(os.path.lexists(d / k) for d in (scope, objects / '.ozagia') for k in ('STOP', 'PAUSE')))
        require(all(load(p) == data for p, data in files.items()))

    def read(path):
        guard()
        require(path.resolve(strict=True) == path)
        files[path] = load(path)
        return parse(files[path])

    guard()
    with owner(scope.parent), capacity_slot(args.lock, scope.parent, args.controls, True):
        guard()
        require(not os.path.lexists(scope))
        history = read(Path(manifest))
        require(digest(history) == pin)
        proposals = [read(p) for p in paths]
        for proposal, expected, path in zip(proposals, pins, paths, strict=True):
            if getattr(args,'span',None) and proposal['pr']['number']==79:
                from . import span_delivery
                require(digest(proposal)==span_delivery.PROPOSAL and expected==span_delivery.PLAN)
                span_delivery.inventory(read(path.parent/(span_delivery.MAIN+'-runs.json')),True)
            elif args.stream_subject and proposal['pr']['number'] in (76, 77, 78):
                from . import stream_ci
                revision = stream_ci.PUBLISHED[proposal['pr']['number']]
                require(proposal['pr']['mergeCommit']['oid'] == revision)
                require(digest(proposal['plan']) == expected and re.fullmatch('[a-f0-9]{64}', proposal['plan']['capture']))
                stream_ci.inspect(read(path.parent / (proposal['plan']['capture'] + '-runs.json')), revision,
                                  proposal['plan'], expected)
            else:
                sdk_tracking_ci.reviewed_input(proposal['plan'], expected, proposal['pr']['mergeCommit']['oid'])
        refs = references(history, proposals, snapshot=bool(args.decoded_snapshot), stream=bool(args.stream_subject), query=bool(args.stream_query), response=bool(args.json_response),span=bool(getattr(args,'span',None)))
        plan = proposals[-1]['plan']
        revision = plan['revision']
        require(sdk_tip.observe(tip) == revision)
        runs = plan['capture'] + '-runs.json'
        require(digest(read(incoming / runs)) == plan['capture'])
        require(digest(read(incoming / 'premerge.json')) == latest[3])
        with tempfile.TemporaryDirectory(dir=scope.parent) as tmp:
            workspace = Path(tmp) / 'delivery'
            workspace.mkdir(mode=0o700)
            for name in ('sdk', 'operation', 'captures'):
                (workspace / name).mkdir(mode=0o700)
            repo = workspace / 'sdk'

            def git(*cmd):
                guard()
                return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *cmd], cwd=repo,
                    env=dict(PATH='/usr/bin', HOME=tmp, GIT_ALLOW_PROTOCOL='file', GIT_CONFIG_NOSYSTEM='1',
                             GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS='1'),
                    timeout=90, stderr=subprocess.PIPE).decode().strip()

            git('init', '--quiet', '--template=')
            git('fetch', '--quiet', '--no-tags', '--no-recurse-submodules', str(objects), revision,
                *(oid + ':' + key for key, oid in refs.items()))
            git('switch', '--detach', revision)
            require(git('rev-parse', 'HEAD') == revision and not git('remote') and not git('status', '--porcelain'))
            require(not os.path.lexists(repo / '.git/objects/info/alternates') and not os.path.lexists(repo / '.ozagia'))
            require(git('for-each-ref', '--format=%(refname) %(objectname)').splitlines() ==
                    sorted(key + ' ' + oid for key, oid in refs.items()))
            sdk_history_check.compare(repo, Path(manifest), pin)
            for name in ('proposed.json', 'premerge.json', runs):
                retain(workspace / 'captures', name, files[incoming / name], guard)
            guard()
            require(sdk_tip.observe(tip) == revision)
            _publish_no_replace(workspace, scope)
            fd = os.open(scope.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


if __name__ == '__main__':
    import json
    import sys
    from . import catalog_follow, delivery_owner
    from .portfolio_event import await_publication
    require(len(sys.argv) > 5 and sys.argv[1] == '--initialize')
    objects, incoming = [Path(p).absolute() for p in sys.argv[2:4]]
    runtime = sys.argv[4]
    del sys.argv[1:5]
    expected_publication = None
    if sys.argv[1:2] == ['--publication-pin']:
        expected_publication = sys.argv[2]
        require(re.fullmatch('[a-f0-9]{64}', expected_publication))
        del sys.argv[1:3]
    args = catalog_follow.arguments()
    scope = args.folder.parent
    require(scope.name == 'delivery' and re.fullmatch('[a-f0-9]{40}', runtime))
    if not os.path.lexists(scope):
        expected = parse(load(incoming / 'proposed.json'))['plan']['revision']
        publication = await_publication(args.controls, scope.parent, runtime, expected_revision=expected)
        require(expected_publication is None or digest(publication) == expected_publication)
        require(publication['revision'] == parse(load(incoming / 'proposed.json'))['plan']['revision'])
        initialize(args, objects, incoming)
        def guard():
            require(not any(os.path.lexists(d / n) for d in (scope, scope.parent, args.controls, args.controls.parent)
                            for n in ('STOP', 'PAUSE')))
        retain(scope, 'publication.json', catalog_follow.encode(publication), guard)
    else:
        require(os.path.lexists(scope / 'owner-transfer.json'))
        publication = parse(load(scope / 'publication.json'))
        require(expected_publication is None or digest(publication) == expected_publication)
        require(publication['runtime'] == runtime and publication['dispatch_authorized'] is False)
    result = delivery_owner.transfer(args, sys.argv[1:])
    if result['status'] == 'review_required':
        require(result['delivery'] == publication['revision'] and
                result['intake']['ranking']['snapshot'] == publication['snapshot'])
        result['publication'] = publication
        result['repair'] = verify_repair(scope, result)
        result['consumer'] = verify_consumer(scope, result)
        if args.gateway_packet:
            from .delivery_review import reconcile
            from .delivery_run import environment
            cmd = [sys.executable, '-IB', '-m', 'ozagia.integrations.ozma.delivery_review', '--scope', scope,
                   '--controls', args.controls, '--lock', args.lock, '--base', args.base,
                   '--source-revision', args.revision, '--sdk-revision', publication['revision']]
            packet = parse(subprocess.check_output([*cmd, '--require-return'], env=environment(), timeout=720))
            result = reconcile(result, packet)
    print(json.dumps(result), flush=True)
    raise SystemExit(2 if result['status'] == 'held' else 0)
