import json
import pytest
from ozagia.integrations.ozma import delivery_pipeline as flow


@pytest.mark.parametrize('fault',['none','other','multiple','not_diff','exit','no_scope','denied'])
def test_repair_stops_for_review_before_admission(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import delivery_eof
    base,rev='a'*40,'b'*40
    path='src/ozagia/integrations/ozma/new.py'
    output = None if fault=='no_scope' else tmp_path
    cmd=['git','diff','--check',base,rev]
    if fault=='not_diff':
        cmd[1]='show'
    raw=(path+':3: new blank line at EOF.\n').encode()
    if fault=='multiple':
        raw*=2
    if fault=='other':
        raw=raw.replace(b'blank',b'other')
    calls=[]

    def failed(*args):
        raise flow.subprocess.CalledProcessError(1 if fault=='exit' else 2,cmd,output=raw)

    def repair(root,*args):
        calls.append(args)
        return dict(vacant=fault!='denied',rollback='restored',approval=None,acceptance=None,
                    dispatch_authorized=False,publication_authorized=False)

    monkeypatch.setattr(flow,'preflight',failed)
    monkeypatch.setattr(delivery_eof,'repair',repair)
    args=base,rev,'controls','lock',output,lambda:None
    if fault=='none':
        assert flow.checked_source(*args)['status']=='repair_review_required'
        assert calls==[(base,rev,path,output,'controls','lock')]
    else:
        with pytest.raises(PermissionError if fault=='denied' else flow.subprocess.CalledProcessError):
            flow.checked_source(*args)
        assert len(calls)==int(fault=='denied')


@pytest.mark.parametrize('fault',['none','stale','stop','hold','drift','wrong','grant','private','lost','alias','whitespace'])
def test_join_only_matching_private_and_hosted_work(tmp_path, monkeypatch, fault):
    args = {k:tmp_path/k for k in ('objects','incoming','journal','output','hosted')}
    controls, prior, notices = (tmp_path/n for n in ('controls','prior','notices'))
    for d in (*args.values(),controls,prior,notices):
        d.mkdir(mode=0o700)
    lock = tmp_path/'lock'
    lock.touch()
    request = dict(controls=str(controls),lock=str(lock))
    args.update(template=tmp_path/'template',ci_template=prior/'plan',notice=notices/'pr',pin=flow.digest(request),
                ci_pin=flow.digest({}),revision='a'*40,base='b'*40)
    args['template'].write_text(json.dumps(request))
    args['ci_template'].write_text('{}')
    sdk = 'c'*40
    (args['incoming']/'proposed.json').write_text(json.dumps(dict(plan=dict(revision=sdk))))
    key = flow.delivery_selection.identity(sdk,args['revision'])
    folder = args['journal']/key
    calls = []
    if fault=='alias':
        args['hosted'] = args['output']
    if fault=='stale':
        args['notice'].touch()
    if fault=='hold':
        (args['hosted']/'observer-run').mkdir()
        (args['hosted']/'observer-run/ci-hold.json').touch()

    def launch(**kw):
        calls.append('launch')
        with flow.sdk_events.owner(args['journal']), pytest.raises(flow.sdk_events.ScopeBusy):
            flow.pipeline(**args)
        row = dict(key=key,source=args['revision'],sdk=sdk,base=args['base'],status='review_required',review='review',
                   submission=flow.digest({}),comparison=flow.digest({'private':1}),publication_authorized=fault=='grant',
                   dispatch_authorized=False,approval=None,acceptance=None)
        if not folder.exists():
            folder.mkdir()
            (folder/'submission.json').write_text('{}')
            (args['output']/'launch.json').write_text(json.dumps(row))
            (args['output']/'comparison.json').write_text('{"private":1}')
        if fault=='stop':
            (controls/'STOP').touch()
        return row

    def chain(*params):
        calls.append('chain')
        assert params==(folder,args['output'],args['notice'],args['ci_template'],args['hosted'],controls,lock,
                        flow.digest({}),args['ci_pin'])
        if fault=='drift':
            args['ci_template'].write_text('{ }')
        row = dict(status='matched',submission=flow.digest({}),review='wrong' if fault=='wrong' else 'review',
                   private=flow.digest({'private':int(fault!='private')}),approval=None,acceptance=None,dispatch_authorized=False)
        target = args['output']/'reconciled.json'
        if not target.exists():
            target.write_text(json.dumps(row if fault!='lost' else {}))
        return row

    monkeypatch.setattr(flow.delivery_launch,'launch',launch)
    monkeypatch.setattr(flow.delivery_chain,'chain',chain)
    def git(source,*cmd):
        if cmd[0]=='rev-parse':
            return args['revision'].encode()
        if cmd[0]=='merge-base':
            return args['base'].encode()
        assert cmd==('diff','--check',args['base'],args['revision'])
        return b'new blank line at EOF' if fault=='whitespace' else b''
    monkeypatch.setattr(flow,'original',git)
    if fault=='none':
        result = flow.pipeline(**args)
        snap = lambda: {p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
        before = snap()
        assert flow.pipeline(**args)==result and snap()==before
    else:
        with pytest.raises(PermissionError):
            flow.pipeline(**args)
        if fault in ('alias','stale','hold','whitespace'):
            assert not calls
        if fault in ('stop','grant'):
            assert calls==['launch']
