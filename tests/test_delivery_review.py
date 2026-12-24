import pytest
from ozagia.integrations.ozma.delivery_review import reconcile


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
