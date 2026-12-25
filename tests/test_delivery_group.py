import json
import subprocess
import sys

import pytest

from ozagia.integrations.ozma import delivery_group as group


def test_process_scopes_and_pins(tmp_path,monkeypatch):
    monkeypatch.setattr(group.delivery_event,'subject',lambda inputs:dict(key='key'))
    monkeypatch.setenv('GH_TOKEN','test-placeholder')
    template=tmp_path/'template'
    template.write_text(json.dumps(dict(controls='controls',lock='capacity')))
    inputs=dict(template=template,journal=tmp_path/'journal',output='private',base='base',revision='revision',
                proposal_branch='dev/branch',hosted='hosted',notice='notice')
    cmds=group.commands(inputs,'wake','state','prior','pin','after')
    assert set(cmds)=={'trigger','event','private','hosted','after'}
    assert cmds['after'][4:7]==['--after','after','--os-check']
    assert cmds['trigger'][-4:]==['--previous','prior','--previous-submission','pin']
    assert cmds['private'][5]==str(tmp_path/'journal/key') and '--notice' not in cmds['private']
    assert cmds['hosted'][-4:]==['--hosted','hosted','--notice','notice']
    assert all(cmd[3].startswith('ozagia.integrations.ozma.delivery_') for cmd in cmds.values())
    assert {k for k in cmds if 'GH_TOKEN' in group.environment(k)}=={'event','hosted'}


@pytest.mark.skipif(not hasattr(group.os,'pidfd_open'), reason='Linux observer')
@pytest.mark.parametrize('fault',['none','reader','writer'])
def test_reader_failure_preserves_writer(tmp_path,fault):
    cmd=[sys.executable,'-IB','-c']
    wait='import sys; sys.stdin.read()'
    with subprocess.Popen([*cmd,'raise SystemExit(2)' if fault=='writer' else wait],stdin=subprocess.PIPE) as child:
        try:
            reader='raise SystemExit(2)' if fault=='reader' else 'print("{}")'
            if fault=='writer':
                import select
                fd=group.os.pidfd_open(child.pid)
                try:
                    assert select.select([fd],[],[],5)[0]
                finally:
                    group.os.close(fd)
            if fault=='none':
                assert group.observe([*cmd,reader],'private',child,tmp_path)=={}
            else:
                with pytest.raises(PermissionError):
                    group.observe([*cmd,reader],'private',child,tmp_path)
            if fault!='writer':
                assert child.poll() is None
        finally:
            child.stdin.close()


@pytest.mark.parametrize('fault',['none','missing','paused','changed','partial','grant'])
def test_completed_group_never_reissues_trigger_or_hosted_requests(tmp_path,monkeypatch,fault):
    roots = {name:tmp_path/name for name in ('journal','output','hosted','incoming','objects')}
    previous,state,after,output,events,controls,notices = (tmp_path/n for n in (
        'previous','state','after','group','events','controls','notices'))
    for d in (*roots.values(),previous,state,after,output,events,controls,notices):
        d.mkdir(mode=0o700)
    event = events/'wake.json'
    inputs = dict(roots,notice=notices/'pr',template=tmp_path/'template',ci_template=tmp_path/'ci',
                  revision='source',base='base',proposal_branch='dev/test')
    expected = dict(key='key')
    monkeypatch.setattr(group.delivery_event,'subject',lambda *a:expected)
    save = lambda path,row:path.write_text(json.dumps(row,sort_keys=True))
    save(inputs['template'],dict(controls=str(controls),lock='lock'))
    for path in (inputs['ci_template'],inputs['incoming']/'proposed.json',previous/'reconciled.json'):
        save(path,{})
    args = inputs,event,state,previous,'pin',after,output
    cmds = group.commands(*args[:-1])
    pin = group.digest(expected)
    save(output/'started.json',dict(expected=expected,previous=group.digest({}),submission='pin',commands=group.digest(cmds)))
    save(output/'trigger.json',dict(previous=group.digest({}),event=pin,approval=None,acceptance=None,dispatch_authorized=False))
    limits = dict(approval=None,acceptance=None,dispatch_authorized=False,publication_authorized=False)
    private = dict(limits,submission='submission')
    hosted = dict(private,run=1,steps=106,capture='capture')
    save(output/'private.json',private)
    save(output/'hosted.json',hosted)
    readback = dict(comparison=dict(capture_digest='capture',run_id=1,steps=106))
    comp = inputs['hosted']/'observer-run/comparison'
    comp.mkdir(parents=True)
    save(comp/'readback.json',readback)
    dependent = dict(limits,event=pin,merge='merge',integration='integration')
    if fault=='grant':
        dependent['approval']=True
    result = dict(private,merge='merge',integration='integration',status='matched',readback=group.digest(readback))
    save(inputs['output']/'reconciled.json',result)
    save(state/'completed.json',dict(event=pin,result=result))
    save(state/'start.json',expected)
    save(after/'verified.json',dependent)
    if fault!='missing':
        save(event,expected)
    if fault=='paused':
        (state/'PAUSE').touch()
    if fault=='changed':
        save(event,dict(key='different'))
    if fault!='partial':
        save(output/'completed.json',dict(private,event=pin,merge='merge',integration='integration',live_handover=False,
                                         hosted=group.digest(hosted),dependent=group.digest(dependent)))
    calls=[]

    def invoke(cmd,**kwargs):
        name = next(k for k,v in cmds.items() if v==cmd)
        calls.append(name)
        return json.dumps(dict(private=private,event=result,after=dependent)[name]).encode()

    monkeypatch.setattr(group.subprocess,'check_output',invoke)
    before = {p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
    if fault=='none':
        assert group.run(*args)['merge']=='merge'
    else:
        with pytest.raises(PermissionError):
            group.run(*args)
    assert calls==(['private','event','after'] if fault in ('none','grant') else [])
    assert before=={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
