"""Run separate CI, response and offline reconciliation readers for one pinned delivery."""
import argparse
import json
import os
from pathlib import Path
import signal
import selectors
import subprocess
import sys
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_run, sdk_events
from .local_authority import require


def commands(folder, private, observer, controls, lock, submission_pin, plan_pin, review_pin):
    prefix = [sys.executable, '-IB', '-m']
    common = ['--controls', controls, '--lock', lock]
    hosted = [*common, '--scope', folder/'work/delivery', '--folder', observer, '--plan', observer.parent/'plan.json',
              '--plan-pin', plan_pin, '--review-pin', review_pin]
    offline = [*common, '--folder', folder, '--private', private, '--observer', observer,
               '--submission-pin', submission_pin, '--plan-pin', plan_pin]
    return [([*prefix, 'ozagia.integrations.ozma.delivery_ci_event', *hosted, '--await-completion', '--diagnose'], True),
            ([*prefix, 'ozagia.integrations.ozma.delivery_readback', *hosted, '--follow'], True),
            ([*prefix, 'ozagia.integrations.ozma.delivery_close', *offline], False)]


def watch(folder, private, observer, controls, lock, submission_pin, plan_pin, *, watch_run=False):
    parent = observer.parent
    directories = {d:d.lstat() for d in (folder, folder.parent, private, observer, parent, controls, controls.parent,
                                         observer/'comparison', observer/'output', folder/'work/delivery')}
    fixed = {p:stamp(p) for p in (folder/'submission.json', private/'comparison.json', parent/'plan.json',
                                 parent/'discovery.json', lock)}

    def guard():
        for d, info in directories.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        require(all(p.resolve(strict=True) == p and before and stamp(p) == before for p,before in fixed.items()))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (parent,observer,private,folder)))

    guard()
    with sdk_events.owner(parent):
        guard()
        proposal = parse(load(folder/'submission.json'))
        proof = parse(load(private/'comparison.json'))
        discovered = parse(load(parent/'discovery.json'))
        plan = parse(load(parent/'plan.json'))
        require(digest(proposal) == submission_pin == proof['submission'] == discovered['submission']
                and digest(plan) == plan_pin == discovered['plan'] and plan['revision'] == proposal['head'] == proof['head']
                and plan['base_revision'] == proposal['base'] and proposal['review'] == proof['review'] == discovered['review']
                and proof['publication_authorized'] is discovered['publication_authorized'] is False)
        jobs = commands(folder,private,observer,controls,lock,submission_pin,plan_pin,proof['review'])
        if watch_run:
            jobs.append(([sys.executable,'-IB','-m','ozagia.integrations.ozma.delivery_notice',
                          '--observer',observer,'--controls',controls,'--lock',lock,'--plan-pin',plan_pin],True))
        children = {}
        ready = selectors.DefaultSelector()
        deadline = time.monotonic() + 8100
        try:
            for argv, hosted in jobs:
                guard()
                env = delivery_run.environment(reader=True) if hosted else dict(PATH='/usr/bin:/bin',HOME='/nonexistent',LANG='C.UTF-8')
                child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, start_new_session=True)
                children[child.pid] = child
                fd = os.pidfd_open(child.pid)
                ready.register(fd, selectors.EVENT_READ, child)
            while children:
                events = ready.select(max(0, deadline-time.monotonic()))
                if not events:
                    raise TimeoutError('delivery readers exceeded the group deadline')
                key, _ = events[0]
                child = key.data
                ready.unregister(key.fd)
                os.close(key.fd)
                child.wait()
                children.pop(child.pid)
                guard()
                if child.returncode:
                    if os.path.lexists(observer/'ci-hold.json'):
                        # The CI reader may still be retaining its diagnosis. Never interrupt it
                        # just because a waiting reader noticed the hold first.
                        for other in children.values():
                            if other.args[3] == 'ozagia.integrations.ozma.delivery_ci_event':
                                other.wait(timeout=150)
                    raise RuntimeError(f'reader {child.pid} exited {child.returncode}; retain scope for inspection')
            result = parse(load(private/'reconciled.json'))
            require(result['status'] == 'matched' and result['submission'] == submission_pin
                    and result['review'] == proof['review'] and result['dispatch_authorized'] is False)
            guard()
            return result
        finally:
            for key in list(ready.get_map().values()):
                os.close(key.fd)
            ready.close()
            for child in children.values():
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            for child in children.values():
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=15)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch-run',action='store_true',help='watch only the pinned PR run when a webhook is unavailable')
    for name in ('folder', 'private', 'observer', 'controls', 'lock'):
        parser.add_argument('--'+name, required=True, type=lambda p: Path(p).absolute())
    for name in ('submission-pin', 'plan-pin'):
        parser.add_argument('--'+name, required=True)
    print(json.dumps(watch(**vars(parser.parse_args())), sort_keys=True))
