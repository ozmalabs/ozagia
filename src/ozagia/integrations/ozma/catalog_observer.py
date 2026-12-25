"""Compare a supervised merge with a retained catalog workload. No remote writes."""
import argparse
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import catalog_records, delivery_maintenance, sdk_history_check, supervised_ref
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_premerge import capacity_slot
from .sdk_self_check import pinned_report


def bind(event, stage, plan, result_pin, request):
    transfer = event['overview_transfer']
    proof = event['overview_integration']
    require(plan['base_revision'] == event['ozagia']['base'] == request['base'])
    require(stage['report'] == result_pin and stage['base'] == request['revision'] == proof['base']
            and stage['head'] == plan['revision'] == transfer['revision'] == proof['revision']
            and stage['tree'] == transfer['tree'] == proof['tree']
            and stage['ledger'] == transfer['ledger'] and stage['scope'] == transfer['scope']
            and stage['tests'] == proof['tests'] and stage['inventory'] == proof['inventory'])
    require(transfer['vacant'] is True and transfer['transitions'] == 6 and transfer['effects'] == 3
            and proof['status'] == 'matched' and stage['published'] is False
            and stage['approval'] is stage['acceptance'] is None and stage['dispatch_authorized'] is False)


def observe(args, announce):
    root = args.operation
    maintenance = root / 'maintenance'
    stage = maintenance / 'stage/ozagia/.git'
    report = maintenance / 'jobs/result.json'
    paths = (root, root.parent, maintenance, stage, report.parent, maintenance / 'bundle',
             args.controls, args.controls.parent, args.output, args.output / 'suite')
    identities = {d: d.lstat() for d in paths}
    inputs = (root / 'request.json', root / 'comparison.json', root / 'audit.json',
              root / 'event.json', stage / 'ozagia-stage.json', args.plan)
    stamps = {p: stamp(p) for p in inputs}

    def guard():
        for d, info in identities.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat())
                    and not any(os.path.lexists(d / n) for n in ('STOP', 'PAUSE')))
        require(all(p.resolve(strict=True) == p and stamp(p) == st for p, st in stamps.items()))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (root, args.output)))

    guard()
    with owner(args.output):
        with capacity_slot(args.lock, args.output, args.controls, True):
            raw, stable = pinned_report(report, args.result_pin, guard)
            event = parse(raw)
            request, comparison, audit, marker, plan = [parse(load(inputs[i])) for i in (0, 1, 2, 4, 5)]
            require(digest(plan) == args.plan_pin and digest(request) == args.request_pin)
            require(request['controls'] == str(args.controls) and request['lock'] == str(args.lock)
                    and request['folder'] == str(root) and request['history_pin'] == comparison['history'])
            bind(event, marker, plan, args.result_pin, request)
            sdk = Path(request['sdk'])
            source = Path(request['source'])
            history = sdk_history_check.compare(sdk, Path(request['history']), request['history_pin'])
            if comparison.get('task') in ('C2', 'web-subject', 'decoded-snapshot', 'stream-subject', 'stream-query', 'json-response','span'):
                from .interaction_delivery import reopen
                prior = reopen(sdk, comparison, request['interaction'], stable, request.get('web_subject'),
                               request.get('decoded_snapshot'), request.get('stream_subject'), request.get('stream_query'), request.get('json_response'),request.get('span'))
                delivery_maintenance.validate(prior, history['deliveries'][-1])
            else:
                delivery_maintenance.validate(comparison, history['deliveries'][-1])
            delivery = event['delivery']
            require(delivery == dict(comparison, dependents=audit, report=delivery['report']))
            require(catalog_records.audit(sdk, inputs[3], delivery['report'], audit['records'],
                                          args.controls, comparison, stable) == audit)
            coords = dict(request, stage_review=str(maintenance / 'stage'), stage_suite=str(maintenance / 'suite'))
            tests, check = supervised_ref.staged_tests(maintenance, coords, marker, event['overview_integration'],
                                                       plan, args.suite_pin, stable, maintenance=True)
            private = None
            if request.get('private_merge') == 'True':
                from . import private_readback
                private = private_readback.reopen(maintenance / 'private', source, marker, tests, plan, check)
            products = None
            if request.get('gateway_packet') not in (None, 'None'):
                from . import product_readback
                require(private is not None and args.products_pin)
                products = product_readback.inspect(root, request, audit, private, comparison, args.products_pin, check)
            else:
                require(not args.products_pin)
            check()

        def notice(row):
            check()
            if row.get('ready_for_review') is True:
                retain(args.output, 'capture.json', json.dumps(row, sort_keys=True).encode(), check)
            announce(row)

        result = supervised_ref.observe(args.observer, args.plan, args.plan_pin, None, args.lock, args.controls,
            on_capture=notice, tests=tests, wait_capacity=True, retain_capture=True, merge_response=True,
            overview_evidence=(source, maintenance / 'bundle', report, args.result_pin),
            portfolio_guard=check, suite_dir=args.output / 'suite', route_manifest=args.route,
            extra_controls=(*paths, source, maintenance / 'suite', sdk))
        check()
        require(result.get('integration') == 'matched' and result['local_tests']['status'] == 'matched'
                and result['overview_transfer']['status'] == 'matched'
                and result['overview_transfer']['ledger'] == marker['ledger'])
        evidence = dict(merge=result['merge'], tree=result['tree'], inventory=result['local_tests']['inventory'],
                        tested=result['local_tests']['after'], ledger=marker['ledger'], plan=args.plan_pin,
                        capture=result['capture_digest'], delivery=delivery, result=args.result_pin,
                        approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
        if private is not None:
            with capacity_slot(args.lock, args.output, args.controls, True):
                require(private == private_readback.reopen(maintenance / 'private', source, marker, tests, plan, check))
                evidence['private_comparison'] = private_readback.match(private, result['local_tests'])
                if products is not None:
                    require(products == product_readback.inspect(root, request, audit, private, comparison,
                                                                 args.products_pin, check))
                    evidence['products'] = products
        raw = json.dumps(evidence, sort_keys=True).encode()
        if not os.path.lexists(args.output / 'integration.json'):
            retain(args.output, 'integration.json', raw, check)
        require(load(args.output / 'integration.json') == raw)
        check()
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('operation', 'plan', 'controls', 'lock', 'observer', 'output'):
        parser.add_argument('--' + name, required=True, type=lambda x: Path(x).absolute())
    for name in ('request-pin', 'plan-pin', 'result-pin', 'suite-pin'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--route', type=lambda x: Path(x).absolute())
    parser.add_argument('--products-pin')
    print(json.dumps(observe(parser.parse_args(), lambda row: print(json.dumps(row), flush=True))))
