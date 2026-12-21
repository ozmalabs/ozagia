from copy import deepcopy

import pytest

from ozagia.core import inventory_attestation as check


@pytest.mark.parametrize('fault', ['valid', 'alias', 'key', 'epoch', 'future', 'expired', 'revoked',
                                   'subject', 'run', 'scope', 'order', 'extra', 'decision', 'policy'])
def test_pair(monkeypatch, fault):
    binding = dict(subject='a' * 64, run='b' * 64, runtime='c' * 40)
    monkeypatch.setattr(check, 'subject', lambda _: binding)
    policy = dict(scope='fixture', epoch=3, writer='fixture.writer', valid_from=1, expires_at=100,
                  designation=dict(principal='fixture.owner', key='a' * 64),
                  review=dict(principal='fixture.reader', key='b' * 64), revoked=[])
    rows = []
    for role in check.ROLES:
        ref = dict(binding, writer=policy['writer'], epoch=3, issued_at=5, expires_at=80,
                   decision='designate' if not rows else 'accept_inventory')
        rows.append(dict(scope='fixture', kind='org.ozagia.inventory-' + role + '/1', ref=ref,
                         point=check.digest(ref), parents=[r['point'] for r in rows]))
    monkeypatch.setattr(check, 'verify', lambda repo, pairs: deepcopy(rows))
    if fault == 'alias':
        policy['review']['principal'] = policy['writer']
    elif fault == 'key':
        policy['review']['key'] = policy['designation']['key']
    elif fault == 'epoch':
        policy['epoch'] += 1
    elif fault == 'future':
        rows[1]['ref']['issued_at'] = 11
    elif fault == 'expired':
        rows[0]['ref']['expires_at'] = 10
    elif fault == 'revoked':
        policy['revoked'].append(rows[0]['point'])
    elif fault in ('subject', 'run'):
        rows[1]['ref'][fault] = 'd' * 64
    elif fault == 'scope':
        rows[0]['scope'] = 'other'
    elif fault == 'order':
        rows[1]['parents'] = []
    elif fault == 'extra':
        rows[1]['ref']['dispatch_authorized'] = True
    elif fault == 'decision':
        rows[1]['ref']['decision'] = 'approve_all'
    elif fault == 'policy':
        policy['expires_at'] = 10
    args = ({}, policy, dict.fromkeys(check.ROLES), None, lambda: 10)
    if fault == 'valid':
        result = check.inspect(*args)
        assert result['acceptance'] is None and result['approval'] is None
        assert not result['dispatch_authorized'] and not result['live_handover']
    else:
        with pytest.raises(ValueError):
            check.inspect(*args)
