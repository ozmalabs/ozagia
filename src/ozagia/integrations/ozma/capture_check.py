"""Compare an observer's capture to a fresh read of hosted checks. No publication."""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_premerge import capacity_slot
from .supervised_ci import hosted


def wait_capture(target, directories, guard, timeout):
    deadline = time.monotonic() + timeout
    guard()
    with subprocess.Popen(['setpriv', '--pdeathsig', 'TERM', '--', 'inotifywait', '-m', '-e',
                           'create,moved_to,move_self,delete_self,attrib,delete,moved_from',
                           '--format', '%e', '--', *directories], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0, env={'PATH': '/usr/bin', 'LC_ALL': 'C'}) as proc:
        try:
            for _ in range(2):
                require(select.select([proc.stderr], [], [], 10)[0])
                line = proc.stderr.readline()
            require(line.strip() == b'Watches established.')
            while True:
                guard()
                if os.path.lexists(target):
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                    raise TimeoutError('observer capture unavailable')
                require(proc.stdout.readline())
        finally:
            proc.terminate()


def compare(plan, pin, source, output, controls, lock, timeout=3600):
    require(0 < timeout <= 3600 and source != output)
    target = source / 'capture.json'
    dirs = {d: d.lstat() for d in (source, output, controls, controls.parent, plan.parent, source.parent)}
    fixed = {plan: stamp(plan)}
    capacity = lock.lstat()

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (source, output)))
        require(lock.resolve(strict=True) == lock and os.path.samestat(capacity, lock.lstat()))
        require(all(p.resolve(strict=True) == p and stamp(p) == before for p, before in fixed.items()))

    guard()
    require(digest(parse(load(plan))) == pin)
    with owner(output):
        wait_capture(target, dirs, guard, timeout)
        fixed[target] = stamp(target)
        guard()
        capture = parse(load(target))
        require(capture['plan_digest'] == pin and capture['ready_for_review'] is True)
        with capacity_slot(lock, output, controls, True):
            guard()
            fresh = hosted(plan, pin, checkpoint=guard)
            checksum = fresh['capture_digest']
            require(capture == dict(fresh, run_file=checksum + '-run.json', jobs_file=checksum + '-jobs.json'))
            require(fresh['passed'] is True and fresh['approval'] is fresh['acceptance'] is None
                    and fresh['dispatch_authorized'] is False)
            guard()
            raw = json.dumps(fresh, sort_keys=True, allow_nan=False).encode()
            result = output / 'comparison.json'
            if not os.path.lexists(result):
                retain(output, result.name, raw, guard)
            require(load(result) == raw)
            guard()
            return fresh


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'source', 'output', 'controls', 'lock'):
        parser.add_argument('--' + name, type=lambda value: Path(value).absolute(), required=True)
    parser.add_argument('--pin', required=True)
    print(json.dumps(compare(**vars(parser.parse_args()))))
