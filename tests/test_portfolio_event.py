from types import SimpleNamespace
import json
import shutil

import pytest

from ozagia.integrations.ozma import portfolio_event as event
from ozagia.core.work_generation import digest


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
@pytest.mark.parametrize('fault',['none','wrong','pause','tip','pin','missing','public','produce','mismatch','existing','next','wrong_base','produce_next'])
def test_capture_gate(tmp_path,monkeypatch,fault):
    base,revision='a'*40,'b'*40
    controls,root,folder,incoming=[tmp_path/n for n in ('state','sdk','results','incoming')]
    for path in (controls,root,folder,incoming):
        path.mkdir(mode=0o700)
    lock=tmp_path/'lock'
    lock.touch()
    rows=[dict(run=1)]
    profile=dict(schema='org.ozagia.sdk-ci-review/1',revision=revision,capture=digest(rows),
                 runs={name:i for i,name in enumerate(event.ci.ROLE_RUNS,1)})
    plan=tmp_path/'plan'
    plan.write_text(json.dumps(profile))
    args=SimpleNamespace(plan=plan,pin='bad' if fault=='pin' else digest(profile),capture_dir=incoming,lock=lock)
    args.prepare_next=fault in ('next','wrong_base','produce_next')
    parent=base
    if fault in ('next','produce_next'):
        base=revision
    if fault in ('produce','mismatch','existing','produce_next'):
        from ozagia.integrations.ozma import sdk_premerge
        prior=tmp_path/'before.json'
        prior.write_text('[]')
        args.capture_merged=(root,'66','head','tree',prior,'branch_pin')
        def retain(dest,capacity,**options):
            assert fault!='existing'
            options['guard']()
            assert options['base']==parent and options['merged']==revision and options['number']==66
            assert options['before']==([], 'branch_pin') and capacity==lock and dest==incoming
            name=digest(rows)+'-runs.json'
            (dest/'pending').write_text(json.dumps(rows))
            (dest/'pending').rename(dest/name)
            return dict(plan=profile,proposed_pin='wrong' if fault=='mismatch' else args.pin,run_file=name)
        monkeypatch.setattr(sdk_premerge,'retain',retain)
    if fault not in ('missing','produce','mismatch','produce_next'):
        (incoming/(digest(rows)+'-runs.json')).write_text(json.dumps([] if fault=='wrong' else rows))
    if fault=='pause':
        (incoming/'PAUSE').touch()
    if fault=='public':
        incoming.chmod(0o755)
    monkeypatch.setattr(event,'git',lambda *a:(revision+' '+parent if a[1]=='rev-list' else base).encode())
    monkeypatch.setattr(event.sdk_events,'_portfolio_tip',lambda h:base if fault=='tip' else revision)
    monkeypatch.setattr(event.sdk_portfolio_readers,'select',lambda *a:dict(snapshot='current',ranked=['task']))
    def inspect(items,**kwargs):
        return dict(verified=items==rows,capture=digest(items))
    monkeypatch.setattr(event.ci,'inspect',inspect)
    def run():
        return event.wait(args,root,controls,folder,lambda:None,timeout=.25 if fault=='missing' else 10)
    if fault in ('none','produce','existing','next','produce_next'):
        result=run()
        assert result['base']==base and result['revision']==revision and result['capture']==digest(rows)
    else:
        with pytest.raises((PermissionError,ValueError)):
            run()


@pytest.mark.parametrize('fault',['none','snapshot','ranked','revision','capture','review_digest'])
def test_returned_evidence_must_match_event(fault):
    wake=dict(snapshot='current',ranked=['one'],base='base',revision='merged',capture='runs',plan='pin')
    report=dict(revision='base',portfolio_readers=dict(snapshot='current',ranked=['one']),
                tracking_comparison=dict(hosted=dict(verified=True,revision='merged',capture='runs',review_digest='pin')))
    if fault=='none':
        assert json.loads(event.match(wake,report))==wake
        return
    if fault in ('snapshot','ranked'):
        report['portfolio_readers'][fault]='changed'
    else:
        report['tracking_comparison']['hosted'][fault]='changed'
    with pytest.raises(PermissionError):
        event.match(wake,report)


def test_next_candidate_cannot_claim_hosted_evidence():
    wake=dict(base='tip',revision='tip',snapshot='s',ranked=['one'])
    report=dict(revision='tip',portfolio_readers=dict(snapshot='s',ranked=['one']),
                prepared=dict(base='tip',coordinator=dict(published=False)))
    assert json.loads(event.match(wake,report))==wake
    for key in ('tracking_comparison','hosted_ci'):
        with pytest.raises(PermissionError):
            event.match(wake,dict(report,**{key:dict(verified=True)}))


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
@pytest.mark.parametrize('mode',['prior','arrive','other','command','drift','stop','timeout'])
def test_review_inbox(tmp_path,mode):
    from ozagia.integrations.ozma.portfolio_handoff import wait_review
    candidate='a'*40
    directory=tmp_path/'private'
    directory.mkdir(mode=0o700)
    plan=directory/(candidate+'.plan.json')
    plan.write_text('{}')
    receipt=dict(pin=digest({}),candidate=candidate)
    if mode=='other':
        receipt['candidate']='b'*40
    if mode=='command':
        receipt['command']='unused'
    if mode=='drift':
        plan.write_text('[]')
    target=directory/(candidate+'.review.json')
    pending=directory/'pending'
    pending.write_text(json.dumps(receipt))
    if mode not in ('arrive','timeout','stop'):
        pending.rename(target)
    calls=[]
    def guard():
        calls.append(1)
        if len(calls)==2:
            if mode=='arrive':
                pending.rename(target)
            if mode=='stop':
                (directory/'STOP').touch()
    def run():
        return wait_review(directory,candidate,guard,timeout=.2 if mode=='timeout' else 5)
    if mode in ('prior','arrive'):
        assert run()==(plan,receipt['pin'])
    else:
        with pytest.raises(PermissionError):
            run()


@pytest.mark.skipif(not shutil.which('flock'),reason='Linux checkout ownership')
def test_completed_review_retains_one_claim_while_capacity_is_free(tmp_path,monkeypatch):
    import subprocess
    from contextlib import contextmanager
    from ozagia.integrations.ozma import portfolio_handoff as handoff
    from ozagia.integrations.ozma.sdk_events import owner

    args=SimpleNamespace(prepare_next=True,completed_pin='a'*64,reconcile_sdk=None,
                         os_ci=['branch','push','1','1'],route=None,revision='rev',base='base')
    for key in ('sdk','state','output','review','coordinator','controller','os','packages',
                'source','bundle','capture_dir','follow_review'):
        path=tmp_path/key
        path.mkdir(mode=0o700)
        setattr(args,key,path)
    args.lock=tmp_path/'heavy.lock'
    args.lock.touch()
    claims=[]
    @contextmanager
    def tracked(path):
        with owner(path):
            if path==args.sdk:
                claims.append('claimed')
            try:
                yield path
            finally:
                if path==args.sdk:
                    claims.append('released')
    def probe(path):
        return subprocess.run(['flock','-n','-E','75',path,'true'],timeout=5).returncode
    def completed(*args_):
        assert probe(args.sdk)==probe(args.lock)==75
        return dict(candidate='b'*40,reused=True)
    def wait(directory,candidate,guard,**kwargs):
        guard()
        assert claims==['claimed'] and probe(args.sdk)==75 and probe(args.lock)==0
        (directory/'PAUSE').touch()
        guard()
        pytest.fail('ignored PAUSE')
    monkeypatch.setattr(handoff,'owner',tracked)
    monkeypatch.setattr(handoff,'completed',completed)
    monkeypatch.setattr(handoff,'wait_review',wait)
    monkeypatch.setattr(handoff,'sys',SimpleNamespace(executable=handoff.sys.executable,
                        flags=SimpleNamespace(isolated=True,dont_write_bytecode=True)))
    with pytest.raises(PermissionError):
        handoff.run(args)
    assert claims==['claimed','released'] and probe(args.sdk)==probe(args.lock)==0


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
@pytest.mark.parametrize('mode',['compare','next','occupied','pause','wrong_tip','wrong_remote','outside','busy'])
def test_create_private_checkouts(tmp_path,mode):
    import subprocess
    from ozagia.integrations.ozma import sdk_events
    source=tmp_path/'ozma-sdk'
    controls=tmp_path/'projects'/'worker'/'coord'/'controls'
    controls.mkdir(parents=True)
    source.mkdir()
    def git(repo,*args):
        return subprocess.check_output(['git','-C',repo,'-c','user.name=Test','-c','user.email=test@localhost',
                                        '-c','core.hooksPath=/dev/null',*args]).decode().strip()
    git(source,'init','--template=','-b','main')
    git(source,'commit','--allow-empty','-m','base')
    base=git(source,'rev-parse','HEAD')
    git(source,'commit','--allow-empty','-m','next')
    rev=git(source,'rev-parse','HEAD')
    url='https://github.com/ozmalabs/ozma-sdk.git'
    git(source,'remote','add','origin','invalid' if mode=='wrong_remote' else url)
    git(source,'update-ref','refs/remotes/origin/main',base if mode=='wrong_tip' else rev)
    profile=dict(schema='org.ozagia.sdk-ci-review/1',revision=rev,capture='c'*64,
                 runs={name:i for i,name in enumerate(event.ci.ROLE_RUNS,1)})
    parent=tmp_path/'private'
    parent.mkdir(mode=0o700)
    args=SimpleNamespace(plan=tmp_path/'plan',lock=tmp_path/'lock',pin=digest(profile),review=parent,
                         sdk=parent/'sdk',coordinator=parent/'coordinator',output=parent/'results',
                         capture_dir=parent/'incoming',bundle=parent/'bundle',prepare_next=mode=='next')
    args.plan.write_text(json.dumps(profile))
    args.lock.touch()
    if mode=='occupied':
        (parent/'prior').touch()
    if mode=='pause':
        (controls/'PAUSE').touch()
    if mode=='outside':
        args.output=tmp_path/'outside'
    if mode=='busy':
        with sdk_events.owner(parent),pytest.raises(ValueError):
            event.initialize(args,controls)
    elif mode in ('compare','next'):
        event.initialize(args,controls)
        with pytest.raises(PermissionError):
            event.initialize(args,controls)
        for repo in (args.sdk,args.coordinator):
            assert git(repo,'rev-parse','HEAD')==(rev if mode=='next' else base)
            assert git(repo,'rev-parse','refs/remotes/portfolio/main')==rev
            assert git(repo,'remote')==('origin' if repo==args.sdk else '')
            assert not (repo/'.git/objects/info/alternates').exists()
        assert git(source,'rev-parse','HEAD')==rev
        return
    else:
        with pytest.raises(PermissionError):
            event.initialize(args,controls)
    assert not args.sdk.exists() and not args.output.exists()


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
@pytest.mark.parametrize('mode',['ok','stale','unpaired','drift','branch','paused','moved','wrong_head','tree','late','arrive','wrong_pin','stop_wait'])
def test_reviewed_delivery(tmp_path,monkeypatch,mode):
    from ozagia.core import sdk_tip
    from ozagia.integrations.ozma import sdk_history_check
    tip=tmp_path/'tip'
    rev='b'*40
    head='a'*40
    tip.write_text(rev+'\n')
    monkeypatch.setattr(sdk_tip,'tracking',lambda _:tip)
    plan=dict(schema='org.ozagia.sdk-ci-review/1',revision=rev,capture='c'*64,
              runs={name:i for i,name in enumerate(event.ci.ROLE_RUNS,1)})
    row=dict(number=10,headTree='d'*40,baseRefOid='e'*40,mergeCommit=dict(oid=rev),headRefOid=head,review_pin=digest(plan),branch_pin=digest([]))
    manifest=tmp_path/'history.json'
    data=dict(schema='org.ozagia.sdk-storage-history/'+('1' if mode=='unpaired' else '2'),rows=[row])
    manifest.write_text(json.dumps(data))
    branch=tmp_path/'sdk10-premerge.json'
    branch.write_text('[1]' if mode=='branch' else '[]')
    (tmp_path/'sdk-bbbbbbbb-review.json').write_text(json.dumps(plan))
    args=SimpleNamespace(reviewed_history=(tmp_path,manifest,digest(data)),review=tmp_path,lock=tmp_path/'lock')
    args.lock.touch()
    def compare(*args):
        if mode=='drift':
            manifest.write_text('{}')
        if mode=='paused':
            (tmp_path/'STOP').touch()
        if mode=='moved':
            tip.write_text('d'*40+'\n')
        delivery=dict(ci=dict(revision='c'*40 if mode=='stale' else rev,verified=True),number=10,
                      base='e'*40,tree='a'*40 if mode=='tree' else 'd'*40,head=head,branch_checks=dict(revision=rev if mode=='wrong_head' else head))
        return dict(deliveries=[delivery])
    if mode=='late':
        original=event.ci.reviewed_input
        def change(*args):
            value=original(*args)
            (tmp_path/'sdk-bbbbbbbb-review.json').write_text('{}')
            return value
        monkeypatch.setattr(event.ci,'reviewed_input',change)
    monkeypatch.setattr(sdk_history_check,'compare',compare)
    if mode in ('arrive','wrong_pin','stop_wait'):
        import subprocess
        import fcntl
        tmp_path.chmod(0o700)
        pending=tmp_path/'pending'
        pending.mkdir()
        for path in (manifest,branch,tmp_path/'sdk-bbbbbbbb-review.json'):
            path.rename(pending/path.name)
        folder=tmp_path/'paired'
        manifest=folder/manifest.name
        branch=folder/branch.name
        args.await_inventory=True
        args.operation_dir=tmp_path/'operations'
        args.operation_dir.mkdir()
        args.on_publication='f'*40
        args.reviewed_history=(tmp_path,manifest,'f'*64 if mode=='wrong_pin' else digest(data))
        native=subprocess.Popen
        def launch(cmd,**kw):
            proc=native(cmd,**kw)
            if 'inotifywait' in cmd and args.operation_dir in cmd:
                with args.lock.open('rb') as stream:
                    fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if mode=='stop_wait':
                    (args.operation_dir/'STOP').touch()
                pending.rename(folder)
            return proc
        monkeypatch.setattr(subprocess,'Popen',launch)
    if mode in ('ok','arrive'):
        event.reviewed_delivery(args,tmp_path)
        assert args.pin==row['review_pin'] and args.capture_merged==(
            str(tmp_path),'10',head,'d'*40,str(branch),digest([]))
    else:
        with pytest.raises(PermissionError):
            event.reviewed_delivery(args,tmp_path)
        assert not hasattr(args,'pin')


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
@pytest.mark.parametrize('mode',['idle','transition','paused','expired','unlocked','wrong_tip','changed','busy','timeout','next',
                                 'discard', 'double', 'unsafe', 'same'])
def test_await_watcher_publication(tmp_path,monkeypatch,mode):
    import fcntl
    import os
    import time
    from ozagia.core import bootstrap_review, sdk_tip
    from ozagia.integrations.ozma import sdk_events
    controls=tmp_path/'controls'
    reserve=tmp_path/'reservation'
    for d in (controls,reserve):
        d.mkdir(mode=0o700)
    runtime='a'*40
    tip=tmp_path/'tip'
    tip.write_text('b'*40+'\n')
    monkeypatch.setattr(sdk_tip,'tracking',lambda _:tip)
    status=controls/'event-status.json'
    def pair(path):
        if mode=='next' and not (controls/'published').exists():
            (controls/'published').touch()
            return dict(sdk_tip=dict(tracking='c'*40)),{}
        if mode=='changed':
            status.write_text('{}')
        return dict(pins=dict(runtime=runtime),snapshot='s',sdk_tip=dict(tracking=('c' if mode=='wrong_tip' else 'b')*40)),{}
    from ozagia.core.round_owner import check_lock
    monkeypatch.setattr(event,'confirm_watcher',lambda path,row:check_lock(
        path/'event.lock',row['owner_fd'],pid=row['pid']))
    monkeypatch.setattr(bootstrap_review,'read_pair',pair)
    with (controls/'event.lock').open('w') as lock:
        if mode!='unlocked':
            fcntl.flock(lock,fcntl.LOCK_EX)
        row=dict(pid=os.getpid(),owner_fd=lock.fileno(),phase='idle',updated_at=time.time(),
                 next_wake_us=0 if mode=='expired' else time.time_ns()//1000+10000000,
                 evidence=dict(snapshot='s',runtime=runtime,dispatch_authorized=False,approval=None))
        status.write_text(json.dumps(row))
        if mode=='paused':
            (controls/'PAUSE').touch()
        if mode in ('transition','timeout'):
            status.write_text(json.dumps(dict(phase='running')))
            old=event.load
            def load(path):
                raw=old(path)
                if mode=='transition' and b'running' in raw:
                    status.write_text(json.dumps(row))
                    (controls/'wakeup').touch()
                return raw
            monkeypatch.setattr(event,'load',load)
        if mode in ('discard', 'double', 'unsafe', 'same'):
            original=event.status_snapshot
            calls=[]
            def interrupted(path, guard):
                calls.append(1)
                if len(calls)==1 or mode=='double':
                    other=controls/'new'
                    if mode=='unsafe':
                        other.symlink_to(tip)
                    else:
                        other.write_text(json.dumps(row))
                    if mode!='same':
                        other.replace(path)
                    raise ValueError('invalid input file')
                return original(path,guard)
            monkeypatch.setattr(event,'status_snapshot',interrupted)
        def run():
            return event.await_publication(controls,reserve,runtime,timeout=.3 if mode in ('timeout','same') else 5,
                                           expected_revision='b'*40 if mode=='next' else None)
        if mode in ('double', 'unsafe', 'same'):
            with pytest.raises({'double':ValueError,'unsafe':PermissionError,'same':TimeoutError}[mode]):
                run()
            assert len(calls)==(2 if mode=='double' else 1)
        elif mode in ('idle','transition','next','discard'):
            result=run()
            assert result['watcher']==os.getpid() and result['revision']=='b'*40
            assert not result['dispatch_authorized'] and not list(reserve.iterdir())
        elif mode=='busy':
            with sdk_events.owner(reserve),pytest.raises(ValueError):
                run()
        else:
            with pytest.raises({'unlocked':RuntimeError,'timeout':TimeoutError}.get(mode,PermissionError)):
                run()


@pytest.mark.skipif(not __import__('sys').platform.startswith('linux'),reason='Linux procfs')
@pytest.mark.parametrize('fault',['valid','command','deadline','renewal','lock','snapshot'])
def test_real_watcher_process_binding(tmp_path,fault):
    from hashlib import sha256
    import subprocess
    import sys
    import select
    from datetime import datetime,timezone
    controls=tmp_path/'worker/coord/state'
    controls.mkdir(parents=True)
    python=controls.parent/'ozagia-round-runtime/.venv/bin/python'
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    script=tmp_path/'docs/status/ozagia-events.py'
    script.parent.mkdir(parents=True)
    script.write_text('import sys,fcntl\nf=open("event.lock","a")\n'
                      'fcntl.flock(f,fcntl.LOCK_EX)\nprint(f.fileno(),flush=True)\nsys.stdin.read()\n')
    renewal=dict(snapshot='snap',dispatch_authorized=False,approval=None,next_event=None,
                 batches=[dict(expires_at=datetime.fromtimestamp(2000000000,timezone.utc).isoformat())])
    pin=sha256(json.dumps(renewal,sort_keys=True).encode()).hexdigest()
    (controls/'renewal.json').write_text(json.dumps(dict(renewal,evaluated_at=0)))
    with subprocess.Popen([python,'-IB',script,'--other' if fault=='command' else '--watch','3'],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,cwd=controls) as proc:
        try:
            assert select.select([proc.stdout],[],[],10)[0]
            fd=int(proc.stdout.readline())
            assert fd==3
            row=dict(pid=proc.pid,owner_fd=fd,next_wake_us=2000000000000000+int(fault=='deadline'),
                     evidence=dict(renewal='changed' if fault=='renewal' else pin,
                                   snapshot='other' if fault=='snapshot' else 'snap'))
            if fault=='lock':
                (controls/'event.lock').rename(controls/'old')
                (controls/'event.lock').touch()
            if fault=='valid':
                event.confirm_watcher(controls,row)
            else:
                with pytest.raises(RuntimeError if fault=='lock' else PermissionError):
                    event.confirm_watcher(controls,row)
        finally:
            proc.terminate()


@pytest.mark.parametrize('mode',['replace','rewrite','twice','stop','invalid','link'])
def test_status_snapshot_only_retries_one_atomic_replacement(tmp_path,monkeypatch,mode):
    path=tmp_path/'event-status.json'
    path.write_text('old')
    calls=[]
    original=event.load
    def read(target):
        calls.append(1)
        if len(calls)==1:
            other=tmp_path/'next'
            if mode=='rewrite':
                path.write_text('new')
            else:
                if mode=='link':
                    other.symlink_to(tmp_path/'missing')
                else:
                    other.write_text('new')
                other.replace(path)
            raise ValueError('invalid input file' if mode=='invalid' else 'changed input')
        if mode=='twice':
            raise ValueError('changed input')
        return original(target)
    def guard():
        if mode=='stop':
            raise PermissionError()
    monkeypatch.setattr(event,'load',read)
    if mode=='replace':
        assert event.status_snapshot(path,guard)==b'new'
    else:
        with pytest.raises(PermissionError if mode=='stop' else ValueError):
            event.status_snapshot(path,guard)
    assert len(calls)==(2 if mode in ('replace','twice') else 1)
