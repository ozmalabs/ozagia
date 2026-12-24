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
