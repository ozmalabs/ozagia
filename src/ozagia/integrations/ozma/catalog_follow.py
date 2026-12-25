"""Import one reviewed SDK delivery, execute local dependents and stage maintenance."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from ozagia.core.consumer_intake import load, unique
from ozagia.core.media_delivery import BASE
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import catalog_cursor, catalog_records, delivery_maintenance, sdk_events, sdk_os
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def once(folder, name, request, work, guard):
    """A durable start without a result is held for inspection, never replayed."""
    guard()
    start = folder / (name + '.start')
    result = folder / (name + '.json')
    complete = folder / (name + '.complete')
    binding = encode(request)
    if os.path.lexists(start):
        require(load(start) == binding and os.path.lexists(result) and os.path.lexists(complete))
    else:
        require(not os.path.lexists(result) and not os.path.lexists(complete))
        retain(folder, start.name, binding, guard)
        guard()
        value = work()
        guard()
        require(load(start) == binding)
        pin = retain(folder, result.name, encode(value), guard)
        retain(folder, complete.name, digest([request, pin]).encode(), guard)
    guard()
    raw = load(result)
    require(raw and load(start) == binding)
    pin = sha256(raw).hexdigest()
    require(load(complete) == digest([request, pin]).encode())
    return result, pin


def run(args):
    folder, sdk = args.folder, args.sdk
    require(not os.environ.get('OZAGIA_STATE_DIR'))
    require(all(re.fullmatch('[a-f0-9]{64}', v) for v in (args.history_pin, args.evidence_pin)))
    require(all(re.fullmatch('[a-f0-9]{40}', v) for v in (args.base, args.revision)))
    paths = (folder, args.controls, args.controls.parent, sdk, args.source, args.candidate, args.history.parent.parent)
    identities = {d: d.lstat() for d in paths}
    request = {k: str(v) for k, v in vars(args).items()}
    require(not args.gateway_packet or args.private_merge)
    if args.extend_history:
        require(args.web_subject and all(Path(args.extend_history[i]).is_absolute() for i in (0, 2, 4)))
        require(all(re.fullmatch('[a-f0-9]{64}', args.extend_history[i]) for i in (1, 3)))
        request['extend_history'] = list(args.extend_history)
    else:
        request.pop('extend_history')
    if getattr(args,'span',None):
        require(args.json_response and all(Path(p).is_absolute() for p in args.span[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.span[2:]))
        request['span'] = list(args.span)
    else:
        request.pop('span',None)
    if args.json_response:
        require(args.stream_query and all(Path(p).is_absolute() for p in args.json_response[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.json_response[2:]))
        request['json_response'] = list(args.json_response)
    else:
        request.pop('json_response')
    if args.stream_query:
        require(args.stream_subject and all(Path(p).is_absolute() for p in args.stream_query[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.stream_query[2:]))
        request['stream_query'] = list(args.stream_query)
    else:
        request.pop('stream_query')
    if args.stream_subject:
        require(args.decoded_snapshot and all(Path(p).is_absolute() for p in args.stream_subject[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.stream_subject[2:]))
        request['stream_subject'] = list(args.stream_subject)
    else:
        request.pop('stream_subject')
    if args.decoded_snapshot:
        require(args.web_subject and all(Path(p).is_absolute() for p in args.decoded_snapshot[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.decoded_snapshot[2:]))
        request['decoded_snapshot'] = list(args.decoded_snapshot)
    else:
        request.pop('decoded_snapshot')
    if args.web_subject:
        require(args.interaction and all(Path(p).is_absolute() for p in args.web_subject[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.web_subject[2:]))
        request['web_subject'] = list(args.web_subject)
    else:
        request.pop('web_subject')
    if args.interaction:
        require(all(Path(p).is_absolute() for p in args.interaction[:2]))
        require(all(re.fullmatch('[a-f0-9]{64}', pin) for pin in args.interaction[2:]))
        request['interaction'] = list(args.interaction)
    request['profile'] = digest(Path(__file__).read_text())
    maintenance = folder / 'maintenance'

    def guard():
        for d, identity in identities.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(identity, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)
        require(original(args.source, 'rev-parse', 'HEAD').decode().strip() == args.revision)

    guard()
    with sdk_events.owner(folder), sdk_events._stable_listener() as profile:
        def current():
            profile()
            guard()

        current()
        if not os.path.lexists(folder / 'request.json'):
            require(not any(folder.iterdir()))
            retain(folder, 'request.json', encode(request), current)
            maintenance.mkdir(mode=0o700)
            for name in ('jobs', 'stage', 'suite', 'bundle'):
                (maintenance / name).mkdir(mode=0o700)
        identities[maintenance] = maintenance.lstat()
        current()
        require(load(folder / 'request.json') == encode(request))
        if args.extend_history:
            from .delivery_intake import prepare
            prepare(args, current)
        receipt = catalog_cursor.reconcile(sdk, args.candidate, args.history, args.history_pin,
                                           args.evidence_pin, args.controls, args.lock)
        if args.interaction:
            from . import interaction_delivery
            candidate, captures, evidence_pin, branch_pin, plan_pin = args.interaction
            with capacity_slot(args.lock, folder, args.controls, True):
                compared = interaction_delivery.compare(sdk, Path(candidate), Path(captures), evidence_pin,
                                                        branch_pin, plan_pin, current)
                receipt = interaction_delivery.successor(receipt, compared)
                if args.web_subject:
                    candidate, captures, evidence_pin, branch_pin, plan_pin = args.web_subject
                    web = interaction_delivery.compare(sdk, Path(candidate), Path(captures), evidence_pin,
                                                       branch_pin, plan_pin, current, web=True)
                    receipt = interaction_delivery.successor(receipt, web, web=True)
                if args.decoded_snapshot:
                    candidate, captures, evidence_pin, branch_pin, plan_pin = args.decoded_snapshot
                    snapshot = interaction_delivery.compare(sdk, Path(candidate), Path(captures), evidence_pin,
                                                           branch_pin, plan_pin, current, web=True, snapshot=True)
                    receipt = interaction_delivery.successor(receipt, snapshot, web=True, snapshot=True)
                if args.stream_subject:
                    receipt = interaction_delivery.append_stream(sdk, receipt, args.stream_subject, current)
                if args.stream_query:
                    receipt = interaction_delivery.append_stream(sdk, receipt, args.stream_query, current, query=True)
                if args.json_response:
                    receipt = interaction_delivery.append_stream(sdk, receipt, args.json_response, current, query=True, response=True)
                if getattr(args,'span',None):
                    from . import span_delivery
                    receipt = span_delivery.append(sdk, receipt, args.span, current)
        current()
        require(original(sdk, 'rev-parse', 'HEAD').decode().strip() == receipt['merged'])
        comparison = folder / 'comparison.json'
        if not os.path.lexists(comparison):
            retain(folder, comparison.name, encode(receipt), current)
        require(load(comparison) == encode(receipt))
        pin = sha256(encode(receipt)).hexdigest()

        def stable():
            current()
            require(load(comparison) == encode(receipt) and load(folder / 'request.json') == encode(request))
            require(original(sdk, 'rev-parse', 'HEAD').decode().strip() == receipt['merged'])

        def execute():
            with sdk_events.owner(sdk):
                stable()
                require(not os.path.lexists(sdk / '.ozagia'))
                return sdk_events.wake(sdk, media=args.controller, ozmaos=args.system, checkpoint=stable,
                                       pins=dict(media=BASE, ozmaos=sdk_os.HANDOFF_REVISION),
                                       portfolio_readers=args.controls.parent, schema_packages=args.packages)

        with capacity_slot(args.lock, folder, args.controls, True):
            path, event_pin = once(folder, 'event', [request, pin], execute, stable)
            event = json.loads(load(path), object_pairs_hook=unique)
            if (event['status'] != 'passed' or event['portfolio_readers'].get('held') != []
                    or any((event.get(name) or {}).get('status') != 'passed' for name in ('media', 'ozmaos'))):
                return dict(status='held', event=event_pin, approval=None, dispatch_authorized=False)
            check = catalog_records.audit(sdk, path, event_pin, None, args.controls, receipt, stable)
            stable()
            if not os.path.lexists(folder / 'audit.json'):
                retain(folder, 'audit.json', encode(check), stable)
            require(load(folder / 'audit.json') == encode(check))
        stable()
        summary = delivery_maintenance.follow(args.source, args.revision, args.base, sdk, args.history,
                    comparison, pin, maintenance, args.controls, args.lock, route=args.route,
                    dependents=(path, event_pin, check['records']), interaction=args.interaction, web=args.web_subject,
                    snapshot=args.decoded_snapshot, stream=args.stream_subject, query=args.stream_query, response=args.json_response,
                    span=getattr(args,'span',None))
        stable()
        if args.private_merge and summary['status'] == 'review_required':
            from .private_merge import integrate
            destination = maintenance / 'private'
            with capacity_slot(args.lock, folder, args.controls, True):
                stable()
                if not os.path.lexists(destination):
                    destination.mkdir(mode=0o700)
                    (destination / 'suite').mkdir(mode=0o700)
                local = integrate(maintenance, summary, args.source, args.controls, destination, stable,
                                  route=args.route)
                stable()
                summary = dict(summary, private_merge=local)
            if args.gateway_packet:
                from . import delivery_products
                products = delivery_products.follow(args, check, local, stable)
                summary = dict(summary, products=products)
        return dict(summary, event=event_pin, audit=check, comparison=pin)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'sdk', 'candidate', 'history', 'source', 'controls', 'lock', 'controller', 'system', 'packages'):
        parser.add_argument('--' + name, type=lambda value: Path(value).absolute(), required=True)
    parser.add_argument('--route', type=lambda value: Path(value).absolute())
    parser.add_argument('--gateway-packet', type=lambda value: Path(value).absolute())
    parser.add_argument('--private-merge', action='store_true', help='test a two-parent integration locally without publication')
    parser.add_argument('--interaction', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--span', nargs=5, metavar=('EVIDENCE_DIR','CAPTURES','AUDIT','BRANCH','MAIN'))
    parser.add_argument('--json-response', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--stream-query', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--stream-subject', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--decoded-snapshot', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--web-subject', nargs=5, metavar=('CANDIDATE', 'CAPTURES', 'EVIDENCE', 'BRANCH', 'MAIN'))
    parser.add_argument('--extend-history', nargs=5, metavar=('MANIFEST', 'PIN', 'PROPOSED', 'REVIEW_PIN', 'BRANCH'))
    for name in ('revision', 'base', 'history-pin', 'evidence-pin'):
        parser.add_argument('--' + name, required=True)
    return parser.parse_args()


if __name__ == '__main__':
    result = run(arguments())
    print(json.dumps(result), flush=True)
    raise SystemExit(2 if result['status'] == 'held' else 0)
