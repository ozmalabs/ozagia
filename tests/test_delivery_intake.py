import pytest
from ozagia.integrations.ozma.delivery_intake import validate


@pytest.mark.parametrize('fault', ['none', 'rank', 'snapshot', 'old', 'record', 'scope', 'dispatch', 'phase', 'expired'])
def test_only_observed_top_ranked_work(fault):
    tip = dict(tracking='revision', status='revision_review_required', approval=None, acceptance=None,
               publication_authorized=False, applied=False, dispatch_authorized=False, live_handover=False)
    record = dict(scope=dict(project='ozma-sdk', kind='sdk-tracking-observation-v1'), result=tip.copy())
    queue = dict(snapshot='snapshot', sdk_tip=dict(tip, record='key'))
    status = dict(phase='idle', next_wake_us=10**18, evidence=dict(snapshot='snapshot'))
    rank = dict(snapshot='snapshot', ranked=[dict(task='sdk:C2')])
    if fault == 'rank':
        rank['ranked'] = []
    if fault == 'snapshot':
        rank['snapshot'] = 'stale'
    if fault == 'old':
        queue['sdk_tip']['tracking'] = 'previous'
    if fault == 'record':
        record['result']['status'] = 'changed'
    if fault == 'scope':
        record['scope']['project'] = 'other'
    if fault == 'dispatch':
        queue['sdk_tip']['dispatch_authorized'] = record['result']['dispatch_authorized'] = True
    if fault == 'phase':
        status['phase'] = 'running'
    if fault == 'expired':
        status['next_wake_us'] = 0
    if fault == 'none':
        result = validate(queue, status, rank, 'revision', record)
        assert result['observation'] == 'key' and result['dispatch_authorized'] is False
    else:
        with pytest.raises(PermissionError):
            validate(queue, status, rank, 'revision', record)
