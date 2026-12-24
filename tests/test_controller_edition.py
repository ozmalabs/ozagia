import json
import subprocess

import pytest

from ozagia.core import controller_hls as hls
from ozagia.integrations.ozma import sdk_media as media


@pytest.mark.parametrize("fault", ["none", "line", "edition", "setup", "version", "exit", "empty"])
def test_edition_failure_identity(fault):
    phases = [
        [media.EDITION, stage, "failed" if stage == "call" else "passed"]
        for stage in ("setup", "call", "teardown")
    ]
    output = (hls.TEST + ":1269: in " + media.EDITION + "\n").encode()
    output += b"AssertionError: assert 'offer-theatrical' == 'offer-director-cut'\n"
    if fault == "line":
        output = output.replace(b":1269:", b":1270:")
    if fault == "edition":
        output = output.replace(b"offer-theatrical", b"other")
    if fault == "setup":
        phases[0][2] = "failed"
    result = dict(hls.VERSIONS, phases=phases)
    if fault == "version":
        result["fastapi"] = "changed"
    output += json.dumps(result).encode()
    proc = subprocess.CompletedProcess(
        [], 0 if fault == "exit" else 1, b"" if fault == "empty" else output
    )
    if fault == "none":
        assert media.inspect_edition(proc, True) == phases
    else:
        with pytest.raises(PermissionError):
            media.inspect_edition(proc, True)


@pytest.mark.parametrize('fault',['ok','context','name','line','duplicate','extra','syntax'])
def test_gateway_reconstructs_exact_hunks(fault):
    import difflib
    name='controller/state.py'
    base='pass\n'*12
    after=('broken (\n' if fault=='syntax' else 'a=1\n')+base+'b=2\n'
    patch=''.join(difflib.unified_diff(base.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name))
    if fault=='context':
        base='a=0\n'+base
    if fault=='name':
        name='controller/api.py'
    if fault=='line':
        patch=patch.replace('@@ -1,','@@ -2,')
    if fault=='duplicate':
        patch+=patch
    if fault=='extra':
        patch+='unexpected\n'
    if fault=='ok':
        assert media.gateway_product(name,base,patch)==after
    else:
        with pytest.raises(SyntaxError if fault=='syntax' else PermissionError):
            media.gateway_product(name,base,patch)


@pytest.mark.parametrize('fault',['ok','exit','missing','swapped','failed','version','repeat'])
def test_gateway_checks_each_phase(fault):
    expected=[[name,phase,'passed'] for name in ('one','two') for phase in ('setup','call','teardown')]
    phases=[row[:] for row in expected]
    if fault=='missing':
        phases.pop()
    if fault=='swapped':
        phases.reverse()
    if fault=='failed':
        phases[1][-1]='failed'
    if fault=='repeat':
        phases=expected=phases[:3]*2
    data=dict(hls.VERSIONS,phases=phases)
    if fault=='version':
        data['fastapi']='other'
    proc=subprocess.CompletedProcess([],int(fault=='exit'),stdout=json.dumps(data).encode())
    if fault=='ok':
        media.gateway_phases(proc,expected,2)
    else:
        with pytest.raises(PermissionError):
            media.gateway_phases(proc,expected,2)


@pytest.mark.parametrize('fault',['ok','repeat','missing','wrong_scope','wrong_parent','extra','changed','start','media','omitted_media'])
def test_native_selection_readback(tmp_path,fault):
    from ozagia.core.work_generation import Worklist,digest
    snap='f'*64
    journal=tmp_path/'stream-events.jsonl'
    journal.touch()
    def allocate(tasks,done):
        row=dict(snapshot=snap,selected=[t['id'] for t in tasks],deferred={},next_ms=None,dispatch_authorized=False)
        with journal.open('a') as stream:
            print(json.dumps(row),file=stream)
        return row
    work=Worklist(tmp_path,snap,allocate,require_journal=True)
    keys=[]
    expected=[]
    for i in range(4 if fault in ('media','omitted_media') else 3):
        expected.append(('ozmaos',str(i),digest([i])))
        parents=keys[:1] if fault!='wrong_parent' or i!=2 else keys[1:]
        keys.append(work.add('ozmaos',str(i),[i],lambda:dict(status='passed'),parents=parents))
        work.execute()
    if fault=='omitted_media':
        expected.pop()
    if fault in ('ok','media'):
        assert len(media.native_records(tmp_path,snap,expected))==len(keys)
        return
    if fault=='repeat':
        journal.write_bytes(journal.read_bytes()*2)
    if fault=='missing':
        journal.write_bytes(b'')
    if fault=='wrong_scope':
        expected.reverse()
    if fault=='extra':
        (work.folder/'extra').touch()
    if fault=='changed':
        path=work.folder/(keys[-1]+'.json')
        path.write_text(path.read_text().replace('passed','failed'))
    if fault=='start':
        (work.history.folder/keys[1]).unlink()
    with pytest.raises((PermissionError,ValueError)):
        media.native_records(tmp_path,snap,expected)


@pytest.mark.parametrize('fault',['proposal','snapshot','sdk','base','policy','filename','status'])
def test_media_packet_rejects_out_of_scope_publication(tmp_path,monkeypatch,fault):
    from ozagia.core import bootstrap_review as review,media_delivery as delivery
    link=dict(record='a'*64,file='media-'+'a'*64+'.patch',status='awaiting_contributor',
              publication_authorized=False,base=delivery.BASE,tree=delivery.REVIEW_TREE)
    queue=dict(snapshot=delivery.SNAPSHOT,sdk_tip=dict(tracking='revision'),media_handoff=link)
    if fault=='proposal':
        link['tree']='other'
    if fault=='snapshot':
        queue['snapshot']='other'
    if fault=='sdk':
        queue['sdk_tip']['tracking']='other'
    if fault=='base':
        link['base']='other'
    if fault=='policy':
        link['publication_authorized']=True
    if fault=='filename':
        link['file']='other.patch'
    if fault=='status':
        link['status']='approved'
    monkeypatch.setattr(review,'read_pair',lambda *_:(queue,{}))
    monkeypatch.setattr(media,'head',lambda *_:delivery.BASE)
    with pytest.raises(PermissionError):
        media.media_packet(tmp_path,tmp_path,tmp_path,dict(sdk='revision'),lambda:None)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('held',[[],['provider'],['media_patch'],['provider','media_patch']])
def test_native_summary_preserves_separate_holds(held):
    extra={name:dict(status='held' if name in held else expected)
           for name,expected in [('provider','passed'),('media_patch','verified')]}
    row=media.native_summary(dict(tests=20),'gateway',True,'parent','sdk',extra)
    assert row['status']==('held' if held else 'passed') and row['holds']==held
    assert row['gateway_status']=='passed' and row['tests']==20
