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


def initialize(args, controls):
    """Reserve a private run directory and import just the reviewed SDK history."""
    from ozagia.core.sdk_tip import tracking, observe
    from .sdk_premerge import capacity_slot

    parent=Path(args.review).absolute()
    names=('sdk','coordinator','results','bundle','incoming')
    paths=[Path(x).absolute() for x in (args.sdk,args.coordinator,args.output,args.bundle,args.capture_dir)]
    require(paths==[parent/name for name in names])
    tip=tracking(controls)
    source=tip.parents[4]
    require(parent.resolve(strict=True)==parent and parent.is_dir())
    require(all(d!=parent and d not in parent.parents and parent not in d.parents for d in (controls,source)))
    plan=Path(args.plan).absolute()
    raw=load(plan)
    profile=parse(raw)
    revision=profile['revision']
    ci.reviewed_input(profile,args.pin,revision)
    lock=Path(args.lock).absolute()
    url='https://github.com/ozmalabs/ozma-sdk.git'
    identities={d:d.lstat() for d in (parent,controls,controls.parent,source,source/'.git',plan.parent)}
    def guard():
        for d,info in identities.items():
            require(d.resolve(strict=True)==d and os.path.samestat(info,d.lstat()) and d.is_dir())
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(not any(os.path.lexists(d/n) for d in (source/'.ozagia',parent.parent)
                        for n in ('STOP','PAUSE')))
        now=parent.lstat()
        require(now.st_uid==os.geteuid() and not now.st_mode&0o077)
        require(plan.resolve(strict=True)==plan and load(plan)==raw and observe(tip)==revision)
        require(os.path.samestat(lock.lstat(),capacity))

    env=dict(PATH='/usr/bin',LC_ALL='C',GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1',
             GIT_NO_REPLACE_OBJECTS='1',GIT_ALLOW_PROTOCOL='file',GIT_TERMINAL_PROMPT='0')
    def command(repo,*args):
        guard()
        return subprocess.check_output(['git','-c','core.hooksPath=/dev/null',*args],cwd=repo,
                                       env=env,timeout=90,stderr=subprocess.PIPE).decode().strip()

    with sdk_events.owner(parent), capacity_slot(lock,parent,controls,True) as capacity:
        guard()
        require(not any(parent.iterdir()))
        require(command(source,'config','--local','--get','remote.origin.url')==url)
        chain=command(source,'rev-list','--parents','-n','1',revision).split()
        require(len(chain)==2 and chain[0]==revision)
        base=revision if args.prepare_next else chain[1]
        for path in paths:
            guard()
            path.mkdir(mode=0o700)
            identities[path]=path.lstat()
        for repo in paths[:2]:
            command(repo,'init','--quiet','--template=','-b','private')
            command(repo,'fetch','--no-tags','--no-recurse-submodules','--no-write-fetch-head',
                    str(source),revision+':refs/remotes/portfolio/main')
            command(repo,'switch','--detach',base)
            require(command(repo,'rev-parse','HEAD')==base and not command(repo,'remote'))
            require(not command(repo,'status','--porcelain') and not os.path.lexists(repo/'.git/objects/info/alternates'))
        require(command(source,'config','--local','--get','remote.origin.url')==url)
        command(paths[0],'remote','add','origin',url)
        guard()


def reviewed_delivery(args,controls):
    """Resolve the published tip from one independently pinned paired inventory."""
    from ozagia.core.work_generation import digest
    from ozagia.core.sdk_tip import tracking, observe
    from . import sdk_history_check
    from .sdk_premerge import capacity_slot

    checkout,manifest,pin=args.reviewed_history
    manifest=Path(manifest).absolute()
    checkout=Path(checkout).absolute()
    folder=manifest.parent
    lock=Path(args.lock).absolute()
    tip=tracking(controls)
    revision=observe(tip)
    require(revision and revision!='invalid')
    directories=(controls,controls.parent,folder,checkout,Path(args.review).absolute())
    pending=None
    if getattr(args,'await_inventory',False):
        import re
        require(re.fullmatch('[a-f0-9]{64}',pin) and args.operation_dir and args.on_publication)
        watched={controls,controls.parent,folder.parent,checkout,Path(args.review).absolute(),
                 Path(args.operation_dir).absolute(),Path(args.review).absolute().parent}
        require(folder not in watched)
        pending=sdk_history_check.wait_inventory(manifest,watched,lock,1800)
    identities={d:d.lstat() for d in directories}
    def guard():
        for path,info in identities.items():
            require(path.resolve(strict=True)==path and os.path.samestat(info,path.lstat()))
            require(not any(os.path.lexists(path/k) for k in ('STOP','PAUSE')))
        if pending:
            check,identity=pending
            check()
            require(os.path.samestat(identity,capacity))
        require(observe(tip)==revision and os.path.samestat(lock.lstat(),capacity))

    with capacity_slot(lock,folder,controls,True) as capacity:
        guard()
        manifest_stamp=stamp(manifest)
        data=parse(load(manifest))
        require(digest(data)==pin and data['schema']=='org.ozagia.sdk-storage-history/2')
        report=sdk_history_check.compare(checkout,manifest,pin)
        guard()
        require(stamp(manifest)==manifest_stamp)
        delivery=report['deliveries'][-1]
        row=data['rows'][-1]
        require(delivery['ci']['revision']==revision==row['mergeCommit']['oid']
                and delivery['ci']['verified'] is True and delivery['number']==row['number']
                and delivery['base']==row['baseRefOid'] and delivery['tree']==row['headTree']
                and delivery['branch_checks']['revision']==delivery['head']==row['headRefOid'])
        plan=folder/('sdk-'+revision[:8]+'-review.json')
        branch=folder/('sdk'+str(delivery['number'])+'-premerge.json')
        stamps={p:stamp(p) for p in (plan,branch)}
        ci.reviewed_input(parse(load(plan)),row['review_pin'],revision)
        require(digest(parse(load(branch)))==row['branch_pin'])
        guard()
        require(stamp(manifest)==manifest_stamp and all(stamp(p)==i for p,i in stamps.items()))
        args.plan=str(plan)
        args.pin=row['review_pin']
        args.capture_merged=(str(checkout),str(delivery['number']),delivery['head'],delivery['tree'],
                             str(branch),row['branch_pin'])


def confirm_watcher(controls,row):
    from datetime import datetime, timedelta, timezone
    from hashlib import sha256
    from ozagia.core.consumer_intake import unique
    from ozagia.core.round_owner import check_lock

    pid,fd=row['pid'],row['owner_fd']
    require(type(pid) is int and pid>1 and type(fd) is int and fd>=3)
    check_lock(controls/'event.lock',fd,pid=pid)
    proc=Path('/proc')/str(pid)
    python=controls.parent/'ozagia-round-runtime/.venv/bin/python'
    program=controls.parents[2]/'docs/status/ozagia-events.py'
    expected=[python,'-IB',program,'--watch',str(fd)]
    require((proc/'cmdline').read_bytes().split(b'\0')==[os.fsencode(x) for x in expected]+[b'']
            and (proc/'exe').samefile(python))
    proof=row['evidence']
    renewal=json.loads(load(controls/'renewal.json'),object_pairs_hook=unique)
    renewal.pop('evaluated_at')
    require(proof['renewal']==sha256(json.dumps(renewal,sort_keys=True).encode()).hexdigest()
            and renewal['snapshot']==proof['snapshot'] and renewal['dispatch_authorized'] is False
            and renewal['approval'] is None and renewal['batches'])
    deadlines=[r['expires_at'] for r in renewal['batches']]
    if renewal['next_event'] is not None:
        deadlines.append(renewal['next_event'])
    for value in deadlines:
        delta=datetime.fromisoformat(value)-datetime(1970,1,1,tzinfo=timezone.utc)
        require(row['next_wake_us']<=delta//timedelta(microseconds=1))


def status_snapshot(path,guard):
    """Allow one atomic replacement before validation, never a changed publication proof."""
    import stat
    before=stamp(path)
    try:
        return load(path)
    except ValueError as error:
        after=stamp(path)
        if (str(error) not in ('changed input','changed input during read','replaced input')
                or not before or not after or before[:2]==after[:2]
                or not all(stat.S_ISREG(s[2]) and s[3]==1 for s in (before,after))):
            raise
        guard()
        raw=load(path)
        require(raw and stamp(path)==after)
        return raw


def await_publication(controls, reservation, runtime, *, timeout=3600, expected_revision=None,
                      checkpoint=None, extra_dirs=()):
    """Start once on a completed portfolio publication from a pinned live watcher."""
    import re
    from ozagia.core import bootstrap_review
    from ozagia.core.consumer_intake import unique
    from ozagia.core.sdk_tip import tracking, observe
    from ozagia.core.work_generation import digest

    require(re.fullmatch('[a-f0-9]{40}',runtime))
    require(expected_revision is None or re.fullmatch('[a-f0-9]{40}',expected_revision))
    paths=(controls,controls.parent,reservation,*extra_dirs)
    identities={p:p.lstat() for p in paths}
    status=controls/'event-status.json'
    deadline=time.monotonic()+timeout
    def current():
        if checkpoint is not None:
            checkpoint()
        for path,identity in identities.items():
            require(path.resolve(strict=True)==path and os.path.samestat(path.lstat(),identity))
            require(not any(os.path.lexists(path/k) for k in ('STOP','PAUSE')))
        info=reservation.lstat()
        require(info.st_uid==os.geteuid() and not info.st_mode&0o077 and not any(reservation.iterdir()))
        if time.monotonic()>=deadline:
            raise TimeoutError('portfolio publication deadline')

    with sdk_events.owner(reservation):
        current()
        with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                               'create,moved_to,move_self,delete_self,attrib','--format','%e %f','--',*paths],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                              env={'PATH':'/usr/bin','LC_ALL':'C'}) as monitor:
            try:
                for _ in range(2):
                    require(select.select([monitor.stderr],[],[],10)[0])
                    line=monitor.stderr.readline()
                require(line.strip()==b'Watches established.')
                print('Waiting for portfolio publication',file=sys.stderr,flush=True)
                discarded = False
                while True:
                    current()
                    before = stamp(status)
                    try:
                        raw=status_snapshot(status,current)
                    except ValueError as exc:
                        # No proof has been selected. Discard one unreadable notification only
                        # when a different regular status file has been published atomically.
                        import stat
                        from ozagia.core.consumer_intake import LIMIT
                        if discarded or str(exc) != 'invalid input file':
                            raise
                        discarded = True
                        current()
                        require(before and stat.S_ISREG(before[2]) and before[3] == 1 and before[4] <= LIMIT)
                        while True:
                            current()
                            if not select.select([monitor.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                                raise TimeoutError('no replacement status publication') from exc
                            notice = monitor.stdout.readline()
                            require(notice and b'SELF' not in notice.split()[0])
                            if notice.strip() == b'MOVED_TO event-status.json':
                                after = stamp(status)
                                require(after and stat.S_ISREG(after[2]) and after[3] == 1 and after[4] <= LIMIT)
                                if after[:2] != before[:2]:
                                    break
                        continue
                    row=json.loads(raw,object_pairs_hook=unique) if raw else {}
                    if (row.get('phase')=='idle' and row['evidence']['runtime']==runtime
                            and (expected_revision is None or
                                 bootstrap_review.read_pair(controls)[0]['sdk_tip']['tracking']==expected_revision)):
                        proof=row['evidence']
                        pid,fd=row['pid'],row['owner_fd']
                        require(type(pid) is int and pid>0 and type(fd) is int and fd>=0)
                        confirm_watcher(controls,row)
                        queue,review=bootstrap_review.read_pair(controls)
                        tip=observe(tracking(controls))
                        require(queue['pins']['runtime']==runtime and queue['snapshot']==proof['snapshot']
                                and tip and tip!='invalid' and queue['sdk_tip']['tracking']==tip
                                and (expected_revision is None or tip==expected_revision)
                                and proof['dispatch_authorized'] is False and proof['approval'] is None)
                        current()
                        require(load(status)==raw and type(row['next_wake_us']) is int
                                and row['next_wake_us']>time.time_ns()//1000)
                        confirm_watcher(controls,row)
                        current()
                        require(load(status)==raw and observe(tracking(controls))==tip)
                        return dict(runtime=runtime,watcher=pid,revision=tip,snapshot=proof['snapshot'],
                                    publication=digest([queue,review]),dispatch_authorized=False)
                    if not select.select([monitor.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                        current()
                        raise TimeoutError('portfolio publication deadline')
                    event=monitor.stdout.readline()
                    require(event and b'SELF' not in event.split()[0])
            finally:
                monitor.terminate()
