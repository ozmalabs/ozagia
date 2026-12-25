import pytest

from ozagia.integrations.ozma import delivery_after as after


@pytest.mark.parametrize('fault',['none','stale','authority','sdk','mixed','tree','order','vacancy','historical','lease'])
def test_only_reconciled_private_media_and_gateway_are_eligible(fault):
    sdk = after.span_revision.MERGED
    lanes = [dict(lane=name,governed_status='held',local=data) for name,data in (
        ('bounded SDK task',dict(sdk=sdk)),('one consumer',dict(vacant=True)),
        ('media',dict(publication='awaiting_contributor',report='media')),
        ('controller',dict(publication='awaiting_contributor',report='gateway')),
        ('OS',dict(host_lease=None)),('Ozagia self-maintenance',dict(merge='merge',repair=dict(rollback='restored'))))]
    row = dict(scope='local delivery comparison',records='records',integration='integration',lanes=lanes)
    if fault=='authority':
        lanes[2]['governed_status']='accepted'
    if fault=='sdk':
        lanes[0]['local']['sdk']='other'
    if fault=='mixed':
        lanes[3]['local']['publication']='published'
    if fault=='order':
        lanes.reverse()
    if fault=='vacancy':
        lanes[1]['local']['vacant']=False
    if fault=='lease':
        lanes[4]['local']['host_lease']='lease'
    result = dict(status='matched',observer=after.digest(row),records='records',integration='integration',sdk=sdk,merge='merge')
    if fault=='stale':
        row['records']='newer'
    if fault=='historical':
        result['current_sdk']='newer'
    if fault=='tree':
        result['merge']='other'
    if fault=='none':
        assert after.products(result,row)==dict(media='media',gateway='gateway')
    else:
        with pytest.raises(PermissionError):
            after.products(result,row)
