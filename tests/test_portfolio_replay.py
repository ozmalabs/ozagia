from hashlib import sha256
import json

import pytest

from ozagia.integrations.ozma.portfolio_replay import normalized, publication


@pytest.mark.parametrize('fault',['none','changed','held','report','missing','pause'])
def test_completed_handoff_never_launches_workers(tmp_path,monkeypatch,fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import portfolio_handoff as h
    from ozagia.core.work_generation import digest
    root=tmp_path/'sdk'
    output=tmp_path/'output'
    for folder in (root,output):
        folder.mkdir(mode=0o700)
    plan=tmp_path/'plan'
    plan.write_bytes(b'{}')
    args=SimpleNamespace(base='base',revision='revision',plan=plan,pin=digest({}),capture_dir=None,
                         review=tmp_path,bundle=tmp_path,coordinator=tmp_path,os_ci=['x','push','1','1'])
    suite=sha256(b'{}').hexdigest()
    (tmp_path/(suite+'-tests.json')).write_bytes(b'{}')
    first=dict(ozagia=dict(base='base',revision='revision'),tracking_comparison=dict(hosted=dict(review_digest=args.pin)),
               prepared=dict(review_checkout=dict(path=str(tmp_path/'candidate'))),revision='parent',os_ci=dict(run=1,attempt=1),
               overview_integration=dict(report_file=suite+'-tests.json',report_sha256=suite))
    def save(name,row):
        raw=json.dumps(row).encode()
        (output/name).write_bytes(raw)
        return sha256(raw).hexdigest()
    files={str(i):str(i) for i in range(7)}
    summary=dict(first_pin=save('first.json',first),replay_pin=save('replay.json',{}),first_pid=1,standby_pid=2,
                 unchanged_files=7,evidence_digest=digest(files),status='matched')
    pin=save('comparison.json',summary)
    monkeypatch.setattr(h,'git',lambda *a:b'parent')
    monkeypatch.setattr(h,'compare',lambda *a:dict(status='held' if fault=='held' else 'matched'))
    monkeypatch.setattr(h,'evidence',lambda *a:files)
    monkeypatch.setattr(h.subprocess,'Popen',lambda *a,**kw:pytest.fail('unexpected launch'))
    if fault=='changed':
        files['0']='changed'
    if fault=='report':
        (output/'first.json').write_bytes(b'{}')
    if fault=='missing':
        (output/'comparison.json').unlink()
    if fault=='pause':
        (tmp_path/'PAUSE').touch()
    if fault=='none':
        assert h.completed(args,root,tmp_path,output,pin)==dict(summary,reused=True)
    else:
        with pytest.raises((PermissionError,FileNotFoundError)):
            h.completed(args,root,tmp_path,output,pin)


@pytest.mark.parametrize('fault',['none','pause','replace','public','reuse'])
def test_handoff_reservation(tmp_path,fault):
    from ozagia.integrations.ozma.portfolio_handoff import reserve,retain
    folder,controls,root=[tmp_path/n for n in ('results','controls','sdk')]
    for d in (folder,controls,root):
        d.mkdir(mode=0o700)
    guard=reserve(folder,controls,root)
    if fault=='pause':
        (controls/'PAUSE').touch()
    elif fault=='public':
        folder.chmod(0o755)
    elif fault=='replace':
        controls.rename(tmp_path/'previous')
        controls.mkdir()
    elif fault=='reuse':
        with pytest.raises(PermissionError):
            reserve(folder,controls,root)
        return
    if fault=='none':
        assert retain(folder,'first.json',b'{}',guard)==sha256(b'{}').hexdigest()
        assert not (folder/'first.json').stat().st_mode & 0o077
    else:
        with pytest.raises(PermissionError):
            retain(folder,'first.json',b'{}',guard)
        assert not (folder/'first.json').exists()


@pytest.mark.parametrize('signal',[b'continue\n',b'other\n',b''])
def test_claim_barrier_holds_owner_until_signal(tmp_path,signal):
    import subprocess
    import sys
    import select
    from pathlib import Path
    from ozagia.integrations.ozma import sdk_events
    script='''
import sys
sys.path.insert(0,sys.argv[1])
from ozagia.integrations.ozma import sdk_events
sdk_events._watch=lambda *a,**kw:print('ran')
sdk_events.watch('.',handoff_barrier=True,once=True,heavy_lock='lock')
'''
    src=Path(sdk_events.__file__).resolve().parents[3]
    with subprocess.Popen([sys.executable,'-IB','-c',script,str(src)],cwd=tmp_path,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            assert select.select([proc.stderr],[],[],20)[0]
            assert proc.stderr.readline().strip()==b'SDK checkout claimed'
            with pytest.raises(ValueError),sdk_events.owner(tmp_path):
                pytest.fail('overlapping owner')
            output,_=proc.communicate(signal,timeout=15)
            assert (proc.returncode==0)==(signal==b'continue\n')
            assert output==(b'ran\n' if signal==b'continue\n' else b'')
        finally:
            if proc.poll() is None:
                proc.terminate()
    with sdk_events.owner(tmp_path):
        pass


@pytest.mark.parametrize('fault',['none','different_tree','missing','unexpected','changed','retry','unverified'])
def test_only_publication_may_return(fault):
    held=dict(source='portfolio origin/main',status='held',verified=False,reason='PublicationUnavailable',
              integration=dict(status='matched',tree='tree'))
    prior=dict(tracking_comparison=held,consumer='unchanged')
    tracked=dict(held,status='matched',verified=True,hosted=dict(verified=True))
    del tracked['reason']
    later=dict(prior,tracking_comparison=tracked,coordinator_readback=dict(status='matched'),publication_retry=True)
    if fault=='none':
        publication(prior,later)
        return
    if fault=='different_tree':
        tracked['integration']=dict(status='matched',tree='other')
    elif fault=='missing':
        later['coordinator_readback']['status']='held'
    elif fault=='unexpected':
        held['reason']='PermissionError'
    elif fault=='changed':
        later['consumer']='changed'
    elif fault=='retry':
        later['publication_retry']=1
    else:
        tracked['hosted']['verified']=False
    with pytest.raises(PermissionError):
        publication(prior,later)


@pytest.mark.parametrize('fault',['none','source','input','reuse','false_replay'])
def test_replay_metadata_is_checked_before_comparison(fault):
    def part(**kwargs):
        return dict(reused=True,**kwargs)
    def pin(row):
        return sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    own=part(overview_bundle=part())
    proof=part(source_report=pin(dict(ozagia=own))+'-tests.json')
    checksum=pin(dict(ozagia=own,overview_integration=proof))
    transfer=part(input_report=checksum+'-tests.json',input_sha256=checksum)
    event=part(ozagia=own,overview_integration=proof,overview_transfer=transfer,
               prepared=part(local=part(),coordinator=part(),advisory=part(),review_checkout=part()),
               media=part(delivery=part(),edition=part()),ozmaos=part(),portfolio_readers=dict(checks={'Q1':part()}))
    if fault=='none':
        assert normalized(event,True)['overview_transfer']=={} and transfer['reused']
        return
    if fault=='source':
        proof['source_report']='changed'
    elif fault=='input':
        transfer['input_sha256']='other'
    elif fault=='reuse':
        event['prepared']['local']['reused']=1
    with pytest.raises(PermissionError):
        normalized(event,fault!='false_replay')


@pytest.mark.parametrize('fault',['none','base','record','lease','controller','os','held','same'])
def test_candidate_checks_are_distinct_and_match(fault):
    import copy
    from ozagia.integrations.ozma.portfolio_replay import check_dependents
    def passed(record):
        return dict(status='passed',record=record)
    consumer=dict(revision='candidate',audit=dict(vacant=True),phases={'finish':'release'})
    row=dict(revision='base',media=dict(passed('m'),revision='base',controller='one',
             delivery=passed('d'),edition=passed('e')),ozmaos=dict(passed('os'),sdk_revision='base',tests=['case']),
             consumer=consumer,prepared=dict(candidate='candidate',local=dict(record='parent',consumer=consumer)))
    downstream=row['candidate_checks']=dict(revision='candidate',record='parent',acceptance=None,
        dispatch_authorized=False,media=copy.deepcopy(row['media']),ozmaos=copy.deepcopy(row['ozmaos']))
    media,system=downstream['media'],downstream['ozmaos']
    media['revision']=system['sdk_revision']='candidate'
    for part in (media,media['delivery'],media['edition'],system):
        part['record']+='2'
    if fault=='none':
        check_dependents(row)
        assert media['record']=='m2'
        return
    if fault=='base':
        system['sdk_revision']='base'
    elif fault=='record':
        downstream['record']='other'
    elif fault=='lease':
        consumer['audit']['vacant']=False
    elif fault=='controller':
        media['controller']='other'
    elif fault=='os':
        system['tests']=[]
    elif fault=='held':
        media['delivery']['status']='held'
    else:
        media['edition']['record']='e'
    with pytest.raises(PermissionError):
        check_dependents(row)


@pytest.mark.parametrize('fault',['none','held','input_pin','already_integrated','candidate','coordinator','evidence','mutation'])
def test_private_successor_comparison(tmp_path,monkeypatch,fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import portfolio_handoff as h, sdk_events
    from ozagia.core.work_generation import digest
    assessment=dict(tests=['case'])
    prepared=dict(candidate='commit',tree='tree',assessment=assessment,local={},coordinator={})
    event=dict(revision='base',prepared=prepared,portfolio_readers=dict(snapshot='snapshot'))
    raw=json.dumps(event).encode()
    (tmp_path/'first.json').write_bytes(raw)
    args=SimpleNamespace(pin='prior',coordinator=tmp_path,bundle=tmp_path,completed_pin='summary',
                         reconcile_sdk=('plan','prior' if fault=='input_pin' else 'next'))
    summary=dict(first_pin=sha256(raw).hexdigest(),first_pid=1,status='review_required',sdk_capture=None,
                 sdk='merged' if fault=='already_integrated' else None,candidate='commit',evidence_digest=digest({}))
    def read(root,row,hosted,**kw):
        assert kw['portfolio'] and hosted[2]=='next'
        if fault=='held':
            return dict(row,tracking_comparison=dict(verified=False,reason='missing'))
        if fault=='mutation':
            row=dict(row,unexpected=True)
        candidate=dict(commit='other' if fault=='candidate' else 'commit',tests=1,assessment_digest=digest(assessment))
        actual=dict(revision='merged',tree='tree',status='matched')
        integrated=dict(actual,base='base',private_candidate=candidate)
        checked=dict(actual,verified=True,snapshot='snapshot',capture='capture',review_digest='next',
                     private_commit='commit',jobs=7,steps=69)
        returned=dict(actual,assessment_digest=digest(assessment),commit='commit',
                      hosted_capture='other' if fault=='coordinator' else 'capture')
        return dict(row,tracking_comparison=dict(verified=True,integration=integrated,hosted=checked),
                    coordinator_readback=returned)
    monkeypatch.setattr(sdk_events,'_compare_tracking',read)
    monkeypatch.setattr(h,'evidence',lambda *args:{'changed':1} if fault=='evidence' else {})
    def run():
        return h.reconcile(args,tmp_path,tmp_path,tmp_path,summary,lambda:None)
    if fault in ('none','held'):
        row=run()
        assert row['status']==('matched' if fault=='none' else 'held') and row['acceptance'] is None
        assert (tmp_path/'first.json').read_bytes()==raw
    else:
        with pytest.raises(PermissionError):
            run()


@pytest.mark.parametrize('mode',['restart','busy','interrupted','redirect','pause','manifest','plan','missing_pin'])
def test_durable_handoff(tmp_path,monkeypatch,mode):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import portfolio_handoff as h
    from ozagia.core.work_generation import digest
    from ozagia.integrations.ozma.sdk_events import owner
    ledger,work,state=[tmp_path/n for n in ('operations','work','controls')]
    for d in (ledger,work,state):
        d.mkdir(mode=0o700)
    manifest=tmp_path/'history.json'
    history=dict(rows=[dict(review_pin='f'*64,mergeCommit=dict(oid='a'*40))])
    manifest.write_text(json.dumps(history))
    settings=dict(on_publication='b'*40,initialize=True,reviewed_history=['repo',str(manifest),digest(history)],
                  completed_pin=None,prepare_next=False,reconcile_sdk=None,follow_review=None,plan=None,pin=None,
                  capture_merged=None,capture_dir=str(work/'incoming'),review=str(work),state=str(state),
                  operation_dir=str(ledger),revision='c'*40,base='d'*40,os_ci=['project','push','1','1'],
                  output=str(work/'results'),sdk=str(work/'sdk'))
    calls=[]
    def run(args):
        calls.append(args.completed_pin)
        with pytest.raises(ValueError),owner(ledger):
            pytest.fail('admitted concurrent operation')
        if args.completed_pin is not None:
            assert not args.initialize and args.on_publication is args.reviewed_history is None
            return dict(status='matched',reused=True)
        if mode=='interrupted':
            raise RuntimeError('interrupted')
        args.pin='f'*64
        args.plan=str(tmp_path/'sdk-aaaaaaaa-review.json')
        result=dict(status='matched')
        (work/'results').mkdir()
        (work/'results/comparison.json').write_text(json.dumps(result))
        return result
    monkeypatch.setattr(h,'run',run)
    def launch():
        return h.durable_run(SimpleNamespace(**settings))
    if mode=='busy':
        with owner(ledger),pytest.raises(ValueError):
            launch()
        assert not calls
        return
    if mode=='interrupted':
        with pytest.raises(RuntimeError):
            launch()
    else:
        first=launch()
    if mode=='restart':
        prior={x:x.stat().st_mtime_ns for x in ledger.iterdir()}
        assert launch()==dict(first,reused=True) and calls==[None,first['completed_pin']]
        assert prior=={x:x.stat().st_mtime_ns for x in ledger.iterdir()}
        return
    if mode=='redirect':
        other=tmp_path/'new'
        other.mkdir(mode=0o700)
        settings.update(review=str(other),sdk=str(other/'sdk'),output=str(other/'results'))
    if mode=='pause':
        (state/'PAUSE').touch()
    if mode=='manifest':
        manifest.write_text('{}')
    if mode in ('plan','missing_pin'):
        path=next(ledger.glob('*.completed.json'))
        row=json.loads(path.read_bytes())
        row.update({'plan':'other'} if mode=='plan' else {'completed':''})
        path.write_text(json.dumps(row))
    with pytest.raises(PermissionError):
        launch()
    assert calls==[None]


@pytest.mark.parametrize('mode',['lost','held','matched','early','false_ci','redirect'])
def test_private_completion_precedes_review_and_never_reenters_writer(tmp_path,monkeypatch,mode):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import portfolio_handoff as h
    from ozagia.core.work_generation import digest
    ledger,work,state,inbox=[tmp_path/n for n in ('operations','work','controls','inbox')]
    for d in (ledger,work,state,inbox):
        d.mkdir(mode=0o700)
    manifest=tmp_path/'history.json'
    history=dict(rows=[dict(review_pin='f'*64,mergeCommit=dict(oid='a'*40))])
    manifest.write_text(json.dumps(history))
    settings=dict(on_publication='b'*40,initialize=True,reviewed_history=['repo',str(manifest),digest(history)],
                  completed_pin=None,prepare_next=True,reconcile_sdk=None,follow_review=str(inbox),plan=None,pin=None,
                  capture_merged=None,capture_dir=str(work/'incoming'),review=str(work),state=str(state),
                  operation_dir=str(ledger),revision='c'*40,base='d'*40,os_ci=['project','push','1','1'],
                  output=str(work/'results'),sdk=str(work/'sdk'))
    starts=[]
    summary=dict(status='review_required',sdk='unpublished' if mode=='false_ci' else None,sdk_capture=None)
    raw=json.dumps(summary,sort_keys=True).encode()
    pin=sha256(raw).hexdigest()
    def run(args):
        if args.completed_pin is None:
            starts.append(1)
            args.pin='f'*64
            args.plan=str(tmp_path/'sdk-aaaaaaaa-review.json')
            (work/'results').mkdir()
            (work/'results/comparison.json').write_bytes(raw)
            if mode=='early':
                raise InterruptedError()
            args.completed_pin=pin
            args.record_private(summary,pin)
            if mode=='lost':
                raise InterruptedError()
        else:
            assert not args.initialize and args.completed_pin==pin and args.follow_review==str(inbox)
        return dict(status='held' if mode=='held' else 'matched')
    monkeypatch.setattr(h,'run',run)
    def launch():
        return h.durable_run(SimpleNamespace(**settings))
    if mode in ('lost','early','false_ci'):
        with pytest.raises(PermissionError if mode=='false_ci' else InterruptedError):
            launch()
    else:
        assert launch()['completed_pin']==pin
    if mode=='redirect':
        settings['follow_review']=str(state)
    if mode in ('early','false_ci','redirect'):
        with pytest.raises(PermissionError):
            launch()
    else:
        assert launch()['status']==('held' if mode=='held' else 'matched')
    assert starts==[1]


@pytest.mark.parametrize('fault',['ok','missing','replaced','pin','held','stop','base','sdk','plan'])
def test_predecessor_rechecked_without_launch(tmp_path,monkeypatch,fault):
    from types import SimpleNamespace
    import shutil
    from ozagia.integrations.ozma import portfolio_handoff as h
    from ozagia.core.work_generation import digest
    if not shutil.which('inotifywait') or not shutil.which('setpriv'):
        pytest.skip('Linux watcher tools')
    controls,ledger,work,out,next_work=[tmp_path/n for n in ('state','ledger','prior','next','work')]
    for d in (controls,ledger,work,out,next_work,work/'results',work/'sdk'):
        d.mkdir(mode=0o700)
    lock=tmp_path/'lock'
    lock.touch()
    revision='d'*40
    history=dict(schema='org.ozagia.sdk-storage-history/2',rows=[dict(mergeCommit=dict(oid=revision),review_pin='a'*64)])
    manifest=tmp_path/'history.json'
    manifest.write_text(json.dumps(history))
    source=['repo',str(manifest),digest(history)]
    prior=dict(state=str(controls),lock=str(lock),revision='r',base='b',os_ci=['push'],on_publication='runtime',
               reviewed_history=source,operation_dir=str(ledger),initialize=True,completed_pin=None,prepare_next=False,
               follow_review=None,review=str(work),output=str(work/'results'),sdk=str(work/'sdk'),
               bundle=str(work/'bundle'),coordinator=str(work/'coordinator'))
    key=digest(dict(runtime='runtime',history=digest(history),revision='r',base='b',state=str(controls),os_ci=['push']))
    raw=json.dumps(prior).encode()
    pin=sha256(raw).hexdigest()
    request=ledger/(key+'.request.json')
    request.write_bytes(raw)
    receipt=ledger/(key+'.completed.json')
    if fault!='missing':
        receipt.write_text(json.dumps(dict(operation=key,request=pin,review='a'*64,completed='c'*64,
                        plan='wrong' if fault=='plan' else str(tmp_path/'sdk-dddddddd-review.json'))))
    args=SimpleNamespace(source=str(tmp_path),after_operation=[str(ledger),key,'b'*64 if fault=='pin' else pin],state=str(controls),
                         lock=str(lock),reviewed_history=source,on_publication='runtime',base='x' if fault=='base' else 'r',
                         os_ci=['push'],operation_dir=str(out),review=str(next_work))
    def completed(*args):
        if fault=='replaced':
            request.write_bytes(raw+b' ')
        return dict(status='held' if fault=='held' else 'matched',reused=True,sdk='other' if fault=='sdk' else revision)
    monkeypatch.setattr(h,'completed',completed)
    if fault=='stop':
        (ledger/'STOP').touch()
    def run():return h.wait_predecessor(args,lambda:None,timeout=.25 if fault=='missing' else 5)
    if fault=='ok':
        assert run()==dict(operation=key,completed='c'*64,sdk=revision,review='a'*64)
    else:
        with pytest.raises(TimeoutError if fault=='missing' else PermissionError):
            run()


@pytest.mark.parametrize('fault',['ok','changed','absent','symlink','revision'])
def test_predecessor_verifier_read_only(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import portfolio_handoff as h
    from ozagia.core.work_generation import digest
    base='a'*40
    revision='b'*40
    folder=tmp_path/'.ozagia/sdk-candidates'/(base+'-'+digest(b'profile'.hex()))
    if fault=='symlink':
        folder.parent.mkdir(parents=True)
        folder.symlink_to(tmp_path)
    elif fault!='absent':
        folder.mkdir(parents=True)
    def git(source,op,*args):
        assert source==tmp_path and args[0].startswith(revision)
        if op=='ls-tree':
            return b'100644 blob data'
        assert op=='show'
        return b'changed' if fault=='changed' else b'profile'
    monkeypatch.setattr(h,'git',git)
    def run():return h.predecessor_folder(tmp_path,base,tmp_path,'bad' if fault=='revision' else revision)
    if fault=='ok':
        assert run()==folder
    else:
        with pytest.raises((PermissionError,FileNotFoundError)):
            run()


@pytest.mark.parametrize('fault',['ok','none','held','wrong','stopped'])
def test_native_after_completion(monkeypatch,fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import portfolio_handoff as h,sdk_media
    args=SimpleNamespace(native_follow=None if fault=='none' else ['packet','native','sdk'],
                         controller='controller',state='state',lock='lock',output='results',os='os')
    result=dict(status='matched',completed_pin='a'*64,sdk='b'*40)
    calls=[]
    def guard():
        if fault=='stopped' and calls:
            raise PermissionError
    def follow(*values,**kw):
        calls.append(values[-1])
        kw['checkpoint']()
        if fault=='held':
            raise FileNotFoundError
        return dict(status='passed',sdk='other' if fault=='wrong' else result['sdk'])
    monkeypatch.setattr(sdk_media,'gateway_follow',follow)
    if fault=='stopped':
        with pytest.raises(PermissionError):
            h.native_follow(args,result,guard)
        return
    row=h.native_follow(args,result,guard)
    if fault=='none':
        assert row==result and not calls
    else:
        assert row['status']=='matched' and calls==[result['completed_pin']]
        assert row['native']['status']==('passed' if fault=='ok' else 'held')


@pytest.mark.parametrize('fault',['known','missing','duplicate','foreign'])
def test_listener_failure_only_reports_allowlisted_phase(fault):
    from ozagia.integrations.ozma import portfolio_handoff as handoff,sdk_events
    from ozagia.integrations.ozma import sdk_integration
    from unittest.mock import patch
    with patch.object(sdk_integration,'storage_product',side_effect=ValueError('private text')):
        try:
            sdk_integration.storage_candidate(None,'base')
        except ValueError as exc:
            phase=sdk_events.failure_phase(exc)
    assert phase=='candidate-reconstruction'
    line=b'SDK handoff phase: '+phase.encode()+b'\n'
    err={'known':line,'missing':b'','duplicate':line*2,'foreign':b'SDK handoff phase: private text\n'}[fault]
    row=handoff.listener_failure(2,b'private text',err+b'private text')
    assert row['phase']==(phase if fault=='known' else 'unknown')
    assert 'private text' not in str(row) and row['approval'] is row['acceptance'] is None


@pytest.mark.parametrize('fault',['none','approval','candidate','contract','inventory','duplicate','other','lost'])
def test_detached_storage_readback(fault,monkeypatch):
    from ozagia.integrations.ozma.portfolio_handoff import detached_evidence
    from ozagia.core.work_generation import digest
    selected=['test_storage_supplement.StorageSupplement.test_cursor_is_local_to_collection']
    prepared=dict(candidate='head',base='base',tree='tree',review_packet=dict(contract='catalog'),
                  assessment=dict(tests=['test_receipt_recovery.example',*selected]))
    tests=['test_storage_reference.example'+str(i) for i in range(13)]+selected
    monkeypatch.setattr('ozagia.integrations.ozma.portfolio_handoff.STORAGE_BASELINE',digest(tests[:13]))
    if fault=='duplicate':
        tests[1]=tests[0]
    if fault=='other':
        tests[0]='other.test'
    if fault=='lost':
        tests.pop()
    row=dict(candidate='head',base='base',tree='tree',contract='catalog',approval=None,acceptance=None,
             dispatch_authorized=False,passed=len(tests),inventory=digest(tests),tests=tests)
    if fault in row:
        row[fault]='bad'
    if fault=='none':
        assert detached_evidence(prepared,row)==row
    else:
        with pytest.raises(PermissionError):
            detached_evidence(prepared,row)
