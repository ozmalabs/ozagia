import json
from pathlib import Path

import pytest

from ozagia.integrations.ozma import delivery_standalone as flow


@pytest.mark.parametrize('fault',['none','lost','held','paused','drift','grant','remote','duplicate','partial','lease'])
def test_private_completion_without_remote_effects(tmp_path,monkeypatch,fault):
    inputs={name:tmp_path/name for name in ('journal','output','hosted','incoming','objects')}
    controls,output,state,hints,previous=(tmp_path/n for n in ('controls','local','state','hints','prior'))
    for d in (*inputs.values(),controls,output,state,hints,previous):
        d.mkdir(mode=0o700)
    lock=tmp_path/'lock'
    lock.touch()
    inputs.update(template=tmp_path/'template',ci_template=tmp_path/'ci',notice=tmp_path/'notice')
    inputs['template'].write_text(json.dumps(dict(controls=str(controls),lock=str(lock),system='os')))
    for path in (inputs['ci_template'],inputs['incoming']/'proposed.json',previous/'reconciled.json'):
        path.write_text('{}')
    hint=hints/'wake.json'
    args=inputs,hint,state,previous,'submission',output
    monkeypatch.setattr(flow.delivery_event,'subject',lambda *a:dict(key='key'))
    calls=[]
    row=dict(scope='private integration',hosted_merge=None,approval=None,acceptance=None,dispatch_authorized=False,
             publication_authorized=False,live_handover=False,products={},submission='sub',merge='local',tests=3)

    class Worker:
        returncode=0

        def __init__(self,cmd,**kwargs):
            assert cmd[3]=='ozagia.integrations.ozma.delivery_local'
            calls.append('worker')
            self.pid=1 if fault=='duplicate' else len(calls)
            self.first=not hint.exists()
            if not self.first:
                assert kwargs['env']==flow.delivery_group.environment('private')

        def __enter__(self):
            return self

        def __exit__(self,*exc):
            pass

        def communicate(self,timeout):
            if self.first:
                for path in (hint,state/'private-only.json',output/'local/request.json'):
                    path.write_text('{}')
                if fault=='partial':
                    raise RuntimeError('interrupted')
                if fault=='grant':
                    row['approval']=True
                if fault=='remote':
                    row['hosted_merge']='unexpected'
                (output/'local/local.json').write_text(json.dumps(row))
            return json.dumps(row).encode(),None

    def job(directory,stem):
        calls.append(stem)
        for suffix in ('start','json','complete'):
            path=Path(directory)/(stem+'.'+suffix)
            if not path.exists():
                path.write_text('{}')

    def joint(template,pin,operation,directory,products,checkpoint):
        checkpoint()
        job(directory,'joint')
        if fault=='held':
            operation.parent.mkdir(parents=True)
            (operation.parent/'held.json').touch()
        return dict(receipt='joint',tree='tree',restored=['a'],media=dict(passed=148),controller=20,
                    publication='awaiting_contributor')

    def system(root,directory,controls,lock,parent,guard):
        guard()
        job(directory,'dispatch')
        return dict(parent=parent,host_lease=True if fault=='lease' else None,tests=['a'],receipt='os')

    inputs['pin']='pin'
    monkeypatch.setattr(flow.subprocess,'Popen',Worker)
    monkeypatch.setattr(flow.delivery_joint,'check',joint)
    monkeypatch.setattr(flow.delivery_os,'check',system)
    if fault in ('held','grant','remote','duplicate','partial','lease'):
        with pytest.raises(RuntimeError if fault=='partial' else PermissionError):
            flow.run(*args)
        assert not (output/'completed.json').exists()
    else:
        result=flow.run(*args)
        assert calls==['worker','joint','dispatch','worker'] and result['hosted_merge'] is None
        if fault=='lost':
            (output/'os/dispatch.complete').unlink()
        if fault=='paused':
            (controls/'PAUSE').touch()
        if fault=='drift':
            (previous/'reconciled.json').write_text('{"different":true}')
    calls.clear()
    before={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
    if fault=='none':
        assert flow.run(*args)==result
    else:
        with pytest.raises(PermissionError):
            flow.run(*args)
        assert not calls
    assert before=={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
