import json

import pytest

from ozagia.core.admissibility import agent_view, development_projection


def sample():
    context = dict(actor='reviewer', scope='repo', subject='task', incarnation='commit-a',
                   intent_revision='1', occurrence='review-1', snapshot='g1')
    fact = dict(id='read.allowed', context=context, source='test', observed_ms=1, expires_ms=20, evidence='verified')
    p = development_projection(context, 10, [fact], [])
    result = dict(format='org.ozma.resolution/1', context=context, goal=p['goal'], evaluated_ms=10,
                  satisfied=False, dispatch_authorized=False, steps=[dict(p['rules'][0], valid_until_ms=20)],
                  residuals={p['goal']: 'missing', 'inspected': 'missing'})
    return p, result


def test_read_only_view():
    p, result = sample()
    view = agent_view(p, json.dumps(result), now_ms=10)
    assert view['tasks'] == ['inspect.task']
    assert view['dispatch_authorized'] is False and view['approval'] is None
    assert 'facts' not in view
    apply = next(r for r in p['rules'] if r['task'] == 'propose.apply')
    assert {'lease.current', 'claim.current', 'review.accepted', 'checks.current'} <= set(apply['requires'])


@pytest.mark.parametrize('change', [dict(dispatch_authorized=True), dict(evaluated_ms=True),
                                    dict(context={}), dict(goal='other'), dict(satisfied=True),
                                    dict(residuals={'hidden': 'absent'}), dict(steps=[{}])])
def test_reject_unbound(change):
    p, result = sample()
    with pytest.raises(ValueError):
        agent_view(p, json.dumps(result | change), now_ms=10)


def test_no_replay_or_duplicate_keys():
    p, result = sample()
    raw = json.dumps(result)
    with pytest.raises(ValueError):
        agent_view(p, raw, now_ms=11)
    with pytest.raises(ValueError):
        agent_view(p, '{"goal":"other",' + raw[1:], now_ms=10)
    p['attempted'] = ['inspected']
    with pytest.raises(ValueError):
        agent_view(p, raw, now_ms=10)
