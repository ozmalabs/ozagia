import json
import pytest
from ozagia.integrations.ozma import delivery_event as event


@pytest.mark.parametrize('fault',['none','pause','path','sdk','changed','partial','lost','grant','replaced','overlap'])
def test_only_one_pinned_event_can_start_work(tmp_path,monkeypatch,fault):
    inputs = {k:tmp_path/k for k in ('journal','incoming','objects','output','hosted')}
    controls,state,events = (tmp_path/n for n in ('controls','state','events'))
    for d in (*inputs.values(),controls,state,events):
        d.mkdir(mode=0o700)
    plan=dict(revision='a'*40)
    template=dict(controls=str(controls),span=['','','','',event.digest(plan)])
    inputs.update(template=tmp_path/'template',ci_template=tmp_path/'ci',notice=tmp_path/'notice',revision='b'*40,
                  pin=event.digest(template),ci_pin=event.digest({}),base='c'*40,proposal_branch='dev/work')
    inputs['template'].write_text(json.dumps(template))
    inputs['ci_template'].write_text('{}')
    (inputs['incoming']/'proposed.json').write_text(json.dumps(dict(plan=plan)))
    expected=event.subject(inputs)
    folder=inputs['journal']/expected['key']
    hint=events/'wake.json'
    args=hint,state,inputs
    calls=[]

    def wake(path,dirs,guard,timeout):
        assert path==hint and events in dirs and timeout==3600
        row=expected.copy()
        if fault=='pause':
            (controls/'PAUSE').touch()
        if fault=='path':
            row['output']='/another/path'
        if fault=='sdk':
            row['sdk']='e'*40
        if fault=='changed':
            inputs['ci_template'].write_text('{ }')
        hint.write_text(json.dumps(row))
        guard()

    def launch(**kwargs):
        assert kwargs==inputs
        calls.append(1)
        if fault=='overlap':
            with pytest.raises(event.sdk_events.ScopeBusy):
                event.follow(*args)
        if fault=='partial':
            raise RuntimeError('interrupted')
        if fault=='replaced':
            hint.write_text(json.dumps(expected))
        row=dict(status='matched',sdk=plan['revision'],submission=event.digest({}),approval=None,acceptance=None,
                 live_handover=False,dispatch_authorized=False,publication_authorized=fault=='grant')
        if not folder.exists():
            for parent,names in ((folder,['submission.json','result.json','work/delivery/cycle.json']),
                                 (inputs['output'],['comparison.json','launch.json']),
                                 (inputs['hosted'],['discovery.json','plan.json','observer-run/lanes.json',
                                      'observer-run/comparison/readback.json','observer-run/comparison/response.json'])):
                for name in names:
                    path=parent/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text('{}')
            inputs['notice'].write_text('{}')
            (inputs['output']/'reconciled.json').write_text(json.dumps(row))
        return row

    monkeypatch.setattr(event,'wait_capture',wake)
    monkeypatch.setattr(event.delivery_pipeline,'pipeline',launch)
    from ozagia.integrations.ozma import delivery_replay

    def reopen(config,key,guard):
        guard()
        assert config == inputs and key == expected['key']
        return json.loads((inputs['output']/'reconciled.json').read_bytes())

    monkeypatch.setattr(delivery_replay,'reopen',reopen)
    if fault in ('none','overlap','lost'):
        result=event.follow(*args)
        if fault=='lost':
            inputs['notice'].unlink()
            with pytest.raises(PermissionError):
                event.follow(*args)
            assert len(calls)==1
        else:
            before={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
            assert event.follow(*args)==result and before=={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
            assert calls == [1]
    elif fault=='partial':
        with pytest.raises(RuntimeError):
            event.follow(*args)
        with pytest.raises(PermissionError):
            event.follow(*args)
        assert len(calls)==1
    else:
        with pytest.raises(PermissionError):
            event.follow(*args)
        assert not (state/'completed.json').exists()
        assert len(calls)==int(fault in ('grant','replaced'))
