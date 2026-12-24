from dataclasses import replace

import pytest

from ozagia.core.access import Grants, LOCAL_OPERATOR, NOBODY
from ozagia.core.agent_bridge import RunBridge, local_actor
from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment
from ozagia.native_inference import Snapshot, demo_view, inference_view, mesh_usage_view, profiles_view


@pytest.fixture
def snapshot():
    source = Provenance('explicit', 'project', 1)
    policy = resolve_policy([IntentRule('locality', 'host_only', 'mandatory', source),
                             IntentRule('budget_cap', 1, 'mandatory', source)])
    return Snapshot('p', '1', policy, CatalogSnapshot('v', (
        Deployment('local', True, True, ('answer',), 200, 0.7),
        Deployment('fast', False, True, ('answer',), 10, 0.1),
        Deployment('review', True, False, ('independent_review',), 150, 0.2),
    )), ())


def view(snapshot, **kwargs):
    return inference_view(LOCAL_OPERATOR, 'p', lambda: snapshot, policy_revision='1', catalog_revision='v',
                          **kwargs)['rows']


def test_simulation(snapshot):
    assert len(demo_view()['rows']) == 6
    assert view(snapshot)[0]['detail'].startswith('local ')
    assert view(snapshot, evidence={'fresh': True, 'sufficient': True})[0]['label'] == 'reuse_evidence'
    assert view(snapshot, pin='local')[0]['label'] == 'pinned'
    assert view(snapshot, pin='fast')[0]['label'] == 'blocked'
    assert view(snapshot, task='change_review')[0]['label'] == 'blocked'
    unknown = replace(snapshot.catalog.deployments[0], max_cost=None)
    assert view(replace(snapshot, catalog=CatalogSnapshot('v', (unknown,))))[0]['label'] == 'blocked'
    assert view(replace(snapshot, charges=None))[0]['label'] == 'blocked'
    assert view(replace(snapshot, charges=({'id': 'x', 'budget_state': 'unknown', 'budget_amount': 'NaN'},)))[0]['label'] == 'blocked'


def test_access_and_revision(snapshot):
    for grants in [NOBODY, Grants({'p': 'owner'}), Grants({'p': 'viewer'}, system=True)]:
        assert not inference_view(grants, 'p', lambda: pytest.fail('loaded'), policy_revision='1',
                                  catalog_revision='v')['rows']
    assert not view(replace(snapshot, project='other'))
    stale = view(replace(snapshot, catalog=replace(snapshot.catalog, revision='old')))
    assert len(stale) == 1 and stale[0]['label'] == 'blocked' and 'local' not in str(stale)


def test_uncertain_hold_and_restart(tmp_path, snapshot):
    calls = []
    path = tmp_path / 'disposable.db'
    owner = LocalAssignmentOwner(path, lambda *args: calls.append(args))
    args = dict(authority=Authority('alice', 'ask', '1', True, True, True), task='question',
                policy=snapshot.policy, catalog=snapshot.catalog, capability='answer', max_cost=1,
                ttl=60, enabled=True)
    result = owner.assign(**args)
    assert result.status == 'unknown'
    owner = LocalAssignmentOwner(path, lambda *args: pytest.fail('replay'))
    assert owner.assign(**args).status == 'blocked'
    assert view(replace(snapshot, charges=tuple(owner.recover())))[0]['label'] == 'blocked'
    ident = result.assignment_id
    receipt = dict(assignment_id=ident, task_id='ask', principal='alice', policy_revision='1',
                   read_only=True, actual_spend='0.30', evidence='private')
    assert owner.reconcile(ident, owner_lookup=lambda _: dict(receipt, principal='other')).status == 'unknown'
    assert owner.reconcile(ident, owner_lookup=lambda _: receipt).status == 'completed'
    rows = view(replace(snapshot, charges=tuple(owner.recover())))
    assert rows[0]['label'] == 'inference_candidate' and 'actual 0.30' in rows[2]['detail']
    assert 'private' not in str(rows) and calls == [('local', 'ask')]


def test_usage(tmp_path, monkeypatch):
    bridge = RunBridge(tmp_path, tmp_path / 'unused')
    calls = []

    def rpc(op):
        calls.append(op)
        return dict(ok=True, usage=dict(settled=2, unknown=1, input_tokens=20, output_tokens=7,
                                        actual_micro_usd=41, reserved_micro_usd=2, elapsed_ms=50, raw='secret'))

    monkeypatch.setattr(bridge, '_rpc', rpc)
    assert not mesh_usage_view(bridge, local_actor(NOBODY))['rows']
    usage = mesh_usage_view(bridge, local_actor())
    assert '41 micro-USD' in str(usage) and 'secret' not in str(usage)
    assert calls == ['mesh_usage']


def test_service_readback_after_restart(tmp_path, monkeypatch):
    calls = []
    status = dict(inference={'profile_id': 'edge'}, active_session='f' * 32, draining=True,
                  inference_profiles=[dict(id='edge', label='Local', model='small', revision='7')])

    def restarted():
        bridge = RunBridge(tmp_path, tmp_path / 'unused')
        monkeypatch.setattr(bridge, '_status', lambda: calls.append('status') or status)
        return bridge

    assert not profiles_view(restarted(), local_actor(NOBODY))['rows']
    before = profiles_view(restarted(), local_actor())
    assert 'draining' in str(before) and 'f' * 32 not in str(before)
    assert before == profiles_view(restarted(), local_actor())
    status['inference_profiles'][0]['revision'] = '8'
    assert 'revision 8' in str(profiles_view(restarted(), local_actor()))
    assert calls == ['status'] * 3
