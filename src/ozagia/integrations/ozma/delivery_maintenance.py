"""Run a bounded local overview repair after a pinned SDK comparison."""
import json
import os
from pathlib import Path
import re

from ozagia.core.consumer_intake import load, parse
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import Worklist, digest
from . import merge_tests, overview_integration, overview_transfer, sdk_self_check
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_history_check import compare, wait_inventory
from .sdk_premerge import capacity_slot


def validate(row, delivery):
    require(row['status'] == 'matched' and row['vacant'] is True and row['transitions'] == 6
            and row['provider'] == 'local-mock' and row['verified_tests'] == 27
            and row['approval'] is row['acceptance'] is None
            and row['dispatch_authorized'] is row['live_handover'] is False)
    require(delivery['head'] == row['head'] == delivery['branch_checks']['revision'] and delivery['tree'] == row['tree']
            and delivery['ci']['revision'] == row['merged'] and delivery['ci']['verified'] is True
            and delivery['ci']['steps'] == row['main_steps']
            and delivery['branch_checks']['steps'] == row['branch_steps'])


def follow(source, revision, base, sdk, manifest, report, pin, folder, controls, lock, *, route=None,
           dependents=None, interaction=None, web=None, snapshot=None, stream=None, query=None, response=None,span=None):
    require(all(re.fullmatch('[0-9a-f]{40}', v) for v in (revision, base)) and revision != base)
    require(re.fullmatch('[0-9a-f]{64}', pin) and source.name == 'ozagia')
    dirs = {source, sdk, report.parent, folder, controls, controls.parent, manifest.parent.parent}
    state, bundle, stage, suite = [folder / name for name in ('jobs', 'bundle', 'stage', 'suite')]
    dirs.update((state, bundle, stage, suite))
    with owner(folder):
        check, capacity = wait_inventory(manifest, dirs, lock, 1800)
        with capacity_slot(lock, folder, controls, True) as info:
            require(os.path.samestat(capacity, info))

            def guard():
                check()
                require(os.path.samestat(info, lock.lstat()))
                for d in (folder, state, bundle, stage, suite):
                    require(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077)
                require(not any(os.path.lexists(d / '.ozagia' / k) for d in (source, sdk)
                                for k in ('STOP', 'PAUSE')))
                require(original(source, 'rev-parse', 'HEAD').decode().strip() == revision)

            raw, stable = sdk_self_check.pinned_report(report, pin, guard)
            row = parse(raw)
            history = compare(sdk, manifest, row['history'])
            if interaction:
                from .interaction_delivery import reopen
                validate(reopen(sdk, row, interaction, stable, web, snapshot, stream, query, response,span), history['deliveries'][-1])
            else:
                validate(row, history['deliveries'][-1])
            merged = row['merged']

            def current():
                stable()
                require(original(sdk, 'rev-parse', 'HEAD').decode().strip() == merged)
                return merged

            current()
            if dependents is not None:
                from .catalog_records import audit
                report_path, report_pin, records_pin = dependents
                require(isinstance(records_pin, str) and re.fullmatch('[a-f0-9]{64}', records_pin))
                checks = audit(sdk, report_path, report_pin, records_pin, controls, row, current)
                row = dict(row, dependents=checks, report=report_pin)
            snapshot = digest([pin, revision, base, str(source), str(sdk), str(route),
                               digest(Path(__file__).read_text()), row])
            journal = state / 'stream-events.jsonl'
            if not os.path.lexists(folder / 'request'):
                require(all(not any(d.iterdir()) for d in (state, bundle, stage, suite)))
                retain(folder, 'request', snapshot.encode(), current)
                journal.touch(exist_ok=False)
            require(load(folder / 'request') == snapshot.encode() and journal.resolve(strict=True) == journal)

            def allocate(tasks, done):
                current()
                require(len(tasks) <= 1 and load(folder / 'request') == snapshot.encode())
                selection = dict(snapshot=snapshot, selected=[t['id'] for t in tasks],
                                 dispatch_authorized=False, next_ms=None, deferred={})
                if tasks:
                    with journal.open('a') as out:
                        print(json.dumps(selection), file=out)
                        out.flush()
                        os.fsync(out.fileno())
                return selection

            work = Worklist(state, snapshot, allocate, require_journal=True, check_owner=current)
            parent = work.add('ozma-sdk', 'reconciled-catalog', [pin, digest(row)], lambda: row)
            previous = load(state / 'result.json')
            if parent not in work.results:
                require(previous is None)
                work.execute()
            require(work.results[parent] == row)
            local = sdk_self_check.follow(work, parent, merged, current, (source, revision, base),
                                          bundle_dir=bundle, replay_only=previous is not None)
            require(local['counts']['failed'] == local['counts']['error'] == 0)
            if local['overview']['status'] == 'current':
                require(local['status'] == 'passed' and not local['skipped'])
                return dict(status='current', local=local, dispatch_authorized=False, approval=None)
            require(local['overview_bundle']['status'] == 'review_required')
            saved = parse(previous) if previous is not None else None
            if saved is not None:
                require(local['reused'] and local == dict(saved['ozagia'], reused=True,
                        overview_bundle=dict(saved['ozagia']['overview_bundle'], reused=True)))
                local_input = saved['ozagia']
            else:
                local_input = local
            event = dict(ozagia=local_input, delivery=row)
            event['overview_integration'] = overview_integration.follow(
                source, event, bundle, current, route_manifest=route)
            proof = event['overview_integration']
            require(proof['status'] == 'matched')
            if saved is not None:
                require(proof['reused'] and proof == dict(saved['overview_integration'], reused=True))
                event['overview_integration'] = saved['overview_integration']
            transfer = overview_transfer.follow(source, bundle, event, controls, current)
            if previous is None:
                event['overview_transfer'] = transfer
                data = json.dumps(event, sort_keys=True).encode()
                result_pin = retain(state, 'result.json', data, current)
            else:
                from hashlib import sha256
                require(transfer['reused'] and transfer == dict(saved['overview_transfer'], reused=True))
                event['overview_transfer'] = saved['overview_transfer']
                require(saved == event)
                result_pin = sha256(previous).hexdigest()
            staged = overview_transfer.stage_review(source, bundle, state / 'result.json', result_pin,
                                                     controls, current, stage)
            record = {k: v for k, v in staged.items() if k not in ('path', 'reused')}
            tests = merge_tests.staged_suite(stage / 'ozagia', record, bundle / proof['report_file'],
                                              proof['report_sha256'], suite, current, route_manifest=route)
            current()
            return dict(status='review_required', result=result_pin, stage=staged, suite=tests,
                        delivery=merged, reused=local['reused'], approval=None, acceptance=None,
                        dispatch_authorized=False, live_handover=False)
