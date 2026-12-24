from hashlib import sha256
import json

import pytest

from ozagia.integrations.ozma.portfolio_replay import normalized, publication


@pytest.mark.parametrize('fault',['none','pause','replace','public','reuse'])
def test_handoff_reservation(tmp_path,fault):
    from ozagia.integrations.ozma.portfolio_handoff import reserve,retain
    folder,controls,root=[tmp_path/n for n in ('results','controls','sdk')]
    for d in (folder,controls,root):
        d.mkdir(mode=0o700)
    guard=reserve(folder,controls,root)
    if fault=='pause':
        (controls/'PAUSE').touch()
    elif fault=='public':
        folder.chmod(0o755)
    elif fault=='replace':
        controls.rename(tmp_path/'previous')
        controls.mkdir()
    elif fault=='reuse':
        with pytest.raises(PermissionError):
            reserve(folder,controls,root)
        return
    if fault=='none':
        assert retain(folder,'first.json',b'{}',guard)==sha256(b'{}').hexdigest()
        assert not (folder/'first.json').stat().st_mode & 0o077
    else:
        with pytest.raises(PermissionError):
            retain(folder,'first.json',b'{}',guard)
        assert not (folder/'first.json').exists()


@pytest.mark.parametrize('signal',[b'continue\n',b'other\n',b''])
def test_claim_barrier_holds_owner_until_signal(tmp_path,signal):
    import subprocess
    import sys
    import select
    from pathlib import Path
    from ozagia.integrations.ozma import sdk_events
    script='''
import sys
sys.path.insert(0,sys.argv[1])
from ozagia.integrations.ozma import sdk_events
sdk_events._watch=lambda *a,**kw:print('ran')
sdk_events.watch('.',handoff_barrier=True,once=True,heavy_lock='lock')
'''
    src=Path(sdk_events.__file__).resolve().parents[3]
    with subprocess.Popen([sys.executable,'-IB','-c',script,str(src)],cwd=tmp_path,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            assert select.select([proc.stderr],[],[],20)[0]
            assert proc.stderr.readline().strip()==b'SDK checkout claimed'
            with pytest.raises(ValueError),sdk_events.owner(tmp_path):
                pytest.fail('overlapping owner')
            output,_=proc.communicate(signal,timeout=15)
            assert (proc.returncode==0)==(signal==b'continue\n')
            assert output==(b'ran\n' if signal==b'continue\n' else b'')
        finally:
            if proc.poll() is None:
                proc.terminate()
    with sdk_events.owner(tmp_path):
        pass


@pytest.mark.parametrize('fault',['none','different_tree','missing','unexpected','changed','retry','unverified'])
def test_only_publication_may_return(fault):
    held=dict(source='portfolio origin/main',status='held',verified=False,reason='PublicationUnavailable',
              integration=dict(status='matched',tree='tree'))
    prior=dict(tracking_comparison=held,consumer='unchanged')
    tracked=dict(held,status='matched',verified=True,hosted=dict(verified=True))
    del tracked['reason']
    later=dict(prior,tracking_comparison=tracked,coordinator_readback=dict(status='matched'),publication_retry=True)
    if fault=='none':
        publication(prior,later)
        return
    if fault=='different_tree':
        tracked['integration']=dict(status='matched',tree='other')
    elif fault=='missing':
        later['coordinator_readback']['status']='held'
    elif fault=='unexpected':
        held['reason']='PermissionError'
    elif fault=='changed':
        later['consumer']='changed'
    elif fault=='retry':
        later['publication_retry']=1
    else:
        tracked['hosted']['verified']=False
    with pytest.raises(PermissionError):
        publication(prior,later)


@pytest.mark.parametrize('fault',['none','source','input','reuse','false_replay'])
def test_replay_metadata_is_checked_before_comparison(fault):
    def part(**kwargs):
        return dict(reused=True,**kwargs)
    def pin(row):
        return sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    own=part(overview_bundle=part())
    proof=part(source_report=pin(dict(ozagia=own))+'-tests.json')
    checksum=pin(dict(ozagia=own,overview_integration=proof))
    transfer=part(input_report=checksum+'-tests.json',input_sha256=checksum)
    event=part(ozagia=own,overview_integration=proof,overview_transfer=transfer,
               prepared=part(local=part(),coordinator=part(),advisory=part(),review_checkout=part()),
               media=part(delivery=part(),edition=part()),ozmaos=part(),portfolio_readers=dict(checks={'Q1':part()}))
    if fault=='none':
        assert normalized(event,True)['overview_transfer']=={} and transfer['reused']
        return
    if fault=='source':
        proof['source_report']='changed'
    elif fault=='input':
        transfer['input_sha256']='other'
    elif fault=='reuse':
        event['prepared']['local']['reused']=1
    with pytest.raises(PermissionError):
        normalized(event,fault!='false_replay')
