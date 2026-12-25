import pytest

from ozagia.integrations.ozma import delivery_span as span


@pytest.mark.parametrize('fault',['none','authority','time','missing','bool','future','grant'])
def test_receipt_graph_is_partial_and_has_two_verification_inputs(fault):
    records = {k:({'dispatch_authorized':False},11) for k in
               ('admission','claim','return','restart','private','hosted','readback','integration','reconciled')}
    records['return'] = ({'released_by':1},12)
    if fault=='authority':
        records['return'][0]['dispatch_authorized'] = True
    if fault=='grant':
        records['reconciled'][0]['approval'] = True
    if fault=='missing':
        records['claim'][0].clear()
    if fault in ('time','bool','future'):
        records['hosted'] = (records['hosted'][0],{'time':0,'bool':True,'future':21}[fault])
    args = records,'epoch','key',20
    if fault!='none':
        with pytest.raises(PermissionError):
            span.project(*args)
        return
    events = span.project(*args)
    assert len({e['id'] for e in events})==len(events)==9
    assert all(e['coverage']=='partial' and e['observed_ns']=='20' and 'approval' not in e for e in events)
    assert events[-1]['predecessors']==['ozagia/epoch/'+e['id'] for e in events[6:8]]
    assert events[6]['predecessors']==events[7]['predecessors']==['ozagia/epoch/'+events[5]['id']]
    assert events == span.project(*args)
