"""Observe one reviewed delivery through a separate supervised merge and replay."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from hashlib import sha256

from ozagia.core import bootstrap_review
from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.work_generation import digest
from . import catalog_observer, delivery_evidence, delivery_review, delivery_run
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner


def bind(packet, plan, pin):
    require(digest(packet) == pin and packet['status'] == 'review_required')
    require(packet['head'] == plan['revision'] and packet['base'] == plan['base_revision'])
    claim = packet['claim']
    returned = packet['ownership_return']
    require(returned['scope'] == claim['scope'] and returned['released_by'] == claim['successor']
            and returned['returned_to'] == claim['prior'] and claim['prior'] != claim['successor']
            and returned['successor_excluded'] is claim['overlap_denied'] is claim['stale_denied'] is True)
    require(packet['publication_authorized'] is packet['dispatch_authorized'] is packet['live_handover'] is False
            and packet['approval'] is packet['acceptance'] is None)
    return {name + '_pin': packet[name + '_pin'] for name in ('request', 'result', 'suite', 'products')}


def selected_route(raw, pin, route):
    require(sha256(raw).hexdigest() == pin)
    tests = json.loads(raw, object_pairs_hook=unique)['tests']
    if any(t['nodeid'] == 'tests/test_harness_native.py::test_bootstrap_b4_mr1_cli' for t in tests):
        return route
    return None


def observe(scope, controls, lock, folder, plan, plan_pin, review_pin):
    output = folder / 'output'
    comparison = folder / 'comparison'
    paths = (scope, scope.parent, scope / 'operation', controls, controls.parent, folder, output, comparison,
             folder / 'observer', plan.parent)
    dirs = {d: d.lstat() for d in paths}
    request = scope / 'operation/request.json'
    fixed = {p: stamp(p) for p in (plan, request, scope / 'first.json', scope / 'owner-return.json',
                                    scope / 'owner-transfer.json', scope / 'handoff-brief.json')}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(p.resolve(strict=True) == p and stamp(p) == before for p, before in fixed.items()))
        require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)

    guard()
    with owner(folder):
        first = parse(load(scope / 'first.json'))
        packet = first['review_packet']
        proposed = parse(load(plan))
        require(digest(proposed) == plan_pin and first['review_pin'] == review_pin)
        pins = bind(packet, proposed, review_pin)
        inputs = parse(load(request))
        require(digest(inputs) == pins['request_pin'])
        route = controls.parent / 'ozagia-round-runtime/rust/noncore/route-policy/Cargo.toml'
        require(inputs['route'] == str(route) and route.resolve(strict=True) == route)
        fixed[route] = stamp(route)
        suite = scope / 'operation/maintenance/suite' / (pins['suite_pin'] + '-tests.json')
        fixed[suite] = stamp(suite)
        guard()
        from .sdk_self_check import pinned_report
        report, recheck = pinned_report(suite, pins['suite_pin'], guard)
        route = selected_route(report, pins['suite_pin'], route)
        recheck()

        def reopen():
            guard()
            require(delivery_review.proposal(scope, controls, lock, packet['base'], packet['source'],
                                             packet['sdk'], require_return=True) == packet)
            guard()

        reopen()
        args = argparse.Namespace(operation=scope / 'operation', controls=controls, lock=lock, plan=plan,
                                  plan_pin=plan_pin, observer=folder / 'observer', output=output, route=route, **pins)
        cmd = [sys.executable, '-IB', '-m', 'ozagia.integrations.ozma.capture_check', '--plan', plan,
               '--pin', plan_pin, '--source', output, '--output', comparison, '--controls', controls, '--lock', lock]

        def notice(row):
            guard()
            if checker is None:
                require(row.get('status') == 'resumed')
                saved = parse(load(comparison / 'comparison.json'))
                require(saved['capture_digest'] == row['capture_digest'] and saved['plan_digest'] == plan_pin
                        and saved['revision'] == packet['head'] and saved['ready_for_review'] is True)
                print(json.dumps(row), flush=True)
                return
            require((row.get('ready_for_review') is True or row.get('status') == 'resumed')
                    and row['plan_digest'] == plan_pin)
            confirmed = parse(checker.communicate(timeout=720)[0])
            require(checker.returncode == 0 and confirmed == parse(load(comparison / 'comparison.json')))
            require(confirmed['capture_digest'] == row['capture_digest'] and confirmed['revision'] == packet['head'])
            guard()
            print(json.dumps(confirmed), flush=True)

        checker = None
        if os.path.lexists(comparison / 'comparison.json'):
            result = catalog_observer.observe(args, notice)
        else:
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, env=delivery_run.environment(reader=True)) as checker:
                try:
                    result = catalog_observer.observe(args, notice)
                finally:
                    if checker.poll() is None:
                        checker.terminate()
        guard()
        hosted = parse(load(output / 'integration.json'))
        require(hosted['plan'] == plan_pin and hosted['capture'] == result['capture_digest']
                and hosted['merge'] == result['merge'] and hosted['tree'] == packet['tree'])
        def inventory():
            return {p: stamp(p) for p in output.rglob('*') if p.is_file()}
        before = inventory()
        def resumed(row):
            guard()
            require(row['status'] == 'resumed' and row['capture_digest'] == hosted['capture'])
        replay = catalog_observer.observe(args, resumed)
        require(replay['local_tests']['reused'] is True and replay['merge'] == hosted['merge']
                and replay['local_tests']['after'] == hosted['tested'] and inventory() == before)
        reopen()
        queue, _ = bootstrap_review.read_pair(controls)
        if queue['sdk_tip']['tracking']==packet['sdk']:
            lanes = delivery_evidence.compare(packet, hosted, queue)
        else:
            admission = scope.parent.parent
            for path in (admission/'start.json',admission/'result.json',admission/'submission.json',scope/'cycle.json'):
                fixed[path] = stamp(path)
            guard()
            start = parse(load(admission/'start.json'))
            cycle = parse(load(scope/'cycle.json'))
            require(parse(load(admission/'result.json'))==dict(cycle,admission=digest(start))
                    and cycle['first']==sha256(load(scope/'first.json')).hexdigest()
                    and cycle['review_pin']==review_pin and parse(load(admission/'submission.json'))['cycle']==digest(cycle))
            generated = controls/('generated-'+queue['snapshot'])
            records = [bootstrap_review.read_record(generated,key,queue['snapshot'])
                       for key in (start['intake']['observation'],queue['sdk_tip']['record'])]
            lanes = delivery_evidence.historical(packet,hosted,queue,start,first,*records)
            guard()
        require(bootstrap_review.read_pair(controls)[0] == queue and inventory() == before)
        guard()
        summary = dict(lanes, integration=digest(hosted), replay_files=len(before))
        raw = json.dumps(summary, sort_keys=True).encode()
        if not os.path.lexists(folder / 'lanes.json'):
            retain(folder, 'lanes.json', raw, guard)
        require(load(folder / 'lanes.json') == raw)
        guard()
        return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('scope', 'controls', 'lock', 'folder', 'plan'):
        parser.add_argument('--' + key, type=lambda value: Path(value).absolute(), required=True)
    for key in ('plan-pin', 'review-pin'):
        parser.add_argument('--' + key, required=True)
    print(json.dumps(observe(**vars(parser.parse_args())), sort_keys=True))
