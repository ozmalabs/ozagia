"""Transfer a private delivery directory to a separate coordinator before starting work."""
import json
import os
import select
import subprocess
import sys
import time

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
    deadline = time.monotonic() + timeout
    raw = bytearray()
    while len(raw) < 4096:
        remaining = deadline - time.monotonic()
        require(remaining > 0 and select.select([stream], [], [], remaining)[0])
        value = os.read(stream.fileno(), 1)
        require(value)
        if value == b'\n':
            return parse(bytes(raw))
        raw.extend(value)
    raise PermissionError('oversized ownership notice')


def brief(result, claim):
    local = result['private_merge']
    audit = result['audit']
    for row in (result, local, audit):
        require(row['approval'] is row['acceptance'] is None
                and row['dispatch_authorized'] is row['live_handover'] is False)
    if 'products' in result:
        products = result['products']
        require(products['approval'] is products['acceptance'] is None and products['dispatch_authorized'] is False
                and products['publication'] == 'awaiting_contributor' and products['sdk'] == result['delivery']
                and products['private_merge'] == local['revision'] and products['records'] == audit['records'])
    require(result['status'] == 'review_required' and local['status'] == 'local_match'
            and local['published'] is False and local['dispatch_authorized'] is False)
    require(result['audit']['status'] == 'matched' and result['audit']['revision'] == result['delivery'])
    return dict(scope=claim['scope'], incumbent=claim['prior'], successor=claim['successor'],
                revision=result['delivery'], records=result['audit']['records'], report=result['result'],
                merge=local['revision'], ledger=local['ledger'], products=result.get('products'),
                approval=None, acceptance=None, dispatch_authorized=False)


def transfer(args, argv, *, successor=False, scene=False):
    run = delivery_run.run
    module = 'ozagia.integrations.ozma.delivery_owner'
    if scene:
        from . import scene_cycle
        run = scene_cycle.worker
        module = scene_cycle.__name__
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

        def reconcile(result, check):
            guard()
            check()
            require(bool(args.gateway_packet) == ('products' in result))
            receipt = parse(load(finish))
            require(receipt['successor'] == os.getpid() and receipt['prior'] == os.getppid())
            record = brief(result, receipt)
            retain(scope, 'handoff-brief.json', catalog_follow.encode(record), guard)
            print(json.dumps(dict(reconciled=digest(record), scope=key)), flush=True)
            require(line(sys.stdin.buffer) == dict(return_requested=True, scope=key))
            check()
            guard()

        result = run(args, argv, claimed=claim, before_release=reconcile)
        if result['status'] == 'held':
            print(json.dumps(dict(held=True, scope=key)), flush=True)
            return result
        print(json.dumps(dict(released=True, scope=key)), flush=True)
        require(line(sys.stdin.buffer) == dict(returned=True, scope=key))
        guard()
        require(excluded(scope))
        print(json.dumps(dict(excluded=True, scope=key)), flush=True)
        return result

    if os.path.lexists(start):
        require(os.path.lexists(finish))
        receipt = parse(load(finish))
        require(receipt == dict(scope=key, prior=receipt['prior'], successor=receipt['successor'],
                overlap_denied=True, stale_denied=True, approval=None, dispatch_authorized=False, acceptance=None)
                and receipt['prior'] != receipt['successor']
                and parse(load(start)) == dict(scope=key, prior=receipt['prior']))
        require(os.path.lexists(args.folder / 'maintenance/private/local.json'))
        saved = parse(load(scope / 'owner-return.json'))
        record = parse(load(scope / 'handoff-brief.json'))
        require(saved == dict(brief=digest(record), scope=key, returned_to=receipt['prior'],
                              released_by=receipt['successor'], successor_excluded=True))
        result = run(args, argv)
        require(result['reused'] and result['private_merge']['reused'])
        require(brief(result, receipt) == record)
        return dict(result, ownership_return=saved)
    child = None
    try:
        with sdk_events.owner(scope):
            guard()
            require(not os.path.lexists(finish) and not any(args.folder.iterdir()))
            retain(scope, start.name, catalog_follow.encode(dict(scope=key, prior=os.getpid())), guard)
            child = subprocess.Popen([sys.executable, '-IB', '-m', module,
                                      '--successor', *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      bufsize=0, env=delivery_run.environment(reader=not scene))
            require(line(child.stdout) == dict(excluded=True, pid=child.pid, scope=key))
            guard()
        child.stdin.write(catalog_follow.encode(dict(released=True, scope=key)) + b'\n')
        require(line(child.stdout) == dict(claimed=True, pid=child.pid, scope=key))
        guard()
        require(excluded(scope))
        child.stdin.write(catalog_follow.encode(dict(excluded=True, scope=key)) + b'\n')
        notice = line(child.stdout, timeout=5400)
        if notice == dict(held=True, scope=key):
            raw = child.communicate(timeout=30)[0]
            require(child.returncode == 2 and json.loads(raw)['status'] == 'held')
            return json.loads(raw)
        record = parse(load(scope / 'handoff-brief.json'))
        require(notice == dict(reconciled=digest(record), scope=key) and excluded(scope))
        guard()
        child.stdin.write(catalog_follow.encode(dict(return_requested=True, scope=key)) + b'\n')
        require(line(child.stdout) == dict(released=True, scope=key))
        with sdk_events.owner(scope):
            guard()
            child.stdin.write(catalog_follow.encode(dict(returned=True, scope=key)) + b'\n')
            require(line(child.stdout) == dict(excluded=True, scope=key))
            raw = child.communicate(timeout=30)[0]
            require(child.returncode == 0 and brief(json.loads(raw), parse(load(finish))) == record)
            require(parse(load(scope / 'handoff-brief.json')) == record)
            saved = dict(brief=digest(record), scope=key, returned_to=os.getpid(), released_by=child.pid,
                         successor_excluded=True)
            retain(scope, 'owner-return.json', catalog_follow.encode(saved), guard)
        guard()
        require(parse(load(finish)) == dict(scope=key, prior=os.getpid(), successor=child.pid,
                overlap_denied=True, stale_denied=True, approval=None, dispatch_authorized=False, acceptance=None))
        return dict(json.loads(raw), ownership_return=saved)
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
