"""Reopen a private delivery in a separate process and propose observer inputs."""
import argparse
import json
import os
from pathlib import Path
from hashlib import sha256

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import catalog_observer, catalog_records, delivery_checkout, private_readback, product_readback
from . import overview_transfer, supervised_ref
from .local_authority import require
from .sdk_events import owner
from .sdk_premerge import capacity_slot


def returned(claim, record, receipt, products, local, result_pin):
    from ozagia.core.media_delivery import BASE
    expected = dict(media=products['media'], gateway=products['gateway'], provider=products['provider'],
                    sdk=products['intake']['revision'], controller=BASE, records=products['records'],
                    private_merge=local['revision'], publication='awaiting_contributor',
                    dispatch_authorized=False, approval=None, acceptance=None)
    require(digest(record) == digest(dict(scope=claim['scope'], incumbent=claim['prior'], successor=claim['successor'],
            revision=expected['sdk'], records=products['records'], report=result_pin, merge=local['revision'],
            ledger=local['ledger'], products=expected, approval=None, acceptance=None, dispatch_authorized=False)))
    require(digest(receipt) == digest(dict(brief=digest(record), scope=claim['scope'], returned_to=claim['prior'],
                                          released_by=claim['successor'], successor_excluded=True)))
    return receipt


def reconcile(result, packet):
    require(result.get('ownership_return') == packet.get('ownership_return'))
    require(packet['status'] == result['status'] == 'review_required')
    require(packet['request_pin'] and packet['result_pin'] == result['result']
            and packet['suite_pin'] == result['suite']['after'] and packet['sdk'] == result['delivery']
            and packet['repair'] == result['repair'] and packet['consumer'] == result['consumer']
            and packet['selections'] == result['audit']['selections'] == 15
            and packet['records'] == result['audit']['records'] == result['products']['records']
            and packet['private_merge'] == result['private_merge']['revision'] == result['products']['private_merge'])
    for name in ('head', 'tree', 'inventory', 'tests'):
        require(packet[name] == result['stage'][name] == result['private_merge'][name])
    require(packet['approval'] is packet['acceptance'] is None and packet['publication_authorized'] is False
            and packet['dispatch_authorized'] is packet['live_handover'] is False)
    return dict(result, review_packet=packet, review_pin=digest(packet))


def proposal(scope, controls, lock, base, source_revision, sdk_revision, *, require_return=True):
    root = scope / 'operation'
    maintenance = root / 'maintenance'
    private = maintenance / 'private'
    dirs = {d: d.lstat() for d in (scope, scope.parent, root, maintenance, private, controls, controls.parent)}
    fixed = {}

    def guard():
        for path, info in dirs.items():
            require(path.resolve(strict=True) == path and path.is_dir() and os.path.samestat(info, path.lstat()))
            require(not any(os.path.lexists(path / key) for key in ('STOP', 'PAUSE')))
        require(all(stamp(p) == before for p, before in fixed.items()))
        require(scope.stat().st_uid == os.geteuid() and not scope.stat().st_mode & 0o077)

    def read(path):
        guard()
        require(path.resolve(strict=True) == path)
        fixed[path] = stamp(path)
        raw = load(path)
        guard()
        return parse(raw)

    guard()
    with owner(scope), owner(root), capacity_slot(lock, root, controls, True):
        request = read(root / 'request.json')
        require(request['revision'] == source_revision and request['base'] == base and request['folder'] == str(root)
                and request['controls'] == str(controls) and request['lock'] == str(lock)
                and request['sdk'] == str(scope / 'sdk') and request['private_merge'] == 'True')
        source = Path(request['source'])
        report = maintenance / 'jobs/result.json'
        event = read(report)
        marker = read(maintenance / 'stage/ozagia/.git/ozagia-stage.json')
        suite = read(private / 'suite/completed.json')
        comparison = read(root / 'comparison.json')
        audit = read(root / 'audit.json')
        local = read(private / 'local.json')
        intake = read(root / 'intake.json')
        claim = read(scope / 'owner-transfer.json')
        plan = dict(base_revision=base, revision=marker['head'])
        result_pin = sha256(load(report)).hexdigest()
        catalog_observer.bind(event, marker, plan, result_pin, request)
        require(comparison['merged'] == sdk_revision == audit['revision'] == intake['revision'])
        event_pin = sha256(load(root / 'event.json')).hexdigest()
        require(event['delivery'] == dict(comparison, dependents=audit, report=event_pin))
        require(catalog_records.audit(scope / 'sdk', root / 'event.json', event_pin, audit['records'], controls,
                                      comparison, guard) == audit)
        coords = dict(request, stage_review=str(maintenance / 'stage'), stage_suite=str(maintenance / 'suite'))
        tests, stable = supervised_ref.staged_tests(maintenance, coords, marker, event['overview_integration'],
                                                   plan, suite['before'], guard, maintenance=True)
        run = private_readback.reopen(private, source, marker, tests, plan, stable)
        pins = {n: sha256(load(root / (n + '.json'))).hexdigest() for n in ('media', 'gateway', 'provider')}
        products = dict(claim=claim, intake=intake, **pins, private_merge=run['merge'], records=audit['records'],
                        publication='awaiting_contributor')
        require(product_readback.inspect(root, request, audit, run, comparison, digest(products), stable) == products)
        proof = overview_transfer.transfer(source, maintenance / 'bundle', report, result_pin, controls, stable,
                                           replay_only=True)
        require(proof['reused'] and proof['vacant'] and proof['ledger'] == marker['ledger'])
        repair = delivery_checkout.verify_repair(scope, dict(result=result_pin, private_merge=local))
        consumer = delivery_checkout.verify_consumer(scope, dict(event=event_pin, delivery=sdk_revision))
        stable()
        extra = {}
        if require_return or any(os.path.lexists(scope / n) for n in ('owner-return.json', 'handoff-brief.json')):
            extra['ownership_return'] = returned(claim, read(scope / 'handoff-brief.json'),
                    read(scope / 'owner-return.json'), products, local, result_pin)
        stable()
        return dict(status='review_required', base=base, source=source_revision, sdk=sdk_revision, **extra,
                    head=marker['head'], tree=marker['tree'], request_pin=digest(request), result_pin=result_pin,
                    products_pin=digest(products), suite_pin=tests[1], inventory=run['inventory'], tests=run['passed'],
                    records=audit['records'], selections=audit['selections'], private_merge=run['merge'],
                    repair=repair, consumer=consumer, claim=claim, approval=None, acceptance=None,
                    publication_authorized=False, dispatch_authorized=False, live_handover=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--require-return', action='store_true', default=True)
    mode.add_argument('--historical-without-return', dest='require_return', action='store_false')
    for name in ('scope', 'controls', 'lock'):
        parser.add_argument('--' + name, type=lambda p: Path(p).absolute(), required=True)
    for name in ('base', 'source-revision', 'sdk-revision'):
        parser.add_argument('--' + name, required=True)
    print(json.dumps(proposal(**vars(parser.parse_args())), sort_keys=True))
