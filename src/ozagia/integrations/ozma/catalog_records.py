"""Read back a completed SDK catalog comparison without launching any workers."""
from hashlib import sha256
import json
import os
from pathlib import Path

from ozagia.core.bootstrap_review import read_record
from ozagia.core.consumer_intake import unique
from ozagia.core.work_generation import StartHistory, digest, prior_selections
from . import catalog_cursor, sdk_events, sdk_os, sdk_portfolio_readers
from .local_authority import require
from .merge_dependents import pinned
from .sdk_self_check import pinned_report


def expected(event, ranked):
    media = event['media']
    readers = event['portfolio_readers']
    require(all(part['status'] == 'passed' for part in (
        event['storage'], media, media['delivery'], media['edition'], event['ozmaos'])))
    require(event['revision'] == event['storage']['revision'] == event['proposal']['revision']
            == media['revision'] == event['ozmaos']['sdk_revision'] == event['consumer']['revision'])
    require(media['controller'] == media['edition']['controller'] == media['delivery']['controller'])
    require(readers['ranked'] == ranked and not readers['held'])
    root = event['record']
    jobs = [('local-sdk-verify', event, None), ('storage-reference', event['storage'], root),
            ('catalog-rollback', event['proposal'], event['storage']['record']),
            ('media-sdk-comparison', media, root), ('media-hls-comparison', media['delivery'], media['record']),
            ('media-edition-comparison', media['edition'], media['record']),
            ('sdk-os-lease-check', event['ozmaos'], root)]
    for item in ranked:
        name = item['task'].split(':')[-1]
        for key in (('lease', 'aperture') if name == 'G08' else (name,)):
            jobs.append(('portfolio-reader-' + key, readers['checks'][key], root))
    require(len(jobs) == 15 and len({r['record'] for _, r, _ in jobs}) == len(jobs)
            and len(readers['checks']) == 8)
    return jobs


def audit(sdk, report, pin, records_pin, controls, delivery, checkpoint):
    revision = delivery['merged']
    root, check = pinned((sdk, revision))
    folder = root / '.ozagia/sdk-events' / digest(str(root))
    controls = Path(controls).absolute()

    def guard():
        checkpoint()
        check()
        for path in (controls, controls.parent, folder, folder.parent, Path(report).absolute().parent):
            require(path.resolve(strict=True) == path and path.is_dir()
                    and not any(os.path.lexists(path / n) for n in ('STOP', 'PAUSE')))

    with sdk_events.owner(root), sdk_events.owner(folder):
        raw, stable = pinned_report(report, pin, guard)
        event = json.loads(raw, object_pairs_hook=unique)
        require(delivery['status'] == 'matched' and delivery['vacant'] is True
                and event['status'] == 'passed' and event['revision'] == revision
                and event['consumer']['audit']['vacant'] is True and not event['interrupted']
                and event['dispatch_authorized'] is False and event['acceptance'] is None)
        require(event['proposal']['status'] == 'matched' and event['proposal']['rollback'] == [catalog_cursor.TEST]
                and len(event['storage']['tests']) == 28 and len(event['storage']['controls']) == 7
                and event['media']['tests'] == 151 and len(event['ozmaos']['tests']) == 18
                and event['ozmaos']['revision'] == sdk_os.HANDOFF_REVISION
                and not event['ozmaos']['interrupted'])
        plan = sdk_portfolio_readers.select(controls.parent, stable)
        require(all(event['portfolio_readers'][k] == v for k, v in plan.items()))
        jobs = expected(event, plan['ranked'])
        snapshot = digest([str(root), revision, event['files']])
        history = StartHistory(folder, snapshot, readonly=True)
        journal = folder / 'stream-events.jsonl'
        require(journal.resolve(strict=True) == journal and journal.stat().st_size <= 4194304)
        before = journal.read_bytes()
        lines = [json.loads(line, object_pairs_hook=unique) for line in before.splitlines()]
        require(len(lines) == len(jobs) and all(line['snapshot'] == snapshot and
                line['dispatch_authorized'] is False for line in lines))
        records = {}
        for line, (kind, part, parent) in zip(lines, jobs, strict=True):
            key = part['record']
            require(line['selected'] == [key])
            row = read_record(folder / ('generated-' + snapshot), key, snapshot)
            require(history.check(key, row, readonly=True) == row and row['status'] == 'observed'
                    and row['scope']['kind'] == kind and row['scope']['parents'] == (
                        {parent: records[parent]['digest']} if parent else {}))
            require(digest({k: part[k] for k in row['result']}) == row['digest'])
            records[key] = row
        stable()
        actual = digest(records)
        require((records_pin is None or actual == records_pin) and journal.read_bytes() == before
                and prior_selections(folder, snapshot) == {key: 1 for key in records})
        return dict(status='matched', revision=revision, snapshot=snapshot, records=actual,
                    journal=sha256(before).hexdigest(), selections=len(records), approval=None,
                    dispatch_authorized=False, acceptance=None, live_handover=False)
