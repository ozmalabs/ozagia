"""Bounded listener handoff. Run a reviewed local workload once and compare standby replay."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile

from ozagia.core.consumer_intake import unique, load, parse
from ozagia.core.media_delivery import git
from ozagia.core.project_backup import _publish_no_replace
from .local_authority import require
from .portfolio_replay import compare
from .sdk_events import owner
from . import sdk_integration, overview_transfer


def listener_failure(code,raw,err):
    from .sdk_events import HANDOFF_PHASES
    allowed={b'SDK handoff phase: '+phase.encode():phase for phase in HANDOFF_PHASES.values()}
    phases=[allowed[line] for line in err.splitlines() if line in allowed]
    return dict(exit_code=code,stdout_bytes=len(raw),stderr_sha256=sha256(err).hexdigest(),
                phase=phases[0] if len(phases)==1 else 'unknown',
                waiting=b'waiting for publication' in err,approval=None,acceptance=None)


def predecessor_folder(root,base,source,revision):
    """Read only the verifier profile committed at the configured predecessor revision."""
    import re
    from ozagia.core.work_generation import digest
    require(re.fullmatch('[0-9a-f]{40}',revision) and re.fullmatch('[0-9a-f]{40}',base))
    path='src/ozagia/integrations/ozma/sdk_storage_verifier.py'
    require(git(source,'ls-tree',revision,'--',path).startswith(b'100644 blob '))
    profile=digest(git(source,'show',revision+':'+path).hex())
    folder=root/'.ozagia/sdk-candidates'/(base+'-'+profile)
    require(folder.resolve(strict=True)==folder and folder.is_dir())
    return folder


def evidence(root, bundle, coordinator, event, writer_pid, guard, *, predecessor=None):
    guard()
    for d in (root/'.ozagia',bundle,coordinator,coordinator/'.ozagia'):
        require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
    prepared=event['prepared']
    base=prepared['base']
    folder=(sdk_integration.candidate_folder(root,base) if predecessor is None else
            predecessor_folder(root,base,*predecessor))
    verification=folder/'verification.json'
    saved=json.loads(load(verification),object_pairs_hook=unique)
    require(saved['writer_pid']==writer_pid and saved['assessment']==prepared['assessment']
            and saved['writer_lease']==prepared['writer_lease'] and saved['commit']==prepared['candidate'])
    sdk_integration.check_roles(folder,saved)
    transfer=event['overview_transfer']
    scope=transfer['scope']
    source=event['overview_integration']['base']
    require(scope==overview_transfer.digest([source,transfer['revision'],transfer['tree']]))
    target=bundle/('transfer-'+scope)
    audit=overview_transfer.audit(target,scope,source,transfer['revision'])
    require(all(transfer[k]==v for k,v in audit.items()))
    require(git(target/'private.git','rev-parse',overview_transfer.REF).decode().strip()==transfer['revision'])
    require(git(coordinator,'rev-parse','refs/ozagia/review/'+base).decode().strip()==prepared['candidate'])
    journals=list((root/'.ozagia').rglob('stream-events.jsonl'))
    require(len(journals)==2)
    paths=[*journals,verification,folder/'mock-leases.sqlite',target/'phases.json',target/'roles.sqlite',
           target/'private.git/logs'/overview_transfer.REF]
    hashes={}
    for path in paths:
        require(path.resolve(strict=True)==path and path.is_file() and path.stat().st_size<16777216)
        hashes[str(path)]=sha256(path.read_bytes()).hexdigest()
    guard()
    return hashes


def controls_guard(folder, controls, root):
    identities={d:d.lstat() for d in (folder,controls,root)}
    def guard():
        for d,info in identities.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
        require(folder.stat().st_uid==os.geteuid() and not folder.stat().st_mode & 0o077)
        require(not any(os.path.lexists(d/n) for d in (*identities,root/'.ozagia') for n in ('STOP','PAUSE')))
    guard()
    return guard


def reserve(folder, controls, root):
    guard=controls_guard(folder,controls,root)
    require(not any(folder.iterdir()))
    (folder/'reserved').open('xb').close()
    return guard


def retain(folder, name, raw, guard):
    require(0<len(raw)<=4194304)
    guard()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path=Path(tmp)/'result'
        with path.open('xb') as out:
            os.fchmod(out.fileno(),0o600)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        guard()
        _publish_no_replace(path,folder/name)
    fd=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return sha256(raw).hexdigest()


STORAGE_BASELINE='3dc662d36f2c5c8f0b716042bd6c4f043f2378e3f7e88ff2857e02a37dd88b15'


def detached_evidence(prepared,row):
    from ozagia.core.work_generation import digest
    require(row['candidate']==prepared['candidate'] and row['tree']==prepared['tree']
            and row['base']==prepared['base'] and row['approval'] is row['acceptance'] is None
            and row['dispatch_authorized'] is False and row['contract']==prepared['review_packet']['contract'])
    tests=row['tests']
    selected=[t for t in prepared['assessment']['tests'] if t.startswith('test_storage_supplement.')]
    require(digest(tests[:13])==STORAGE_BASELINE)
    require(row['inventory']==digest(tests) and row['passed']==len(tests)==len(set(tests))==len(selected)+13
            and tests[13:]==selected and all(t.startswith(('test_storage_reference.','test_storage_query.'))
                                            for t in tests[:13]))
    return row


def completed(args, root, controls, folder, pin):
    """Read back a completed operation. Never enter the listener on restart."""
    from .sdk_self_check import pinned_report
    from . import portfolio_event
    guard=controls_guard(folder,controls,root)
    path=folder/'comparison.json'
    raw,check=pinned_report(path,pin,guard)
    summary=parse(raw)
    first,check_first=pinned_report(folder/'first.json',summary['first_pin'],guard)
    replay,check_replay=pinned_report(folder/'replay.json',summary['replay_pin'],guard)
    event=json.loads(first,object_pairs_hook=unique)
    private=getattr(args,'prepare_next',False)
    expected=compare(event,json.loads(replay,object_pairs_hook=unique),**({'private':True} if private else {}))
    require(summary['first_pid']!=summary['standby_pid'])
    require(event['ozagia']['revision']==args.revision and event['ozagia']['base']==args.base
            and (private or event['tracking_comparison']['hosted']['review_digest']==args.pin))
    require(args.os_ci[1:]==['push',str(event['os_ci']['run']),str(event['os_ci']['attempt'])])
    require(Path(event['prepared']['review_checkout']['path']).parent==Path(args.review))
    require(overview_transfer.digest(parse(load(Path(args.plan))))==args.pin)
    require(git(root,'rev-parse','HEAD').decode().strip()==event['revision'])
    if args.capture_dir:
        wake,check_wake=pinned_report(folder/'wake.json',summary['wake_sha256'],guard)
        trigger=parse(wake)
        require(trigger['plan']==args.pin and private==(trigger['base']==trigger['revision']))
        require(portfolio_event.match(trigger,event)==wake)
        expected['wake_sha256']=summary['wake_sha256']
        check_wake()
    options={}
    if getattr(args,'predecessor_source',None):
        options['predecessor']=(args.predecessor_source,args.revision)
    hashes=evidence(root,Path(args.bundle),Path(args.coordinator),event,summary['first_pid'],guard,**options)
    proof=event['overview_integration']
    require(proof['report_file']==proof['report_sha256']+'-tests.json')
    _,check_suite=pinned_report(Path(args.bundle)/proof['report_file'],proof['report_sha256'],guard)
    expected.update(unchanged_files=len(hashes),evidence_digest=overview_transfer.digest(hashes),
                    **{k:summary[k] for k in ('first_pin','replay_pin','first_pid','standby_pid')})
    if getattr(args,'detached_storage',False):
        expected['detached_storage']=detached_evidence(event['prepared'],summary['detached_storage'])
    require(overview_transfer.digest(expected)==overview_transfer.digest(summary))
    check_first()
    check_replay()
    check_suite()
    if args.capture_dir:
        check_wake()
    check()
    return dict(summary,reused=True)


def reconcile(args,root,controls,folder,summary,guard):
    """Read a verified successor without re-entering any work selection path."""
    from . import sdk_events, portfolio_replay
    from .sdk_self_check import pinned_report
    from ozagia.core.work_generation import digest
    require(summary['status']=='review_required' and summary['sdk'] is None and summary['sdk_capture'] is None)
    raw,check=pinned_report(folder/'first.json',summary['first_pin'],guard)
    event=parse(raw)
    plan,pin=args.reconcile_sdk
    require(pin!=args.pin)
    guard()
    result=sdk_events._compare_tracking(root,event,(controls,Path(plan).absolute(),pin),
                                        portfolio=True,coordinator=Path(args.coordinator))
    check()
    tracking=result['tracking_comparison']
    if tracking.get('verified') is not True or result.get('coordinator_readback',{}).get('status')!='matched':
        return dict(status='held',reason=tracking.get('reason','coordinator comparison incomplete'),
                    candidate=summary['candidate'],acceptance=None,approval=None,dispatch_authorized=False)
    require(digest({k:v for k,v in result.items() if k not in ('tracking_comparison','coordinator_readback')})==digest(event))
    prepared=event['prepared']
    portfolio_replay.check_integration(result,event['revision'],prepared,prepared['assessment'],prepared['local'],prepared['coordinator'])
    hosted=tracking['hosted']
    require(hosted['review_digest']==pin and hosted['revision']!=event['revision'])
    require(digest(evidence(root,Path(args.bundle),Path(args.coordinator),event,summary['first_pid'],guard))==summary['evidence_digest'])
    check()
    return dict(status='matched',scope='private candidate and verified SDK successor',
                comparison=args.completed_pin,candidate=summary['candidate'],base=event['revision'],
                revision=hosted['revision'],tree=prepared['tree'],capture=hosted['capture'],
                review_digest=pin,coordinator=result['coordinator_readback'],jobs=hosted['jobs'],steps=hosted['steps'],
                approval=None,acceptance=None,live_handover=False,dispatch_authorized=False)


def wait_review(directory, candidate, guard, *, watch=(), timeout=3600):
    """Only a separate, configured review directory can supply the next review."""
    import time
    import re
    from ozagia.core.consumer_intake import stamp
    require(re.fullmatch('[a-f0-9]{40}', candidate))
    directory=Path(directory).absolute()
    info=directory.lstat()
    target=directory/(candidate+'.review.json')
    deadline=time.monotonic()+timeout

    def current():
        guard()
        require(time.monotonic()<deadline and directory.resolve(strict=True)==directory and directory.is_dir())
        now=directory.lstat()
        require(os.path.samestat(now,info) and now.st_uid==os.geteuid() and not now.st_mode&0o077)
        require(not any(os.path.lexists(directory/n) for n in ('STOP','PAUSE')))

    current()
    with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                           'create,moved_to,delete_self,move_self,attrib','--format','%e','--',str(directory),*map(str,watch)],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,env={'PATH':'/usr/bin','LC_ALL':'C'}) as monitor:
        try:
            for _ in range(2):
                require(select.select([monitor.stderr],[],[],10)[0])
                line=monitor.stderr.readline()
            require(line.strip()==b'Watches established.')
            while True:
                current()
                before=stamp(target)
                if before is not None:
                    receipt=parse(load(target))
                    require(set(receipt)=={'candidate','pin'} and receipt['candidate']==candidate
                            and re.fullmatch('[a-f0-9]{64}',receipt['pin']))
                    plan=directory/(candidate+'.plan.json')
                    require(overview_transfer.digest(parse(load(plan)))==receipt['pin'] and before==stamp(target))
                    current()
                    return plan,receipt['pin']
                remaining=deadline-time.monotonic()
                require(remaining>0 and select.select([monitor.stdout],[],[],remaining)[0])
                require(monitor.stdout.readline())
        finally:
            monitor.terminate()


def wait_predecessor(args,check,*,timeout=3600):
    """Subscribe to a configured operation, then verify it without running its writer."""
    from ozagia.core.consumer_intake import stamp
    from ozagia.core.work_generation import digest
    from .sdk_premerge import capacity_slot
    import time
    import re

    directory,key,pin=args.after_operation
    require(re.fullmatch('[a-f0-9]{64}',key) and re.fullmatch('[a-f0-9]{64}',pin))
    directory=Path(directory).absolute()
    require(directory!=Path(args.operation_dir).absolute() and directory.resolve(strict=True)==directory)
    request=directory/(key+'.request.json')
    receipt=directory/(key+'.completed.json')
    info=directory.lstat()
    start=stamp(request)
    raw=load(request)
    require(raw and sha256(raw).hexdigest()==pin and start==stamp(request))
    prior=argparse.Namespace(**parse(raw))
    require(not prior.prepare_next and not prior.follow_review and prior.initialize and not prior.completed_pin)
    require(prior.operation_dir==str(directory) and prior.state==args.state and prior.lock==args.lock
            and prior.reviewed_history==args.reviewed_history and prior.revision==args.base
            and prior.on_publication==args.on_publication and prior.os_ci==args.os_ci)
    require(key==digest(dict(runtime=prior.on_publication,history=prior.reviewed_history[2],
                             revision=prior.revision,base=prior.base,state=prior.state,os_ci=prior.os_ci)))
    folder,root,state=Path(prior.output),Path(prior.sdk),Path(prior.state)
    work=Path(prior.review)
    require(work.parent==directory.parent and work!=directory and work.resolve(strict=True)==work)
    require(folder==work/'results' and root==work/'sdk' and Path(prior.bundle)==work/'bundle'
            and Path(prior.coordinator)==work/'coordinator')
    dirs={directory,work,state,state.parent,Path(args.operation_dir),Path(args.review)}
    identities={p:p.lstat() for p in dirs}
    deadline=time.monotonic()+timeout
    def guard():
        check()
        for d,old in identities.items():
            require(d.resolve(strict=True)==d and os.path.samestat(d.lstat(),old))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        now=directory.lstat()
        require(os.path.samestat(now,info) and now.st_uid==os.geteuid() and not now.st_mode&0o077)
        require(stamp(request)==start)
    guard()
    with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                           'create,moved_to,move_self,delete_self,attrib,delete,moved_from','--format','%e','--',*dirs],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                          env={'PATH':'/usr/bin','LC_ALL':'C'}) as monitor:
        try:
            for _ in range(2):
                require(select.select([monitor.stderr],[],[],10)[0])
                line=monitor.stderr.readline()
            require(line.strip()==b'Watches established.')
            while True:
                guard()
                if time.monotonic()>=deadline:
                    raise TimeoutError('predecessor incomplete')
                saved=stamp(receipt)
                if saved is not None:
                    break
                if not select.select([monitor.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                    guard()
                    raise TimeoutError('predecessor incomplete')
                require(monitor.stdout.readline())
        finally:
            monitor.terminate()
    lock=Path(args.lock)
    with owner(folder),owner(root),capacity_slot(lock,folder,state,True) as capacity:
        guard()
        require(os.path.samestat(lock.lstat(),capacity) and stamp(receipt)==saved)
        record=parse(load(receipt))
        require(record['operation']==key and record['request']==pin)
        manifest=Path(args.reviewed_history[1]).absolute()
        history=parse(load(manifest))
        require(digest(history)==args.reviewed_history[2] and history['schema']=='org.ozagia.sdk-storage-history/2')
        last=history['rows'][-1]
        prior.pin,prior.plan=record['review'],record['plan']
        require(prior.pin==last['review_pin'] and prior.plan==str(
            manifest.parent/('sdk-'+last['mergeCommit']['oid'][:8]+'-review.json')))
        prior.predecessor_source=Path(args.source).resolve(strict=True)
        summary=completed(prior,root,state,folder,record['completed'])
        require(summary['status']=='matched' and summary['reused'] is True and summary['sdk']==last['mergeCommit']['oid'])
        require(stamp(receipt)==saved and load(request)==raw)
        guard()
        return dict(operation=key,completed=record['completed'],sdk=summary['sdk'],review=prior.pin)


def native_follow(args,result,check):
    from . import sdk_media
    if getattr(args,'stage_review',None):
        from .sdk_premerge import capacity_slot
        destination=Path(args.stage_review).absolute()
        lock=Path(args.lock)
        with capacity_slot(lock,destination,Path(args.state),True) as info:
            def guard():
                check()
                require(os.path.samestat(info,lock.lstat()))
            staged=overview_transfer.stage_review(args.source,args.bundle,Path(args.output)/'first.json',
                                                  result['first_pin'],args.state,guard,destination)
            guard()
            require(staged['head']==result['overview'] and staged['ledger']==result['overview_ledger'])
            result=dict(result,staged=staged)
            if getattr(args,'stage_suite',None):
                from . import merge_tests
                from .sdk_self_check import pinned_report
                try:
                    raw,stable=pinned_report(Path(args.output)/'first.json',result['first_pin'],guard)
                    proof=parse(raw)['overview_integration']
                    require(proof['report_file']==proof['report_sha256']+'-tests.json')
                    record={k:v for k,v in staged.items() if k not in ('path','reused')}
                    suite=merge_tests.staged_suite(destination/'ozagia',record,Path(args.bundle)/proof['report_file'],
                                                   proof['report_sha256'],args.stage_suite,stable,route_manifest=args.route)
                    stable()
                except (ValueError,OSError,KeyError,subprocess.SubprocessError):
                    suite=dict(status='held',approval=None,dispatch_authorized=False)
                guard()
                result=dict(result,stage_suite=suite)
    if not getattr(args,'native_follow',None):
        return result
    packet,output,sdk=map(Path,args.native_follow)
    check()
    try:
        row=sdk_media.gateway_follow(args.controller,packet,output,args.state,args.lock,args.output,
                                     result['completed_pin'],provider=(args.os,sdk),checkpoint=check,media_patch=getattr(args,'media_patch',None))
        require(row['sdk']==result['sdk'])
    except (ValueError,OSError,subprocess.SubprocessError,TimeoutError):
        row=dict(status='held',reason='native comparison incomplete',dispatch_authorized=False)
    check()
    return dict(result,native=row)


def durable_run(args):
    """One coordinator reservation per reviewed operation, including failed attempts."""
    from ozagia.core.work_generation import digest
    from ozagia.core.consumer_intake import stamp
    from .sdk_events import owner
    import re

    require(args.on_publication and args.initialize and args.reviewed_history and not args.completed_pin)
    require(bool(args.prepare_next)==bool(args.follow_review))
    require(not (args.reconcile_sdk or args.plan or args.pin
                 or args.capture_merged) and args.capture_dir)
    state=Path(args.state).absolute()
    ledger=Path(args.operation_dir).absolute()
    work=Path(args.review).absolute()
    require(ledger.resolve(strict=True)==ledger and work.resolve(strict=True)==work)
    require(ledger!=work and ledger not in work.parents and work not in ledger.parents)
    require(ledger.parent==work.parent and ledger!=state and state not in ledger.parents)
    require(Path(args.output)==work/'results' and Path(args.sdk)==work/'sdk')
    identities={p:p.lstat() for p in (ledger,state,state.parent,work)}
    def check():
        for p,expected in identities.items():
            now=p.lstat()
            require(p.resolve(strict=True)==p and os.path.samestat(now,expected) and p.is_dir())
            require(not any(os.path.lexists(p/n) for n in ('STOP','PAUSE')))
            if p in (ledger,work):
                require(now.st_uid==os.geteuid() and not now.st_mode&0o077)
    check()
    identity=digest(dict(runtime=args.on_publication,history=args.reviewed_history[2],
                         revision=args.revision,base=args.base,state=str(state),os_ci=args.os_ci))
    if args.prepare_next:
        inbox=Path(args.follow_review).absolute()
        require(inbox.parent==work.parent and inbox not in (work,ledger) and inbox.resolve(strict=True)==inbox)
        require(inbox.is_dir() and inbox.stat().st_uid==os.geteuid() and not inbox.stat().st_mode&0o077)
        identity=digest(['private',identity])
    if getattr(args,'native_follow',None):
        require(not args.prepare_next and len(args.native_follow)==3)
        output=Path(args.native_follow[1]).absolute()
        require(output.parent==work.parent and output not in (ledger,work))
    if getattr(args,'stage_review',None):
        stage=Path(args.stage_review).absolute()
        require(not args.prepare_next and stage.parent==work.parent and stage not in (work,ledger))
        require(not getattr(args,'native_follow',None) or stage!=output)
        if getattr(args,'stage_suite',None):
            suite=Path(args.stage_suite).absolute()
            require(suite.parent==work.parent and suite not in (work,ledger,stage))
            require(not getattr(args,'native_follow',None) or suite!=output)
    request=json.dumps(vars(args),sort_keys=True,allow_nan=False).encode()
    start=identity+'.request.json'
    finish=identity+'.completed.json'
    with owner(ledger):
        check()
        prior=stamp(ledger/start)
        if prior is None:
            require(not os.path.lexists(ledger/finish) and not any(work.iterdir()))
            secret=None
            if getattr(args,'after_operation',None):
                require(args.prepare_next)
                secret=os.environ.pop('OZAGIA_LOCAL_REVIEW_KEY',None)
                require(secret)
                args.predecessor=wait_predecessor(args,check)
            retain(ledger,start,request,check)
            prior=stamp(ledger/start)
            def record(summary,pin):
                check()
                require(stamp(ledger/start)==prior and load(ledger/start)==request)
                raw=load(Path(args.output)/'comparison.json')
                require(raw==json.dumps(summary,sort_keys=True).encode() and pin==sha256(raw).hexdigest())
                require(summary['status']==('review_required' if args.prepare_next else 'matched'))
                if args.prepare_next:
                    require(summary['sdk'] is None and summary['sdk_capture'] is None)
                receipt=dict(operation=identity,request=sha256(request).hexdigest(),completed=pin,
                             review=args.pin,plan=args.plan)
                retain(ledger,finish,json.dumps(receipt,sort_keys=True).encode(),check)
            if args.prepare_next:
                args.record_private=record
            result=run(args,local_key=secret) if secret else run(args)
            check()
            if not args.prepare_next:
                record(result,sha256(json.dumps(result,sort_keys=True).encode()).hexdigest())
            receipt=parse(load(ledger/finish))
            require(receipt['operation']==identity and receipt['request']==sha256(request).hexdigest())
            if args.prepare_next:
                require(receipt['completed']==args.completed_pin)
            return native_follow(args,dict(result,operation=identity,completed_pin=receipt['completed']),check)
        require(load(ledger/start)==request)
        saved=stamp(ledger/finish)
        if saved is None:
            raise PermissionError('incomplete reservation; inspect before recovery')
        receipt=parse(load(ledger/finish))
        require(receipt['operation']==identity and receipt['request']==sha256(request).hexdigest())
        args.completed_pin=receipt['completed']
        require(re.fullmatch('[a-f0-9]{64}',args.completed_pin))
        require(set(receipt)=={'operation','request','completed','review','plan'})
        manifest=Path(args.reviewed_history[1]).absolute()
        data=parse(load(manifest))
        require(digest(data)==args.reviewed_history[2])
        last=data['rows'][-1]
        require(receipt['review']==last['review_pin'] and receipt['plan']==str(
            manifest.parent/('sdk-'+last['mergeCommit']['oid'][:8]+'-review.json')))
        args.pin,args.plan=receipt['review'],receipt['plan']
        require(args.pin and args.plan)
        args.initialize=False
        args.on_publication=args.reviewed_history=None
        check()
        result=run(args)
        check()
        if args.prepare_next:
            require(result['status'] in ('matched','held') and args.completed_pin==receipt['completed'])
        else:
            require(result['reused'] is True and result['status']=='matched')
        require(stamp(ledger/start)==prior and stamp(ledger/finish)==saved)
        return native_follow(args,dict(result,operation=identity,completed_pin=args.completed_pin),check)


def run(args,*,local_key=None):
    require(sys.flags.isolated and sys.flags.dont_write_bytecode)
    root,controls,folder=[Path(p).absolute() for p in (args.sdk,args.state,args.output)]
    require(root!=folder and root not in folder.parents and folder not in root.parents)
    require(args.os_ci[1]=='push')
    key=os.environ.pop('OZAGIA_LOCAL_REVIEW_KEY',None) or local_key
    if getattr(args,'on_publication',None):
        from . import portfolio_event
        require(args.initialize and args.reviewed_history and not args.completed_pin and key)
        publication=portfolio_event.await_publication(controls,Path(args.review).absolute(),args.on_publication)
    else:
        publication=None
    if getattr(args,'reviewed_history',None):
        from . import portfolio_event
        require(args.capture_dir and not (args.plan or args.pin or args.capture_merged))
        portfolio_event.reviewed_delivery(args,controls)
        if publication:
            require(parse(load(Path(args.plan)))['revision']==publication['revision'])
            if getattr(args,'predecessor',None):
                require(args.predecessor['sdk']==publication['revision'] and args.predecessor['review']==args.pin)
                publication['predecessor']=args.predecessor
    cmd=[sys.executable,'-IB','-m','ozagia.check','--sdk-roles','--watch','--once','--heavy-lock',args.lock,
         '--prepare-storage','--local-review','--review-dir',args.review,'--coordinator-checkout',args.coordinator,
         '--portfolio-readers',str(controls.parent),'--schema-readers',args.packages,
         '--media',args.controller,'--ozmaos',args.os,'--os-ci',*args.os_ci,
         '--ozagia',args.source,args.revision,'--integration-base',args.base,
         '--overview-bundle',args.bundle,'--verify-overview-bundle','--overview-transfer',str(controls),
         ]
    require(not args.reconcile_sdk or (args.prepare_next and args.completed_pin))
    require(not args.follow_review or (args.prepare_next and not args.reconcile_sdk))
    if args.follow_review:
        directory=Path(args.follow_review).absolute()
        require(args.capture_dir and directory.resolve(strict=True)==directory)
        for peer in (folder,root,Path(args.capture_dir).absolute(),Path(args.coordinator).absolute(),Path(args.bundle).absolute()):
            require(directory!=peer and peer not in directory.parents and directory not in peer.parents)
        identity=directory.lstat()
        require(directory.is_dir() and not identity.st_mode&0o077 and identity.st_uid==os.geteuid())
    if args.prepare_next:
        require(args.capture_dir)
    else:
        cmd+=['--compare-tracking','--portfolio-tracking','--discover-ci','--hosted-ci',str(controls),args.plan,args.pin,
              '--wait-publication']
    if args.route:
        cmd+=['--overview-route-manifest',args.route]
    def follow(summary,pin,guard):
        from .sdk_premerge import capacity_slot
        from ozagia.core.consumer_intake import stamp
        args.completed_pin=pin
        locked={}
        def check():
            guard()
            now=directory.lstat()
            require(directory.resolve(strict=True)==directory and os.path.samestat(now,identity)
                    and now.st_uid==os.geteuid() and not now.st_mode&0o077)
            require(all(stamp(path)==prior for path,prior in locked.items()))
            require(not any(os.path.lexists(d/n) for d in (directory,controls.parent,root/'.ozagia') for n in ('STOP','PAUSE')))
        check()
        if getattr(args,'record_private',None):
            args.record_private(summary,pin)
            check()
        print(json.dumps(dict(summary,completed_pin=pin),sort_keys=True),flush=True)
        args.reconcile_sdk=wait_review(directory,summary['candidate'],check,watch=(controls,controls.parent,root,root/'.ozagia',folder))
        plan,review_pin=args.reconcile_sdk
        receipt=directory/(summary['candidate']+'.review.json')
        locked.update({p:stamp(p) for p in (plan,receipt)})
        require(parse(load(receipt))==dict(candidate=summary['candidate'],pin=review_pin))
        require(overview_transfer.digest(parse(load(plan)))==review_pin)
        check()
        lock=Path(args.lock).absolute()
        with capacity_slot(lock,folder,controls,True) as info:
            check()
            require(os.path.samestat(lock.lstat(),info))
            saved=completed(args,root,controls,folder,pin)
            result=reconcile(args,root,controls,folder,saved,check)
            check()
            return result

    if getattr(args,'initialize',False):
        from . import portfolio_event
        require(args.capture_dir and not args.completed_pin and key)
        portfolio_event.initialize(args,controls)
    with owner(folder):
        if args.completed_pin is not None:
            from .sdk_premerge import capacity_slot
            guard=controls_guard(folder,controls,root)
            lock=Path(args.lock).absolute()
            with owner(root):
                with capacity_slot(lock,folder,controls,True) as info:
                    guard()
                    require(os.path.samestat(lock.lstat(),info))
                    summary=completed(args,root,controls,folder,args.completed_pin)
                    if args.reconcile_sdk:
                        return reconcile(args,root,controls,folder,summary,guard)
                if args.follow_review:
                    return follow(summary,args.completed_pin,guard)
                return summary
        require(key and (not args.capture_merged or args.capture_dir))
        guard=reserve(folder,controls,root)
        wake=None
        with owner(root):
            require(not os.path.lexists(root/'.ozagia'))
            if args.capture_dir:
                from . import portfolio_event
                wake=portfolio_event.wait(args,root,controls,folder,guard)
                if publication:
                    require(wake['snapshot']==publication['snapshot'] and wake['revision']==publication['revision'])
                    wake['publication']=publication
                retain(folder,'wake.json',json.dumps(wake,sort_keys=True).encode(),guard)
        def snapshot(raw):
            return evidence(root,Path(args.bundle),Path(args.coordinator),
                            json.loads(raw,object_pairs_hook=unique),first.pid,guard)

        # The first process reports ownership while holding the checkout
        # lock. It waits at the barrier until standby confirms contention.
        with subprocess.Popen(cmd+['--handoff-barrier'],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,env=dict(os.environ,OZAGIA_LOCAL_REVIEW_KEY=key)) as first:
            try:
                require(select.select([first.stderr],[],[],30)[0] and first.stderr.readline().strip()==b'SDK checkout claimed')
                guard()
                with subprocess.Popen(cmd+['--standby','--handoff-barrier'],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as second:
                    try:
                        require(select.select([second.stderr],[],[],30)[0] and
                                second.stderr.readline().strip()==b'SDK listener waiting for checkout release')
                        try:
                            with owner(root):
                                raise PermissionError('owner lost')
                        except ValueError as exc:
                            require('owner already active' in str(exc))
                        guard()
                        raw,err=first.communicate(b'continue\n',timeout=4200)
                        if first.returncode:
                            diagnostic=listener_failure(first.returncode,raw,err)
                            retain(folder,'first-failure.json',json.dumps(diagnostic).encode(),guard)
                            if not raw:
                                raise RuntimeError('first listener exited without a report; inspect first-failure.json')
                        pin=retain(folder,'first.json',raw,guard)
                        require(first.returncode==0)
                        require(select.select([second.stderr],[],[],30)[0] and second.stderr.readline().strip()==b'SDK checkout claimed')
                        guard()
                        before=snapshot(raw)
                        replay,err=second.communicate(b'continue\n',timeout=2500)
                        if second.returncode:
                            diagnostic=listener_failure(second.returncode,replay,err)
                            retain(folder,'standby-failure.json',json.dumps(diagnostic).encode(),guard)
                            if not replay:
                                raise RuntimeError('standby exited without a report; inspect standby-failure.json')
                        again=retain(folder,'replay.json',replay,guard)
                        require(second.returncode==0)
                    finally:
                        if second.poll() is None:
                            second.terminate()
            finally:
                if first.poll() is None:
                    first.terminate()
        guard()
        with owner(root):
            require('candidate_checks' in parse(raw) and before==snapshot(replay))
            result=compare(parse(raw),parse(replay),private=args.prepare_next)
            if wake:
                expected=portfolio_event.match(wake,json.loads(raw,object_pairs_hook=unique))
                require(load(folder/'wake.json')==expected)
                result['wake_sha256']=sha256(expected).hexdigest()
            result.update(first_pid=first.pid,standby_pid=second.pid,first_pin=pin,replay_pin=again,
                          unchanged_files=len(before),evidence_digest=overview_transfer.digest(before))
            if getattr(args,'detached_storage',False):
                from .sdk_review_packet import detached_suite
                from .sdk_premerge import capacity_slot
                lock=Path(args.lock).absolute()
                with capacity_slot(lock,folder,controls,True) as capacity:
                    from .sdk_self_check import pinned_report
                    _,check_first=pinned_report(folder/'first.json',pin,guard)
                    _,check_replay=pinned_report(folder/'replay.json',again,guard)
                    def stable():
                        check_first()
                        check_replay()
                        require(os.path.samestat(lock.lstat(),capacity))
                    prepared=parse(raw)['prepared']
                    suite=detached_suite(prepared,Path(args.packages),Path(args.review),stable)
                    stable()
                    require(before==snapshot(raw))
                    result['detached_storage']=detached_evidence(prepared,suite)
            completed_pin=retain(folder,'comparison.json',json.dumps(result,sort_keys=True).encode(),guard)
            if args.follow_review:
                return follow(result,completed_pin,guard)
            return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('sdk','state','output','review','coordinator','controller','os','source','packages','lock','bundle'):
        parser.add_argument('--'+name,required=True,type=lambda p:str(Path(p).absolute()))
    parser.add_argument('--plan',type=lambda p:str(Path(p).absolute()))
    parser.add_argument('--pin')
    parser.add_argument('--await-inventory',action='store_true',help='subscribe for an independently pinned paired history before initialization')
    parser.add_argument('--reviewed-history',nargs=3,metavar=('CHECKOUT','MANIFEST','PIN'))
    for name in ('revision','base'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--route',type=lambda p:str(Path(p).absolute()))
    parser.add_argument('--detached-storage',action='store_true',help='run the complete exported storage test projection before announcing completion')
    parser.add_argument('--stage-suite',help='private sibling directory for an isolated staged suite and replay')
    parser.add_argument('--stage-review',help='private sibling directory for the detached review checkout')
    parser.add_argument('--media-patch')
    parser.add_argument('--native-follow',nargs=3,metavar=('GATEWAY_PACKET','OUTPUT','SDK'))
    parser.add_argument('--after-operation',nargs=3,metavar=('DIRECTORY','OPERATION','REQUEST_SHA256'))
    parser.add_argument('--operation-dir',help='separate private directory for one-shot admission and completed restart')
    parser.add_argument('--on-publication',metavar='RUNTIME',help='wait for the pinned watcher to publish an idle portfolio')
    parser.add_argument('--initialize',action='store_true',help='populate an empty private review directory from the pinned portfolio SDK')
    parser.add_argument('--follow-review',help='wait up to one hour for a separately supplied successor review')
    parser.add_argument('--reconcile-sdk',nargs=2,metavar=('MERGE_PLAN','MERGE_PIN'))
    parser.add_argument('--prepare-next',action='store_true',help='use the captured revision as the base for a new private candidate')
    parser.add_argument('--capture-dir',help='wait for the reviewed SDK run array before starting the handoff')
    parser.add_argument('--capture-merged',nargs=6,metavar=('HISTORY','PR','HEAD','TREE','BRANCH_CAPTURE','BRANCH_PIN'))
    parser.add_argument('--completed-pin',help='verify a completed comparison by SHA256 without launching workers')
    parser.add_argument('--os-ci',nargs=4,required=True)
    args=parser.parse_args()
    if args.await_inventory and not (args.operation_dir and args.reviewed_history and args.on_publication):
        parser.error('--await-inventory requires a durable publication and reviewed history')
    if args.stage_suite and not args.stage_review:
        parser.error('--stage-suite requires --stage-review')
    if args.stage_review and not args.operation_dir:
        parser.error('--stage-review requires durable comparison')
    if args.media_patch and not args.native_follow:
        parser.error('--media-patch requires --native-follow')
    if args.native_follow and not args.operation_dir:
        parser.error('--native-follow requires durable comparison')
    if args.after_operation and not (args.operation_dir and args.prepare_next):
        parser.error('--after-operation requires private durable work')
    if not args.reviewed_history and not (args.plan and args.pin):
        parser.error('specify --plan and --pin or --reviewed-history')
    print(json.dumps(durable_run(args) if args.operation_dir else run(args),sort_keys=True))
