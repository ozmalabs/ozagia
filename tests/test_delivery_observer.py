import pytest
from ozagia.integrations.ozma.delivery_observer import bind, digest


@pytest.mark.parametrize('fault', ['none', 'head', 'base', 'pin', 'released_by', 'returned_to', 'scope',
                                   'successor_excluded', 'approval', 'publication_authorized', 'live_handover'])
def test_observer_requires_bound_return(fault):
    claim = dict(prior=100, successor=101, scope='work', overlap_denied=True, stale_denied=True)
    receipt = dict(returned_to=100, released_by=101, scope='work', successor_excluded=True)
    pins = dict(request_pin='request', result_pin='result', suite_pin='suite', products_pin='products')
    packet = dict(pins, head='head', base='base', claim=claim, ownership_return=receipt, status='review_required',
                  publication_authorized=False, live_handover=False, dispatch_authorized=False,
                  acceptance=None, approval=None)
    plan = dict(revision='head', base_revision='base')
    if fault == 'none':
        assert bind(packet, plan, digest(packet)) == pins
        return
    if fault in receipt:
        receipt[fault] = 'different'
    elif fault in packet:
        packet[fault] = 'different'
    with pytest.raises(PermissionError):
        bind(packet, plan, 'different' if fault == 'pin' else digest(packet))
