"""Independently follow one scoped submission and reopen its delivery without GitHub access."""
import argparse
import json
import os
from pathlib import Path
import re
import time
from contextlib import contextmanager
import subprocess

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_selection, delivery_submission, sdk_events
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain


@contextmanager
def returned_scope(folder, guard, timeout):
    """Serialize completed readers with admission replay, before acquiring any capacity."""
    guard()
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        require(0 < timeout <= 120)
        result = subprocess.run(['/usr/bin/flock', '-x', '-w', str(timeout), str(fd)], pass_fds=(fd,),
                                timeout=timeout+5, env={'PATH':'/usr/bin:/bin'})
        if result.returncode == 1:
            raise TimeoutError('admission still owned')
        result.check_returncode()
        require(os.path.samestat(os.fstat(fd), folder.lstat()))
        guard()
        yield
        guard()
    finally:
        os.close(fd)


def follow(journal, controls, lock, output, sdk, revision, base, branch, *, timeout=3600):
    key = delivery_selection.identity(sdk, revision)
    require(re.fullmatch('[a-f0-9]{40}', base) and 0 < timeout <= 3600)
    folder = journal/key
    scope = folder/'work/delivery'
    receipt = output/'comparison.json'
    target = folder/'submission.json'
    dirs = {d: d.lstat() for d in (journal, journal.parent, controls, controls.parent, output, output.parent)}
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (journal, controls)))
    fixed = {lock: stamp(lock)}
    deadline = time.monotonic()+timeout

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
        for d in (*dirs, folder, scope.parent, scope, scope/'operation'):
            require(not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        require(not os.path.lexists(scope/'held.json'))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (journal, output)))
        require(all(before and p.resolve(strict=True) == p and stamp(p) == before for p, before in fixed.items()))

    guard()
    with sdk_events.owner(output):
        guard()
        replay = os.path.lexists(receipt)
        if replay:
            fixed[receipt] = stamp(receipt)
        for path in (folder, scope.parent, scope, scope/'operation', target):
            if not os.path.lexists(path):
                require(not replay and time.monotonic() < deadline)
                wait_capture(path, dirs, guard, deadline-time.monotonic())
            if path != target:
                dirs[path] = path.lstat()
            guard()
        for path in (target, folder/'start.json', folder/'result.json', scope/'cycle.json'):
            fixed[path] = stamp(path)
        guard()
        start, result, cycle = [parse(load(p)) for p in (folder/'start.json', folder/'result.json', scope/'cycle.json')]
        from .delivery_intake import priority
        require(start['key'] == key and start['intake']['revision'] == sdk
                and start['priority'] == priority(start['intake']['ranking']))
        require(result == dict(cycle, admission=digest(start)) and cycle['source'] == revision
                and cycle['base'] == base and cycle['sdk'] == sdk and cycle['status'] == 'review_required')
        guard()
        with returned_scope(folder, guard, min(120,deadline-time.monotonic())):
            proposal = delivery_submission.prepare(scope, controls, lock, digest(cycle), branch)
        guard()
        require(proposal == parse(load(target)) and proposal['review'] == cycle['review_pin']
                and proposal['publication_authorized'] is proposal['dispatch_authorized'] is False)
        row = dict(key=key, submission=digest(proposal), review=proposal['review'], head=proposal['head'],
                   tree=proposal['tree'], records=proposal['records'], tests=proposal['tests'],
                   admission=digest(start), cycle=digest(cycle), publication_authorized=False,
                   dispatch_authorized=False, approval=None, acceptance=None, live_handover=False)
        raw = json.dumps(row, sort_keys=True).encode()
        if not replay:
            retain(output, receipt.name, raw, guard)
        require(load(receipt) == raw)
        guard()
        return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('journal', 'controls', 'lock', 'output'):
        parser.add_argument('--'+name, required=True, type=lambda p: Path(p).absolute())
    for name in ('sdk', 'revision', 'base', 'branch'):
        parser.add_argument('--'+name, required=True)
    print(json.dumps(follow(**vars(parser.parse_args())), sort_keys=True))
