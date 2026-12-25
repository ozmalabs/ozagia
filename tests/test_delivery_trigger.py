import pytest
from ozagia.integrations.ozma import delivery_trigger as trigger


@pytest.mark.parametrize('fault',['none','scope','grant','history','sdk','merge','pin','records','review','comparison'])
def test_only_the_exact_completed_predecessor_can_wake_a_successor(fault):
    common = dict(approval=None,acceptance=None,dispatch_authorized=False,publication_authorized=False,
                  live_handover=False,submission='pin',review='review',records='records',tests=42)
    proof = dict(common,key='before')
    launch = dict(common,key='before',comparison=trigger.digest(proof),sdk='sdk')
    row = dict(common,status='matched',merge='base',sdk='sdk',private=launch['comparison'])
    subject = dict(key='after',sdk='sdk')
    if fault=='scope':
        subject['key']='before'
    if fault=='grant':
        launch['approval']=True
    if fault=='history':
        row['current_sdk_verified']=False
    if fault in ('sdk','merge','records','review'):
        row[fault]='wrong'
    if fault=='comparison':
        proof['head']='other'
    args = row,launch,proof,subject,'base','wrong' if fault=='pin' else 'pin'
    if fault=='none':
        trigger.predecessor(*args)
    else:
        with pytest.raises(PermissionError):
            trigger.predecessor(*args)
