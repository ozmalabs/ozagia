import pytest
from ozagia.integrations.ozma.delivery_review import reconcile


@pytest.mark.parametrize('fault', ['none', 'returned_to', 'released_by', 'successor_excluded', 'ledger', 'provider'])
def test_return_receipt_matches_products(fault):
    from ozagia.integrations.ozma.delivery_review import digest, returned
    from ozagia.core.media_delivery import BASE
    claim = dict(prior=12, successor=13, scope='delivery')
    pins = dict(media='a', gateway='b', provider='c', records='records')
    products = dict(pins, intake=dict(revision='sdk'))
    local = dict(revision='merge', ledger='roles')
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False)
    summary = dict(pins, **limits, controller=BASE, sdk='sdk', private_merge='merge', publication='awaiting_contributor')
    row = dict(limits, scope='delivery', incumbent=12, successor=13, revision='sdk', records='records',
               report='result', merge='merge', ledger='roles', products=summary)
    if fault == 'provider':
        summary['provider'] = 'changed'
    if fault == 'ledger':
        row['ledger'] = 'changed'
    receipt = dict(brief=digest(row), scope='delivery', returned_to=12, released_by=13, successor_excluded=True)
    if fault in receipt:
        receipt[fault] = 'changed'
    if fault == 'none':
        assert returned(claim, row, receipt, products, local, 'result') == receipt
    else:
        with pytest.raises(PermissionError):
            returned(claim, row, receipt, products, local, 'result')


@pytest.mark.parametrize('fault', ['none', 'result_pin', 'suite_pin', 'head', 'tree', 'tests', 'inventory', 'repair',
                                   'consumer', 'selections', 'private_merge', 'records', 'publication_authorized',
                                   'dispatch_authorized', 'approval', 'acceptance'])
def test_compare_review_packet(fault):
    stage = dict(head='head', tree='tree', tests=42, inventory='cases')
    common = dict(status='review_required', repair={'rollback': 'restored'}, consumer={'vacant': True})
    packet = dict(common, **stage, request_pin='request', result_pin='result', suite_pin='report', sdk='revision',
                  private_merge='local', selections=15, records='records', publication_authorized=False,
                  dispatch_authorized=False, live_handover=False, acceptance=None, approval=None)
    result = dict(common, stage=stage, private_merge=dict(stage, revision='local'), result='result',
                  delivery='revision', suite=dict(after='report'), audit=dict(records='records', selections=15),
                  products=dict(records='records', private_merge='local'))
    if fault == 'none':
        assert reconcile(result, packet)['review_packet'] == packet
    else:
        packet[fault] = 'changed'
        with pytest.raises(PermissionError):
            reconcile(result, packet)
