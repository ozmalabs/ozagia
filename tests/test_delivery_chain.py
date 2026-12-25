import json
from contextlib import nullcontext
import pytest
from ozagia.integrations.ozma import delivery_chain as relay


@pytest.mark.parametrize('fault',['none','url','foreign','head','approval','acceptance','branch','extra','pause','replaced','hold','pin'])
def test_chain_uses_only_local_notice_as_hint(tmp_path,monkeypatch,fault):
    folder, private, output, controls, previous = [tmp_path/k for k in ('work','private','output','controls','previous')]
    for d in (folder,private,output,controls,previous):
        d.mkdir(mode=0o700)
    lock = tmp_path/'lock'
    lock.touch()
    notice = tmp_path/'notice.json'
    template = previous/'plan.json'
    template.write_text('{}')
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False, publication_authorized=False)
    proposal = dict(limits, repository='ozmalabs/ozagia',base_branch=relay.BRANCH,base='b'*40,head='a'*40,tree='c'*40,review='review')
    if fault=='branch':
        proposal['base_branch']='main'
    pin = relay.digest(proposal)
    proof = dict(limits,submission=pin,head='a'*40,tree='c'*40,review='review')
    if fault in ('approval','acceptance'):
        proof[fault]=True
    (folder/'submission.json').write_text(json.dumps(proposal))
    (private/'comparison.json').write_text(json.dumps(proof))
    hint = dict(url='https://github.com/ozmalabs/ozagia/pull/210',head='a'*40)
    if fault=='foreign':
        hint['url']=hint['url'].replace('ozagia','ozma-sdk')
    if fault=='url':
        hint['url']+='?query'
    if fault=='head':
        hint['head']='d'*40
    if fault=='extra':
        hint['push']=True
    calls=[]

    def wait(path,dirs,guard,timeout):
        guard()
        assert path==notice and path.parent in dirs and timeout==3600
        notice.write_text(json.dumps(hint))
        if fault=='pause':
            (controls/'PAUSE').touch()
        if fault=='hold':
            (folder/'work/delivery').mkdir(parents=True)
            (folder/'work/delivery/held.json').touch()

    def discover(*args):
        calls.append('discover')
        assert args[-2:]==(210,output)
        if fault=='replaced':
            notice.rename(tmp_path/'old')
            notice.write_text(json.dumps(hint))
        return dict(plan='plan')

    def initialize(observer,base,guard):
        guard()
        calls.append('initialize')
        assert observer==output/'observer-run' and base==proposal['base']

    def watch(*args,watch_run):
        calls.append('watch')
        assert watch_run and args==(folder,private,output/'observer-run',controls,lock,pin,'plan')
        return 'finished'

    monkeypatch.setattr(relay,'wait_capture',wait)
    monkeypatch.setattr(relay,'capacity_slot',lambda *args:nullcontext())
    monkeypatch.setattr(relay,'initialize',initialize)
    monkeypatch.setattr(relay.delivery_plan,'discover',discover)
    monkeypatch.setattr(relay.delivery_watch,'watch',watch)
    args=folder,private,notice,template,output,controls,lock,pin,'wrong' if fault=='pin' else relay.digest({})
    if fault=='none':
        assert relay.chain(*args)=='finished' and calls==['discover','initialize','watch']
    else:
        with pytest.raises(PermissionError):
            relay.chain(*args)
        assert 'watch' not in calls
