import json
from contextlib import nullcontext

import pytest
from ozagia.integrations.ozma import delivery_ready as reader


@pytest.mark.parametrize('fault',['none','paused','changed','head','review','job','grant','restart','hold'])
def test_observer_appears_after_the_notice(tmp_path,monkeypatch,fault):
    folder,private,hosted,controls = (tmp_path/n for n in ('admission','private','hosted','controls'))
    scope = folder/'work/delivery'
    for d in (private,hosted,controls,scope/'operation'):
        d.mkdir(parents=True,mode=0o700)
    lock=tmp_path/'capacity'
    lock.touch()
    notice=tmp_path/'pr.json'
    observer=hosted/'observer-run'
    base,source,head,tree = [c*40 for c in 'abcd']
    branch='dev/check'
    packet=dict(selections=15,source=source,sdk='sdk',repair=dict(rollback='restored'))
    limits=dict(approval=None,acceptance=None,dispatch_authorized=False,publication_authorized=False)
    common=dict(limits,review=reader.digest(packet),records='records',tests=1)
    proposal=dict(common,base=base,head=head,tree=tree,branch=branch,cycle='cycle',repository='ozmalabs/ozagia',
                  base_branch='dev/supervised-execution')
    pin=reader.digest(proposal)
    proof=dict(common,key=folder.name,submission=pin,head=head,tree=tree)
    launch=dict(common,key=folder.name,submission=pin,comparison=reader.digest(proof),sdk='sdk',base=base,source=source)
    plan=dict(pull_request=45,revision=head,base_revision=base,branch=branch)
    checked=dict(run_id=12,steps=106,passed=True,ready_for_review=True,capture_digest='ci')

    def save(path,value):
        path.write_text(json.dumps(value))

    save(private/'launch.json',launch)
    save(private/'comparison.json',proof)
    save(folder/'submission.json',proposal)
    save(scope/'first.json',dict(review_packet=packet))
    save(scope/'restart.json',dict(review_packet={} if fault=='restart' else packet))
    waits=[]

    def wait(path,dirs,guard,timeout):
        assert all(d.is_dir() for d in dirs) and timeout>0
        waits.append(path)
        if path==notice:
            save(path,dict(head=base if fault=='head' else head,url='https://github.com/ozmalabs/ozagia/pull/45'))
        elif path==observer:
            observer.mkdir()
            (observer/'comparison').mkdir()
            (observer/'output').mkdir()
            save(hosted/'plan.json',plan)
            save(hosted/'discovery.json',dict(plan=reader.digest(plan),pull_request=45,submission=pin,review=proof['review']))
        else:
            assert path==observer/'comparison/review.json'
            save(path,dict(limits,review='wrong' if fault=='review' else proof['review'],tree=tree,
                           comparison=checked,approval=True if fault=='grant' else None))
            if fault=='changed':
                save(private/'launch.json',launch)
            if fault=='paused':
                (controls/'PAUSE').touch()
            if fault=='hold':
                (observer/'ci-hold.json').touch()
        guard()

    monkeypatch.setattr(reader,'wait_capture',wait)
    monkeypatch.setattr(reader,'capacity_slot',lambda *a:nullcontext())
    monkeypatch.setattr(reader.supervised_ci,'hosted',lambda *a,**kw:dict(checked,passed=fault!='job'))
    monkeypatch.setattr(reader.delivery_submission,'prepare',lambda *a:proposal)
    args=folder,private,controls,lock,source,base,branch
    if fault=='none':
        result=reader.ready(*args,hosted=hosted,notice=notice)
        assert result['submission']==pin and result['pull_request']==45 and result['approval'] is None
        assert waits==[notice,observer,observer/'comparison/review.json']
        assert reader.ready(*args,hosted=hosted,notice=notice)==result and len(waits)==3
    else:
        with pytest.raises(PermissionError):
            reader.ready(*args,hosted=hosted,notice=notice)
