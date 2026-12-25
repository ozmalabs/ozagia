"""Join the private follower, supervised response and observer receipts without remote writes."""
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import argparse

from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.work_generation import digest
from ozagia.core.transfer_review import LANES
from . import delivery_observer, merge_tests
from .delivery_follow import returned_scope
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot
from .sdk_self_check import pinned_report


def reconcile(private, packet, readback, hosted, lanes, suite, request, profile):
    review = digest(packet)
    comparison = readback['comparison']
    result = readback['integration']
    claim = packet['claim']
    returned = packet['ownership_return']
    local = hosted['private_comparison']
    require(all(r['approval'] is r['acceptance'] is None and r['dispatch_authorized'] is False
                for r in (private, packet, readback, hosted, lanes, result, comparison, local)))
    require(private['publication_authorized'] is readback['publication_authorized'] is False
            and private['live_handover'] is hosted['live_handover'] is lanes['live_handover'] is result['live_handover'] is False)
    require(review == private['review'] == readback['review'] == lanes['delivery_review'])
    require(claim == lanes['local_claim'] and returned == lanes['ownership_return'])
    require(comparison['passed'] is comparison['ready_for_review'] is True and comparison['failures'] == []
            and result['integration'] == 'matched' and result['passed'] is True)
    for key in ('revision','attempt','run_id','plan_digest','capture_digest','jobs','steps','failures'):
        require(result[key] == comparison[key])
    require(result['revision'] == packet['head'] == private['head'] == suite['head']
            and result['merge'] == hosted['merge'] == suite['merge'] == local['hosted_merge']
            and result['tree'] == hosted['tree'] == private['tree'] == packet['tree'] == suite['tree'] == readback['tree'] == local['tree']
            and hosted['capture'] == result['capture_digest'] == lanes['hosted_capture']
            and hosted['plan'] == result['plan_digest'] and digest(hosted) == lanes['integration'])
    require(local['private_merge'] == packet['private_merge'] != result['merge']
            and local['inventory'] == suite['inventory'] == hosted['inventory'] == packet['inventory']
            and local['tests'] == private['tests'] == suite['passed'] == packet['tests']
            and local['hosted_report'] == hosted['tested'] == suite['after']
            and suite['status'] == 'matched' and suite['reused'] is suite['dispatch_authorized'] is False
            and suite['acceptance'] is None and suite['base'] == packet['base'])
    require(request == dict(plan=hosted['plan'], revision=hosted['merge'], tree=hosted['tree'],
                            capture=hosted['capture'], before=packet['suite_pin'], profile=profile)
            and suite['before'] == packet['suite_pin'])
    delivery = hosted['delivery']
    products = hosted['products']
    require([row['lane'] for row in lanes['lanes']] == list(LANES))
    sdk, consumer, media, controller, system, maintenance = [row['local'] for row in lanes['lanes']]
    require(sdk['sdk'] == delivery['merged'] == delivery['main']['revision'] and delivery['main']['verified'] is True
            and sdk['branch_steps'] == delivery['branch']['steps'] and sdk['main_steps'] == delivery['main']['steps']
            and consumer == packet['consumer'] and products['claim'] == claim
            and media == dict(report=products['media'], publication=products['publication'])
            and controller == dict(report=products['gateway'], publication=products['publication'])
            and products['publication'] == 'awaiting_contributor'
            and system == dict(provider=products['provider'], host_lease=None)
            and maintenance == dict(merge=hosted['merge'], tests=packet['tests'], repair=packet['repair']))
    require(hosted['result'] == packet['result_pin'] and hosted['ledger'] == packet['repair']['ledger']
            and digest(hosted['products']) == packet['products_pin'] and packet['repair']['vacant'] is True
            and packet['repair']['rollback'] == 'restored' and packet['consumer']['vacant'] is True
            and delivery['merged'] == packet['sdk'] and delivery['dependents']['selections'] == packet['selections'] == 15
            and delivery['dependents']['records'] == packet['records'] == private['records'] == lanes['records']
            and lanes['replay_files'] == 5)
    extra = {}
    if lanes.get('scope')=='historical local delivery comparison':
        require(lanes['current_sdk']!=packet['sdk'] and lanes['current_sdk_verified'] is lanes['publication_authorized'] is False
                and lanes['current_observation']!=lanes['admitted_observation']
                and all(row['governed_status']=='held' for row in lanes['lanes']))
        extra = dict(scope=lanes['scope'],current_sdk=lanes['current_sdk'],current_sdk_verified=False)
    return dict(status='matched', submission=private['submission'], review=review, merge=result['merge'], **extra,
                tests=packet['tests'], sdk=packet['sdk'], records=packet['records'], integration=digest(hosted),
                observer=digest(lanes), readback=digest(readback), private=digest(private), approval=None,
                acceptance=None, dispatch_authorized=False, publication_authorized=False, live_handover=False)


def close(folder, private, observer, controls, lock, submission_pin, plan_pin):
    scope = folder/'work/delivery'
    output = observer/'output'
    suite = output/'suite'
    comparison = observer/'comparison'
    dirs = {d:d.lstat() for d in (folder, folder.parent, scope.parent, scope, scope/'operation', private,
            private.parent, observer, observer.parent, output, comparison, suite, controls, controls.parent)}
    fixed = {lock:stamp(lock)}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        require(all(p.resolve(strict=True) == p and before and stamp(p) == before for p,before in fixed.items()))
        require(not os.path.lexists(observer/'ci-hold.json') and not os.path.lexists(scope/'held.json'))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (folder,private,observer)))

    def read(path):
        fixed.setdefault(path, stamp(path))
        guard()
        return parse(load(path))

    guard()
    require(not any(private.is_relative_to(d) or d.is_relative_to(private) for d in (folder,observer,controls)))
    target = private/'reconciled.json'
    for p in (private/'comparison.json', observer/'lanes.json', comparison/'readback.json'):
        if not os.path.lexists(p):
            require(not os.path.lexists(target))
            wait_capture(p, dirs, guard, 3600)
        fixed[p] = stamp(p)
        guard()
    with returned_scope(private, guard, 120):
        with capacity_slot(lock,private,controls,True):
            proof = read(private/'comparison.json')
            submission = read(folder/'submission.json')
            packet = read(scope/'first.json')['review_packet']
            require(digest(submission) == submission_pin == proof['submission'] and submission['review'] == digest(packet))
            hosted = read(output/'integration.json')
            require(hosted['plan'] == plan_pin)
            delivery_observer.bind(packet, dict(revision=submission['head'], base_revision=submission['base']), proof['review'])
            completed = read(suite/'completed.json')
            report = completed['after']
            require(re.fullmatch('[a-f0-9]{64}', report) and completed['report_file'] == report+'-tests.json')
            raw, stable = pinned_report(suite/completed['report_file'], report, guard)
            inventory = merge_tests.inventory(json.loads(raw, object_pairs_hook=unique), packet['base'], hosted['merge'])
            require(inventory['inventory'] == packet['inventory'] and inventory['total'] == packet['tests'])
            result = reconcile(proof, packet, read(comparison/'readback.json'), hosted, read(observer/'lanes.json'),
                               completed, read(suite/'request.json'), sha256(Path(merge_tests.__file__).read_bytes()).hexdigest())
            data = json.dumps(result, sort_keys=True).encode()
            stable()
            if not os.path.lexists(target):
                retain(private,target.name,data,stable)
            require(load(target) == data)
            stable()
            return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'private', 'observer', 'controls', 'lock'):
        parser.add_argument('--'+name, required=True, type=lambda p: Path(p).absolute())
    for name in ('submission-pin', 'plan-pin'):
        parser.add_argument('--'+name, required=True)
    print(json.dumps(close(**vars(parser.parse_args())), sort_keys=True))
