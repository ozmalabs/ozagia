import json
import os
import sys

import pytest
from ozagia.integrations.ozma import delivery_watch as runner


@pytest.mark.parametrize('fault',['none','reader','pause','plan','overlap','hold'])
def test_scoped_reader_group(tmp_path, monkeypatch, fault):
    work, private, parent, controls = [tmp_path/k for k in ('work','private','host','controls')]
    observer = parent/'observer'
    for d in (work,private,parent,controls,observer,observer/'output',observer/'comparison',work/'work',work/'work/delivery'):
        d.mkdir(mode=0o700)
    lock = tmp_path/'capacity'
    lock.touch()
    plan = dict(revision='head', base_revision='base')
    proposal = dict(head='head', base='base', review='review')
    pin = runner.digest(proposal)
    plan_pin = runner.digest(plan)
    proof = dict(submission=pin, review='review', publication_authorized=False, head='head')
    for path, value in [(work/'submission.json',proposal),(private/'comparison.json',proof),
                        (parent/'plan.json',plan),(parent/'discovery.json',dict(proof,plan=plan_pin))]:
        path.write_text(json.dumps(value))
    args = work,private,observer,controls,lock,pin,plan_pin
    jobs = runner.commands(*args,'review')
    assert [hosted for _,hosted in jobs]==[True,True,False]
    assert all('--plan-pin' in cmd and '--lock' in cmd for cmd,_ in jobs)
    assert '--follow' in jobs[1][0] and '--await-completion' in jobs[0][0]
    monkeypatch.setenv('GH_TOKEN','marker')
    result = dict(status='matched', submission=pin, review='review', dispatch_authorized=False)
    scripts = []
    for i, (cmd, hosted) in enumerate(jobs):
        code = f'import os,sys;from pathlib import Path;assert (os.getenv("GH_TOKEN")=="marker")=={hosted};'
        if fault=='reader' and i==1:
            code += 'sys.exit(1)'
        elif fault=='hold' and i==0:
            code += f'Path({str(observer/"ci-hold.json")!r}).touch();sys.exit(2)'
        elif i==2:
            code += f'Path({str(private/"reconciled.json")!r}).write_text({json.dumps(result)!r})'
        scripts.append(([sys.executable,'-IB','-c',code],hosted))
    monkeypatch.setattr(runner,'commands',lambda *a:scripts)
    if fault=='pause':
        (controls/'PAUSE').touch()
    if fault=='plan':
        (parent/'plan.json').write_text('{}')
    if fault=='none':
        assert runner.watch(*args)==result
    elif fault=='overlap':
        with runner.sdk_events.owner(parent), pytest.raises(runner.sdk_events.ScopeBusy):
            runner.watch(*args)
    else:
        with pytest.raises(RuntimeError if fault in ('reader','hold') else PermissionError):
            runner.watch(*args)
    assert not os.path.lexists(observer/'comparison/response.json')
