"""Verify a supervised merge request or import its actual response. No remote writes."""
import argparse
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_observer, merge_response, supervised_ci
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def readback(scope, controls, lock, folder, plan, plan_pin, review_pin, *, response=None, follow=False):
    comparison = folder / 'comparison'
    output = folder / 'output'
    observed = comparison / 'comparison.json'
    decision = comparison / 'review.json'
    result = comparison / 'readback.json'
    directories = (folder, comparison, output, plan.parent, scope, scope / 'operation', controls, controls.parent)
    dirs = {d: d.lstat() for d in directories}
    fixed = {f: stamp(f) for f in (plan, scope / 'first.json', scope / 'owner-return.json', lock)}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077
                    for d in (scope, folder, comparison, output)))
        require(not os.path.lexists(folder / 'ci-hold.json') and not os.path.lexists(scope / 'held.json'))
        require(all(p.resolve(strict=True) == p and stamp(p) == initial for p, initial in fixed.items()))

    guard()
    metadata = parse(load(plan))
    first = parse(load(scope / 'first.json'))
    packet = first['review_packet']
    require(digest(metadata) == plan_pin and first['review_pin'] == review_pin)
    delivery_observer.bind(packet, metadata, review_pin)
    require(parse(load(scope / 'owner-return.json')) == packet['ownership_return'])
    require(not (follow and response is not None))
    if follow and os.path.lexists(decision):
        fixed[decision] = stamp(decision)
        response = comparison / 'response.json'
        wait_capture(response, directories, guard, 3600)
    if response is None:
        wait_capture(observed, directories, guard, 3600)
    with capacity_slot(lock, comparison, controls, True):
        guard()
        capture = output / 'capture.json'
        fixed.update({p: stamp(p) for p in (observed, capture)})
        guard()
        checked = parse(load(observed))
        checksum = checked['capture_digest']
        require(checked['plan_digest'] == plan_pin and checked['revision'] == packet['head']
                and checked['ready_for_review'] is checked['passed'] is True
                and checked['approval'] is checked['acceptance'] is None and checked['dispatch_authorized'] is False)
        require(parse(load(capture)) == dict(checked, run_file=checksum+'-run.json', jobs_file=checksum+'-jobs.json'))
        proof = dict(comparison=checked, review=review_pin, tree=packet['tree'], approval=None,
                     acceptance=None, dispatch_authorized=False, publication_authorized=False)
        if response is None:
            require(not os.path.lexists(result))
            require(supervised_ci.hosted(plan, plan_pin, checkpoint=guard) == checked)
            target, row = decision, proof
        else:
            require(response == comparison / 'response.json')
            fixed.update({p: stamp(p) for p in (decision, response)})
            guard()
            require(parse(load(decision)) == proof)
            raw = load(response)
            guard()
            verified = merge_response.publish(plan, plan_pin, controls, raw, checkpoint=guard,
                                              expected_tree=packet['tree'], expected_capture=checksum)
            require(verified['tree'] == packet['tree'] and verified['capture_digest'] == checksum
                    and verified['revision'] == packet['head'] and verified['integration'] == 'matched')
            target, row = result, dict(proof, integration=verified)
        guard()
        data = json.dumps(row, sort_keys=True, allow_nan=False).encode()
        if not os.path.lexists(target):
            retain(comparison, target.name, data, guard)
        require(load(target) == data)
        guard()
    if follow and response is None:
        fixed[decision] = stamp(decision)
        print(json.dumps(row, sort_keys=True), flush=True)
        response = comparison / 'response.json'
        wait_capture(response, directories, guard, 3600)
        guard()
        return readback(scope, controls, lock, folder, plan, plan_pin, review_pin, response=response)
    return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--follow', action='store_true', help='wait for a separately supplied merge response')
    for name in ('scope', 'controls', 'lock', 'folder', 'plan', 'response'):
        parser.add_argument('--' + name, required=name != 'response', type=lambda p: Path(p).absolute())
    for name in ('plan-pin', 'review-pin'):
        parser.add_argument('--' + name, required=True)
    print(json.dumps(readback(**vars(parser.parse_args())), sort_keys=True))
