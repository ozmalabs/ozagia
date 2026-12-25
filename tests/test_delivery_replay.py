import pytest
from ozagia.integrations.ozma import delivery_replay as replay


@pytest.mark.parametrize('fault',['none','number','run','merge','capture','review','readback','attempt','authority','branch'])
def test_retained_ci_and_response_must_match(monkeypatch,fault):
    limits = dict(approval=None,acceptance=None,dispatch_authorized=False,publication_authorized=False)
    proposal = dict(repository='ozmalabs/ozagia',base_branch='dev/supervised-execution',branch='dev/check',base='a'*40,
                    head='b'*40,tree='c'*40,review='d'*64)
    template = dict(repository=proposal['repository'],base_branch=proposal['base_branch'],jobs=['test'])
    monkeypatch.setattr(replay.supervised_ci,'JOBS',replay.digest(template['jobs']))
    plan = dict(template,revision=proposal['head'],branch=proposal['branch'],base_revision=proposal['base'],
                pull_request=1,run_id=2,attempt=1)
    discovery = dict(limits,status='review_required',plan=replay.digest(plan),submission=replay.digest(proposal),
                     template=replay.digest(template),review=proposal['review'],revision=proposal['head'],pull_request=1,run=2)
    checksum = 'e'*64
    proof = dict(plan_digest=replay.digest(plan),revision=proposal['head'],run_id=2,attempt=1,capture_digest=checksum)
    capture = dict(proof,run_file=checksum+'-run.json',jobs_file=checksum+'-jobs.json')
    review = dict(limits,comparison=proof,review=proposal['review'],tree=proposal['tree'])
    response = dict(merged=True,sha='f'*40)
    readback = dict(review,integration=dict(merge=response['sha']))
    result = dict(readback=replay.digest(readback),merge=response['sha'])
    broken = {'run':(discovery,'run',3),'merge':(response,'sha','0'*40),'capture':(capture,'jobs_file','other'),
              'review':(review,'tree','bad'),'readback':(result,'readback','bad'),'attempt':(plan,'attempt',True),
              'authority':(discovery,'approval',True),'branch':(proposal,'branch','dev/other')}
    if fault in broken:
        obj,key,value = broken[fault]
        obj[key] = value
    args = plan,template,discovery,proposal,2 if fault=='number' else 1,proof,review,response,readback,capture,result
    if fault == 'none':
        replay.verify(*args)
    else:
        with pytest.raises(PermissionError):
            replay.verify(*args)
