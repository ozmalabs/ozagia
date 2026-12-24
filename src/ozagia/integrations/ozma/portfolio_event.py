"""Wake one preconfigured handoff on a separately reviewed SDK capture."""

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

from ozagia.core import sdk_tracking_ci as ci
from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.media_delivery import git
from . import sdk_events, sdk_portfolio_readers
from .local_authority import require


def wait(args, root, controls, folder, guard, *, timeout=1800):
    plan=Path(args.plan).absolute()
    incoming=Path(args.capture_dir).absolute()
    require(incoming.resolve(strict=True)==incoming and incoming.is_dir() and incoming!=folder)
    info=incoming.lstat()
    require(info.st_uid==os.geteuid() and not info.st_mode & 0o077)
    raw=load(plan)
    profile=parse(raw)
    revision=profile['revision']
    ci.reviewed_input(profile,args.pin,revision)
    target=incoming/(profile['capture']+'-runs.json')
    deadline=time.monotonic()+timeout
    hosted=(controls,plan,args.pin)
    lock=Path(args.lock).absolute()
    binding=lock,lock.lstat()
    base=git(root,'rev-parse','HEAD').decode().strip()
    private=getattr(args,'prepare_next',False)
    require((base==revision) if private else (base!=revision))
    dirs={incoming,controls,controls.parent,root,folder,plan.parent}
    identities={d:d.lstat() for d in dirs}

    def current():
        guard()
        require(all(d.resolve(strict=True)==d and os.path.samestat(d.lstat(),i) for d,i in identities.items()))
        require(not any(os.path.lexists(d/k) for d in dirs for k in ('STOP','PAUSE')))
        require(not incoming.stat().st_mode & 0o077 and load(plan)==raw and time.monotonic()<deadline)
        require(git(root,'rev-parse','HEAD').decode().strip()==base and not os.path.lexists(root/'.ozagia'))

    current()
    with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                           'create,moved_to,moved_from,close_write,delete,move_self,delete_self',
                           '--format','%e','--',*sorted(dirs)],env={'PATH':'/usr/bin','LC_ALL':'C'},
                          bufsize=0,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as monitor:
        try:
            for _ in range(2):
                require(select.select([monitor.stderr],[],[],10)[0])
                line=monitor.stderr.readline()
            require(line.strip()==b'Watches established.')
            print('Waiting for pinned SDK capture',flush=True,file=sys.stderr)
            # The reviewed plan pins the merge. Only the launch configuration
            # supplies the PR and branch capture. Never launch on a completed readback.
            if getattr(args,'capture_merged',None) and not os.path.lexists(target):
                from . import sdk_premerge
                history,number,head,tree,prior,branch_pin=args.capture_merged
                current()
                parent=base
                if private:
                    parents=git(root,'rev-list','--parents','-n','1',revision).decode().split()
                    require(len(parents)==2 and parents[0]==revision and parents[1]!=revision)
                    parent=parents[1]
                captured=sdk_premerge.retain(incoming,lock,wait_capacity=True,guard=current,
                    root=Path(history).absolute(),number=int(number),base=parent,head=head,tree=tree,
                    controls=controls,merged=revision,before=(parse(load(Path(prior))),branch_pin))
                current()
                require(captured['plan']==profile and captured['proposed_pin']==args.pin
                        and captured['run_file']==target.name)
            while True:
                current()
                before=stamp(target)
                if before is not None:
                    with sdk_events._capacity(binding,monitor.stdout,deadline=deadline) as acquired:
                        if acquired:
                            current()
                            rows=parse(load(target))
                            result=ci.inspect(rows,tracking=revision,plan=profile,pin=args.pin)
                            require(result['verified'] is True and sdk_events._portfolio_tip(hosted)==revision)
                            ranked=sdk_portfolio_readers.select(controls.parent,current)
                            require(stamp(target)==before and ranked['ranked'])
                            current()
                            return dict(revision=revision,base=base,plan=args.pin,capture=result['capture'],
                                        snapshot=ranked['snapshot'],ranked=ranked['ranked'],dispatch_authorized=False)
                require(select.select([monitor.stdout],[],[],max(0,deadline-time.monotonic()))[0])
                event=monitor.stdout.readline()
                require(event and b'SELF' not in event)
        finally:
            monitor.terminate()


def match(wake, report):
    require(report['revision']==wake['base'] and report['portfolio_readers']['snapshot']==wake['snapshot']
            and report['portfolio_readers']['ranked']==wake['ranked'])
    if wake['base']==wake['revision']:
        require('tracking_comparison' not in report and 'hosted_ci' not in report)
        require(report['prepared']['base']==wake['base'] and report['prepared']['coordinator']['published'] is False)
        return json.dumps(wake,sort_keys=True).encode()
    hosted=report['tracking_comparison']['hosted']
    require(hosted['verified'] is True and hosted['revision']==wake['revision']
            and hosted['capture']==wake['capture'] and hosted['review_digest']==wake['plan'])
    return json.dumps(wake,sort_keys=True).encode()
