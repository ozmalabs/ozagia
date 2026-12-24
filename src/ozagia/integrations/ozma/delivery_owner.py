"""Transfer a private delivery directory to a separate coordinator before starting work."""
import json
import os
import select
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse
from ozagia.core.work_generation import digest
from . import catalog_follow, delivery_run, sdk_events
from .local_authority import require
from .portfolio_handoff import retain


def excluded(scope):
    try:
        with sdk_events.owner(scope):
            raise RuntimeError('expected active delivery owner')
    except sdk_events.ScopeBusy:
        return True


def line(stream, timeout=30):
    require(select.select([stream], [], [], timeout)[0])
    raw = stream.readline(4096)
    require(raw.endswith(b'\n'))
    return parse(raw)


def transfer(args, argv, *, successor=False):
    scope = args.folder.parent
    dirs = {d: d.lstat() for d in (scope, args.folder, args.controls, args.controls.parent, args.sdk)}
    key = digest([str(scope), argv])

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / n) for n in ('STOP', 'PAUSE')))
        require(scope.stat().st_uid == os.geteuid() and not scope.stat().st_mode & 0o077)

    guard()
    start, finish = scope / 'owner-start.json', scope / 'owner-transfer.json'
    if successor:
        admission = parse(load(start))
        require(admission == dict(scope=key, prior=os.getppid()) and excluded(scope))
        print(json.dumps(dict(excluded=True, pid=os.getpid(), scope=key)), flush=True)
        require(line(sys.stdin.buffer) == dict(released=True, scope=key))

        def claim(check):
            check()
            guard()
            require(parse(load(start)) == admission and os.getppid() == admission['prior'])
            print(json.dumps(dict(claimed=True, pid=os.getpid(), scope=key)), flush=True)
            require(line(sys.stdin.buffer) == dict(excluded=True, scope=key))
            guard()
            check()
            receipt = dict(admission, successor=os.getpid(), overlap_denied=True, stale_denied=True,
                           approval=None, dispatch_authorized=False, acceptance=None)
            retain(scope, finish.name, catalog_follow.encode(receipt), guard)

        return delivery_run.run(args, argv, claimed=claim)

    if os.path.lexists(start):
        require(os.path.lexists(finish))
        receipt = parse(load(finish))
        require(receipt == dict(scope=key, prior=receipt['prior'], successor=receipt['successor'],
                overlap_denied=True, stale_denied=True, approval=None, dispatch_authorized=False, acceptance=None)
                and receipt['prior'] != receipt['successor']
                and parse(load(start)) == dict(scope=key, prior=receipt['prior']))
        require(os.path.lexists(args.folder / 'maintenance/private/local.json'))
        result = delivery_run.run(args, argv)
        require(result['reused'] and result['private_merge']['reused'])
        return result
    child = None
    try:
        with sdk_events.owner(scope):
            guard()
            require(not os.path.lexists(finish) and not any(args.folder.iterdir()))
            retain(scope, start.name, catalog_follow.encode(dict(scope=key, prior=os.getpid())), guard)
            child = subprocess.Popen([sys.executable, '-IB', '-m', 'ozagia.integrations.ozma.delivery_owner',
                                      '--successor', *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     bufsize=0, env=delivery_run.environment(reader=True))
            require(line(child.stdout) == dict(excluded=True, pid=child.pid, scope=key))
            guard()
        child.stdin.write(catalog_follow.encode(dict(released=True, scope=key)) + b'\n')
        require(line(child.stdout) == dict(claimed=True, pid=child.pid, scope=key))
        guard()
        require(excluded(scope))
        child.stdin.write(catalog_follow.encode(dict(excluded=True, scope=key)) + b'\n')
        raw = child.communicate(timeout=5400)[0]
        require(child.returncode in (0, 2))
        guard()
        require(parse(load(finish)) == dict(scope=key, prior=os.getpid(), successor=child.pid,
                overlap_denied=True, stale_denied=True, approval=None, dispatch_authorized=False, acceptance=None))
        return json.loads(raw)
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=15)
            child.stdin.close()
            child.stdout.close()


if __name__ == '__main__':
    successor = sys.argv[1:2] == ['--successor']
    if successor:
        sys.argv.pop(1)
    result = transfer(catalog_follow.arguments(), sys.argv[1:], successor=successor)
    print(json.dumps(result), flush=True)
    raise SystemExit(2 if result['status'] == 'held' else 0)
