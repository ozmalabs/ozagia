"""Consume one supervised CI completion. Record failed jobs before starting any merge observer."""
import argparse
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_observer, supervised_ci
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_premerge import capacity_slot
from .capture_check import wait_capture


def completion(plan, event):
    """A local workflow_run notice can wake a reader but cannot provide its evidence."""
    require(event['action'] == 'completed' and event['repository']['full_name'] == plan['repository'] == supervised_ci.REPO)
    run = event['workflow_run']
    require(run['status'] == 'completed' and run['event'] == plan['event'] == 'pull_request'
            and run['head_sha'] == plan['revision'] and run['head_branch'] == plan['branch']
            and run['head_repository']['full_name'] == plan['repository'])
    for field, name in [('id', 'run_id'), ('run_attempt', 'attempt'), ('workflow_id', 'workflow_id')]:
        require(type(run[field]) is int and run[field] == plan[name])


def failure(plan, result, run, page):
    checked = supervised_ci.reconcile(plan, run, page)
    require(result['ready_for_review'] is False and checked['passed'] is False and checked['failures']
            and checked['plan_digest'] == digest(plan) and all(result[k] == v for k, v in checked.items()))
    jobs = []
    for job in page['jobs']:
        if job['conclusion'] != 'success' or any(s['conclusion'] != 'success' for s in job['steps']):
            jobs.append(dict(name=job['name'], job=job['id'], outcome=job['conclusion'],
                             steps=[dict(number=s['number'], name=s['name'], outcome=s['conclusion'])
                                    for s in job['steps'] if s['conclusion'] != 'success']))
    return dict(status='held', reason='hosted_ci', revision=plan['revision'], run=plan['run_id'],
                plan=digest(plan), capture=checked['capture_digest'], jobs=jobs, repair_authorized=False,
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def consume(scope, controls, lock, folder, plan, plan_pin, review_pin, *, await_completion=False, diagnose=False):
    dirs = {d: d.lstat() for d in (scope, scope.parent, scope / 'operation', controls, controls.parent,
            folder, folder.parent, folder / 'output', folder / 'comparison', plan.parent)}
    fixed = {p: stamp(p) for p in (plan, scope / 'first.json')}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / key) for key in ('STOP', 'PAUSE')))
        require(all(path.resolve(strict=True) == path and stamp(path) == before for path, before in fixed.items()))
        require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)

    guard()
    metadata = parse(load(plan))
    require(digest(metadata) == plan_pin)
    first = parse(load(scope / 'first.json'))
    require(first['review_pin'] == review_pin)
    packet = first['review_packet']
    delivery_observer.bind(packet, metadata, review_pin)
    path = folder / 'ci-hold.json'
    if await_completion and not any(os.path.lexists(p) for p in (path, folder / 'comparison/comparison.json')):
        hint = folder / 'workflow-run.json'
        wait_capture(hint, dirs, guard, 3600)
        fixed[hint] = stamp(hint)
        guard()
        completion(metadata, parse(load(hint)))
        guard()
    with owner(folder), capacity_slot(lock, folder, controls, True):
        guard()
        if os.path.lexists(path):
            require(not os.path.lexists(folder / 'comparison/comparison.json'))
            fixed[path] = stamp(path)
            guard()
            saved = parse(load(path))
            result = saved['comparison']
            require(result['passed'] is False and saved['review'] == review_pin)
        elif os.path.lexists(folder / 'comparison/comparison.json'):
            result = None
        else:
            result = supervised_ci.hosted(plan, plan_pin, save=True, checkpoint=guard)
        if result is not None and not result['passed']:
            inputs = []
            for kind in ('run', 'jobs'):
                name = result[kind + '_file']
                require(name == 'held-' + result['capture_digest'] + '-' + kind + '.json'
                        and len(result['capture_digest']) == 64
                        and all(c in '0123456789abcdef' for c in result['capture_digest']))
                source = plan.parent / name
                fixed[source] = stamp(source)
                guard()
                inputs.append(parse(load(source)))
            held = failure(metadata, result, *inputs)
            raw = json.dumps(dict(comparison=result, held=held, review=review_pin), sort_keys=True).encode()
            if not os.path.lexists(path):
                retain(folder, path.name, raw, guard)
            require(load(path) == raw)
            guard()
            if diagnose:
                from . import delivery_diagnosis
                delivery_diagnosis.diagnose(folder, held, guard)
            return held
        require(result is None or result['ready_for_review'] is True)
        guard()
    return delivery_observer.observe(scope, controls, lock, folder, plan, plan_pin, review_pin)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--diagnose', action='store_true', help='compare two failed Python job logs after holding')
    parser.add_argument('--await-completion', action='store_true', help='wait for a local workflow-run.json hint')
    for name in ('scope', 'controls', 'lock', 'folder', 'plan'):
        parser.add_argument('--' + name, required=True, type=lambda value: Path(value).absolute())
    for name in ('plan-pin', 'review-pin'):
        parser.add_argument('--' + name, required=True)
    result = consume(**vars(parser.parse_args()))
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(2 if result.get('status') == 'held' else 0)
