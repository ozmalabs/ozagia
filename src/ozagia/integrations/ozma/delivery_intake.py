"""Prepare a private history only for a watched, independently pinned SDK result."""
from pathlib import Path
import json
import os
import time

from ozagia.core import bootstrap_review, round_owner
from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import interaction_delivery, sdk_history_check, sdk_portfolio_readers
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def confirm(args):
    """Read the pinned main runs again before emitting the comparison event."""
    from .sdk_premerge import github
    from .sdk_events import owner
    from .catalog_follow import encode
    folder = args.captures
    target = folder / 'verified.json'
    dirs = {d: d.lstat() for d in (folder, args.candidate, args.sdk, args.controls, args.controls.parent)}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)

    guard()
    with owner(folder), capacity_slot(args.lock, folder, args.controls, True):
        def compare():
            if getattr(args,'span_reader',False):
                from . import span_delivery
                require(args.response_reader and args.query_reader and args.stream_reader and args.snapshot_reader)
                return span_delivery.compare(args.sdk,args.candidate,folder,args.evidence_pin,args.branch_pin,args.plan_pin,guard)
            return interaction_delivery.compare(args.sdk, args.candidate, folder, args.evidence_pin,
                                                args.branch_pin, args.plan_pin, guard, web=True, snapshot=args.snapshot_reader,
                                                stream=args.stream_reader, query=args.query_reader, response=args.response_reader)

        row = compare()
        require(original(args.sdk, 'rev-parse', 'HEAD').decode().strip() == row['merged'])
        if not os.path.lexists(target):
            runs = []
            for number in sorted(row['main']['runs']):
                guard()
                runs.append(github('run', 'view', str(number), '--json',
                            'attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId'))
            require(digest(runs) == row['main']['capture'] and compare() == row)
            retain(folder, target.name, encode(row), guard)
        require(load(target) == encode(row))
        guard()
        return row


def priority(ranking):
    """Keep the reviewed seven readers fixed while allowing impact order to change."""
    readers = sdk_portfolio_readers
    allowed = {readers.PREFIX+name for name in (*readers.SUITES,'C0')} | {readers.G08}
    rows = ranking['ranked']
    require(type(rows) is list and len(rows)==len(allowed)==7)
    require(all(type(row) is dict and set(row)=={'task','affected'} and type(row['task']) is str
                and type(row['affected']) is int and row['affected']>=0 for row in rows))
    require({row['task'] for row in rows}==allowed)
    require(rows==sorted(rows,key=lambda row:(-row['affected'],row['task'])))
    require(ranking['approval'] is ranking['acceptance'] is None and ranking['dispatch_authorized'] is False
            and ranking['scope']=='offline SDK evidence only')
    return rows[0]


def validate(queue, status, ranked, revision, record):
    tip = queue['sdk_tip']
    require(status['phase'] == 'idle' and status['next_wake_us'] > time.time_ns() // 1000)
    require(queue['snapshot'] == status['evidence']['snapshot'] == ranked['snapshot'])
    require(tip['tracking'] == revision and tip['status'] == 'revision_review_required'
            and tip['approval'] is tip['acceptance'] is None and tip['publication_authorized'] is False
            and tip['applied'] is tip['dispatch_authorized'] is tip['live_handover'] is False)
    require(record['scope']['project'] == 'ozma-sdk' and record['scope']['kind'] == 'sdk-tracking-observation-v1'
            and dict(record['result'], record=tip['record']) == tip)
    priority(ranked)
    return dict(revision=revision, observation=tip['record'], ranking=ranked, approval=None,
                dispatch_authorized=False, acceptance=None, live_handover=False)


def prepare(args, guard):
    state, sdk = args.controls, args.sdk
    manifest, pin, proposed, review_pin, branch = args.extend_history
    candidate, captures, evidence, branch_pin, plan_pin = getattr(args,'span',None) or args.json_response or args.stream_query or args.stream_subject or args.decoded_snapshot or args.web_subject
    incoming = Path(captures)
    ready = incoming / 'verified.json'
    parent = args.history.parent.parent
    require(parent == args.folder.parent and args.history == parent / 'paired/history.json')
    dirs = {d: d.lstat() for d in (incoming, parent, state, state.parent, args.folder, sdk)}

    def current():
        guard()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (incoming, parent)))

    wait_capture(ready, dirs, current, 1800)
    with capacity_slot(args.lock, args.folder, state, True):
        stamps = {f: stamp(f) for f in (ready, state / 'event-status.json', state / bootstrap_review.PAIR)}
        status = json.loads(load(state / 'event-status.json'), object_pairs_hook=unique)

        def stable():
            current()
            require(all(stamp(f) == identity for f, identity in stamps.items()))
            require(status.get('phase')=='idle' and type(status.get('next_wake_us')) is int
                    and status['next_wake_us'] > time.time_ns() // 1000)
            round_owner.check_lock(state / 'event.lock', status['owner_fd'], pid=status['pid'])

        stable()
        queue, _ = bootstrap_review.read_pair(state)
        record = bootstrap_review.read_record(state / ('generated-' + queue['snapshot']),
                                              queue['sdk_tip']['record'], queue['snapshot'])
        revision = original(sdk, 'rev-parse', 'HEAD').decode().strip()
        ranking = sdk_portfolio_readers.select(state.parent, stable)
        receipt = validate(queue, status, ranking, revision, record)
        if getattr(args,'span',None):
            from . import span_delivery
            verified = span_delivery.compare(sdk,Path(candidate),incoming,evidence,branch_pin,plan_pin,stable)
        else:
            verified = interaction_delivery.compare(sdk, Path(candidate), incoming, evidence, branch_pin,
                                                plan_pin, stable, web=True, snapshot=bool(args.decoded_snapshot),
                                                stream=bool(args.stream_subject), query=bool(args.stream_query), response=bool(args.json_response))
        require(verified['merged'] == revision and parse(load(ready)) == verified)
        receipt.update(comparison=digest(verified), history=args.history_pin)
        path = args.folder / 'intake.json'
        if not os.path.lexists(args.history.parent):
            require(not os.path.lexists(path))
            history = sdk_history_check.extend(sdk, manifest, pin, proposed, review_pin, branch,
                                               args.history.parent, stable)
            require(history['manifest'] == args.history_pin)
        else:
            history = sdk_history_check.compare(sdk, args.history, args.history_pin)
        require(history == parse(load(args.history.parent / 'report.json')))
        from .catalog_follow import encode
        if not os.path.lexists(path):
            retain(args.folder, path.name, encode(receipt), stable)
        require(load(path) == encode(receipt))
        stable()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--response-reader', action='store_true')
    parser.add_argument('--span-reader', action='store_true')
    parser.add_argument('--query-reader', action='store_true')
    parser.add_argument('--stream-reader', action='store_true')
    parser.add_argument('--snapshot-reader', action='store_true', help='verify the supplied candidate as SDK #75')
    for name in ('sdk', 'candidate', 'captures', 'controls', 'lock'):
        parser.add_argument('--' + name, type=lambda p: Path(p).absolute(), required=True)
    for name in ('branch-pin', 'evidence-pin', 'plan-pin'):
        parser.add_argument('--' + name, required=True)
    print(json.dumps(confirm(parser.parse_args()), sort_keys=True))
