"""Reconcile one missing SDK hosted comparison without rerunning completed dependents."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from ozagia.core import consumer_intake as inputs
from . import merge_dependents, sdk_events
from .local_authority import require


def reconcile(report, checksum, target, hosted, checkpoint):
    """Return a separate observation. Never promote other claims in the saved report."""
    report = Path(report).absolute()
    state, plan = (Path(p).absolute() for p in hosted[:2])
    root, pinned = merge_dependents.pinned(target)
    files = (report, plan)
    identities = [inputs.stamp(p) for p in files]
    require(all(identities))

    def guard():
        checkpoint()
        pinned()
        require(all(p.resolve(strict=True) == p for p in (*files, state)))
        require([inputs.stamp(p) for p in files] == identities)
        require(not any(os.path.lexists(d / k) for d in (report.parent, plan.parent, state, state.parent)
                        for k in ('STOP', 'PAUSE')))

    guard()
    raw = inputs.load(report)
    require(raw and hashlib.sha256(raw).hexdigest() == checksum)
    saved = inputs.parse(raw)
    dependent = saved['dependents']
    require(saved['integration'] == 'matched' and saved['local_tests']['status'] == 'matched'
            and saved['merge'] == saved['local_tests']['merge']
            and saved['tree'] == saved['local_tests']['tree']
            and saved['acceptance'] is None and saved['dispatch_authorized'] is False
            and dependent['status'] == 'held'
            and dependent['holds']['sdk_hosted']['reason'] in ('PublicationUnavailable', 'TimeoutError'))
    checks = dependent['checks']
    previous = checks['sdk_integration']
    require(previous['base'] == target[1] and previous['status'] == 'matched'
            and 'sdk_hosted' not in checks)
    with sdk_events.owner(root):
        def compare():
            guard()
            current = merge_dependents.compare_integration(
                root, checks['prepared'], previous['revision'], guard)
            require(current == previous)
        compare()
        result = merge_dependents.hosted_comparison(previous, hosted, guard)
        compare()
        guard()
        require(inputs.load(report) == raw)
    return dict(scope='retained SDK hosted comparison only', source_sha256=checksum,
                sdk_hosted=result, acceptance=None, approval=None, dispatch_authorized=False,
                live_handover=False)


if __name__ == '__main__':
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('report', 'checksum', 'sdk', 'base', 'state', 'plan', 'pin', 'lock'):
        parser.add_argument(name)
    args = parser.parse_args()
    path = Path(args.lock).absolute()
    with path.open('rb') as capacity:
        fcntl.flock(capacity, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def checkpoint():
            require(os.path.samestat(path.lstat(), os.fstat(capacity.fileno())))

        row = reconcile(args.report, args.checksum, (args.sdk, args.base),
                        (args.state, args.plan, args.pin), checkpoint)
        print(json.dumps(row))
