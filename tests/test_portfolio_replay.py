from hashlib import sha256
import json

import pytest

from ozagia.integrations.ozma.portfolio_replay import normalized, publication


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
