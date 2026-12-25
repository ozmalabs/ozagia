import pytest
from ozagia.integrations.ozma import delivery_evidence as evidence


@pytest.mark.parametrize('fault', ['none', 'sdk', 'lanes', 'report', 'tree', 'ledger', 'products', 'records', 'grant',
                                  'history','swap','drift','approved','runtime','open','missing','same'])
def test_compare_lanes_without_grant(fault):
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False)
    transfer = dict(first_gate='B0', accountable_writer=None, inventory_acceptance=None,
                    lanes=[dict(lane=name, status='held') for name in evidence.transfer_review.LANES])
    queue = dict(transfer_review=transfer, packet_verified=True, sdk_tip=dict(tracking='sdk'),
                 pins=dict(runtime='runtime'), snapshot='snapshot')
    products = dict(claim='claim', records='records', publication='awaiting_contributor', private_merge='local',
                    media='media', gateway='gateway', provider='provider')
    packet = dict(limits, products_pin=evidence.digest(products), sdk='sdk', claim='claim', records='records',
                  private_merge='local', tree='tree', tests=8, inventory='cases', result_pin='pin',
                  repair={'ledger': 'ledger'}, consumer={'vacant': True})
    private = dict(limits, private_merge='local', hosted_merge='remote', tree='tree', tests=8, inventory='cases',
                   hosted_report='report')
    delivery = dict(limits, merged='sdk', main=dict(revision='sdk', verified=True, steps=69), branch=dict(steps=122),
                    dependents=dict(records='records', selections=15))
    hosted = dict(limits, products=products, private_comparison=private, merge='remote', tree='tree', inventory='cases',
                  tested='report', result='pin', ledger='ledger', delivery=delivery, capture='capture')
    if fault == 'none':
        row = evidence.compare(packet, hosted, queue)
        assert [v['governed_status'] for v in row['lanes']] == ['held'] * 6
        assert row['live_handover'] is False and row['inventory_acceptance'] is None
        return
    if fault in ('history','swap','drift','approved','runtime','open','missing','same'):
        def record(revision):
            scope = dict(snapshot='snapshot',project='ozma-sdk',kind='sdk-tracking-observation-v1',inputs=revision)
            result = dict(limits,tracking=revision,status='revision_review_required',applied=False,
                          live_handover=False,publication_authorized=False)
            return dict(scope=scope,status='observed',approval=None,dispatch_authorized=False,
                        result=result,digest=evidence.digest(result))
        earlier,current = record('sdk'),record('next')
        queue['sdk_tip'] = dict(current['result'],record=evidence.digest(current['scope']))
        start = dict(publication=dict(snapshot='snapshot',runtime='runtime',revision='sdk',dispatch_authorized=False),
                     intake=dict(revision='sdk',observation=evidence.digest(earlier['scope'])))
        first = dict(start,review_packet=packet)
        with pytest.raises(PermissionError):
            evidence.compare(packet,hosted,queue)
        if fault=='swap':
            earlier,current = current,earlier
        if fault=='drift':
            earlier['result']['tracking']='next'
        if fault=='approved':
            earlier['approval']=True
        if fault=='runtime':
            queue['pins']['runtime']='other'
        if fault=='open':
            transfer['lanes'][0]['status']='open'
        if fault=='missing':
            first['intake']=dict(start['intake'],observation='other')
        if fault=='same':
            queue['sdk_tip']['tracking']='sdk'
        args = packet,hosted,queue,start,first,earlier,current
        if fault=='history':
            row = evidence.historical(*args)
            assert row['current_sdk']=='next' and row['current_sdk_verified'] is False
            assert row['lanes'][0]['local']['sdk']=='sdk' and not row['publication_authorized']
        else:
            with pytest.raises(PermissionError):
                evidence.historical(*args)
        return
    if fault == 'lanes':
        transfer['lanes'].reverse()
    if fault == 'sdk':
        packet['sdk'] = 'changed'
    if fault == 'report':
        private['hosted_report'] = 'changed'
    if fault in ('tree', 'ledger'):
        hosted[fault] = 'changed'
    if fault == 'products':
        products['media'] = 'changed'
    if fault == 'records':
        delivery['dependents']['records'] = 'changed'
    if fault == 'grant':
        hosted['dispatch_authorized'] = True
    with pytest.raises(PermissionError):
        evidence.compare(packet, hosted, queue)
