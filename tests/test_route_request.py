from __future__ import annotations

import pytest

from ozagia.eval.route_evidence import replay
from ozagia.eval.route_request import SCHEMA, build_portfolio_preview, build_request, main
from tests.test_route_evidence import _events


def _portfolio():
    return {
        'schema': 'ozagia.portfolio.v1', 'snapshot_digest': 'graph-snapshot',
        'members': [{'id': 'sdk'}],
        'tasks': [{'id': 'sdk:plan:T0', 'project': 'sdk', 'plan': 'plan', 'local_id': 'T0',
                   'status': 'Open', 'readiness': 'unknown', 'source_revision_state': 'current',
                   'blockers': [], 'ci': {'state': 'unknown'}}],
    }


def test_build_request_requires_validated_scope_and_returns_detached_projection():
    projection = replay(_events(), scope='scope-a')
    plan = {
        'snapshot': 'snapshot-1', 'scope': 'scope-a', 'phase': 'implementation',
        'rubric': 'fixture-v1', 'policy': {'objective': 'highest_quality'},
        'routes': [{'id': 'loopback'}],
    }
    request = build_request(projection, plan)
    assert request['schema'] == SCHEMA
    assert request['replay'] == projection
    request['routes'][0]['id'] = 'mutated'
    request['replay']['attempts'].clear()
    assert plan['routes'][0]['id'] == 'loopback'
    assert projection['attempts']


def test_build_request_rejects_raw_replay_mismatched_scope_and_extra_fields():
    projection = replay(_events(), scope='scope-a')
    plan = {
        'snapshot': 'snapshot-1', 'scope': 'scope-a', 'phase': 'implementation',
        'rubric': 'fixture-v1', 'policy': {}, 'routes': [],
    }
    with pytest.raises(ValueError, match='validated MR0 replay projection'):
        build_request([], plan)
    with pytest.raises(ValueError, match='scope does not match'):
        build_request(projection, plan | {'scope': 'scope-b'})
    with pytest.raises(ValueError, match='plan must supply'):
        build_request(projection, plan | {'replay': projection})


def _inquiry(snapshot='graph-snapshot'):
    return {
        'evidence_snapshot_digest': snapshot,
        'consequence': 'A shared contract may break downstream consumers',
        'affected_parties': ['sdk-consumer', 'ozagia-maintainer'],
        'recipient': {
            'id': 'sdk-consumer', 'intended_outcome': 'Preserve the pinned interface',
            'acceptance_evidence': ['consumer contract tests'], 'observed_outcome': None,
        },
        'plausible_cases': [
            {'id': 'case-a', 'acceptable_actions': ['reuse-pinned-contract']},
            {'id': 'case-b', 'acceptable_actions': ['reuse-pinned-contract']},
        ],
        'evidence_sufficient': False, 'model_assistance_permitted': True,
        'alternatives': {'reuse': {
            'cash_units': 0, 'elapsed_ms': 50, 'user_interruptions': 0,
            'displaced_work_units': 0, 'residual_loss_units': 20,
        }},
    }


def test_build_portfolio_preview_binds_graph_task_replay_and_approved_routes():
    projection = replay(_events(), scope='scope-a')
    routes = [{'approved': True, 'route': {
        'id': 'loopback', 'catalog_id': 'test/model', 'model_revision': 'rev-1',
        'execution': {'harness': 'native', 'tool_protocol': 'openai'},
        'eligible': True, 'available': True, 'local': True,
    }}]
    preview = build_portfolio_preview(
        projection, _portfolio(), 'sdk:plan:T0', 'implementation', 'fixture-v1',
        {'objective': 'highest_quality', 'confidence': 'P95'}, routes,
        inquiry=_inquiry(), authorized_replay_scope='scope-a',
    )
    assert preview['portfolio']['snapshot_digest'] == 'graph-snapshot'
    assert preview['inquiry'] == _inquiry()
    assert preview['replay_scope'] == 'scope-a'
    assert preview['approved_routes'] == routes
    preview['replay']['attempts'].clear()
    preview['approved_routes'][0]['route']['id'] = 'changed'
    assert projection['attempts'] and routes[0]['route']['id'] == 'loopback'


def test_build_portfolio_preview_rejects_out_of_scope_blocked_and_bad_approval():
    projection = replay(_events(), scope='scope-a')
    route = {'approved': True, 'route': {'id': 'loopback'}}
    args = (projection, _portfolio(), 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [route])
    with pytest.raises(ValueError, match='outside the portfolio'):
        build_portfolio_preview(projection, _portfolio() | {'members': [{'id': 'other'}]}, *args[2:], inquiry=_inquiry(), authorized_replay_scope='scope-a')
    with pytest.raises(ValueError, match='readiness is not queue-candidate eligible'):
        build_portfolio_preview(projection, _portfolio() | {'tasks': [
            {'id': 'sdk:plan:T0', 'project': 'sdk', 'plan': 'plan', 'local_id': 'T0',
             'status': 'Open', 'readiness': 'blocked', 'blockers': ['dep']}
        ]}, *args[2:], inquiry=_inquiry(), authorized_replay_scope='scope-a')
    duplicate = _portfolio()['tasks'][0]
    duplicate_stale = duplicate | {'source_revision_state': 'stale'}
    with pytest.raises(ValueError, match='ambiguous'):
        build_portfolio_preview(
            projection, _portfolio() | {'tasks': [duplicate, duplicate_stale]}, *args[2:],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')
    for state in ('dirty', 'stale', 'unavailable', 'unpinned', 'partial', None):
        task = {'id': 'sdk:plan:T0', 'project': 'sdk', 'plan': 'plan', 'local_id': 'T0',
                'status': 'Open', 'readiness': 'unknown', 'blockers': []}
        if state is not None:
            task['source_revision_state'] = state
        with pytest.raises(ValueError, match='source revision is not current'):
            build_portfolio_preview(projection, _portfolio() | {'tasks': [task]}, *args[2:],
                                    inquiry=_inquiry(), authorized_replay_scope='scope-a')
    with pytest.raises(ValueError, match='caller-authorized scope'):
        build_portfolio_preview(replay(_events(), scope='foreign'), *args[1:], inquiry=_inquiry(), authorized_replay_scope='scope-a')
    with pytest.raises(ValueError, match='Boolean approved'):
        build_portfolio_preview(*args[:-1], [{'approved': 1, 'route': {'id': 'loopback'}}],
                                inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize(('status', 'error'), [
    ('unknown', 'status or readiness is unknown'),
    ('Done', 'terminal task'),
    ('completed (verified)', 'terminal task'),
    ('Doneish', 'queue-candidate eligible'),
    ('active · owner', 'active task'),
    ('in_progress', 'active task'),
    ('Running tests', 'active task'),
])
def test_build_portfolio_preview_refuses_unknown_terminal_and_malformed_status(status, error):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    graph['tasks'] = [graph['tasks'][0] | {'status': status}]
    with pytest.raises(ValueError, match=error):
        build_portfolio_preview(
            projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize(('ci', 'error'), [
    ({'state': 'unknown'}, None), ({'state': 'passed'}, None),
    ({'state': 'stale'}, 'CI state is not queue-candidate eligible'),
    ({'state': 'failed'}, 'failed CI task'), ({'state': 'running'}, 'CI state is unsupported'),
    ({}, None), (None, 'CI state is unsupported'),
])
def test_build_portfolio_preview_matches_rust_ci_eligibility(ci, error):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    if ci is None:
        graph['tasks'] = [graph['tasks'][0] | {'status': 'Open', 'ci': None}]
    else:
        graph['tasks'] = [graph['tasks'][0] | {'status': 'Open', 'ci': ci}]
    call = lambda: build_portfolio_preview(
        projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
        inquiry=_inquiry(), authorized_replay_scope='scope-a')
    if error:
        with pytest.raises(ValueError, match=error):
            call()
    else:
        assert call()['task_id'] == 'sdk:plan:T0'


def test_build_portfolio_preview_rejects_unsupported_readiness_states():
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    for readiness in ('verified_done', 'blocked', 'invented'):
        graph['tasks'] = [graph['tasks'][0] | {'status': 'Open', 'readiness': readiness}]
        with pytest.raises(ValueError, match='readiness is not queue-candidate eligible'):
            build_portfolio_preview(
                projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
                inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize(('field', 'value', 'error'), [
    ('readiness', None, 'readiness is not queue-candidate eligible'),
    ('readiness', [], 'readiness is not queue-candidate eligible'),
    ('blockers', 'none', 'blockers are malformed'),
    ('blockers', [None], 'blockers are malformed'),
    ('ci', [], 'CI state is unsupported'),
    ('ci', {'state': None}, 'CI state is unsupported'),
])
def test_build_portfolio_preview_refuses_malformed_task_metadata(field, value, error):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    graph['tasks'] = [graph['tasks'][0] | {field: value}]
    with pytest.raises(ValueError, match=error):
        build_portfolio_preview(
            projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize('parties', [
    [], ['other-party'], ['sdk-consumer', 'sdk-consumer'], [None, 'sdk-consumer'],
])
def test_build_portfolio_preview_requires_recipient_in_affected_parties(parties):
    projection = replay(_events(), scope='scope-a')
    inquiry = _inquiry() | {'affected_parties': parties}
    with pytest.raises(ValueError, match='recipient must be one of the affected parties'):
        build_portfolio_preview(
            projection, _portfolio(), 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=inquiry, authorized_replay_scope='scope-a')


def test_build_portfolio_preview_rejects_ambiguous_member_scope():
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio() | {'members': [{'id': 'sdk'}, {'id': 'sdk'}]}
    with pytest.raises(ValueError, match='member scope is invalid or ambiguous'):
        build_portfolio_preview(
            projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize('invalid_members', [
    [{'id': ''}],
    [{'id': 'sdk:alias'}],
    [{'id': 'sdk'}, {'id': 'sdk'}],
    [{'id': 3}],
])
def test_build_portfolio_preview_rejects_invalid_member_ids(invalid_members):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio() | {'members': invalid_members}
    with pytest.raises(ValueError, match='member scope is invalid or ambiguous'):
        build_portfolio_preview(
            projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')


@pytest.mark.parametrize(('field', 'value'), [
    ('plan', ' plan'), ('plan', 'plan '),
    ('local_id', ' T0'), ('local_id', 'T0 '),
    ('project', ' sdk'), ('project', 'sdk '),
])
def test_build_portfolio_preview_refuses_whitespace_aliased_task_identity(field, value):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    task = graph['tasks'][0] | {field: value}
    task['id'] = f"{task['project']}:{task['plan']}:{task['local_id']}"
    graph['tasks'] = [task]
    with pytest.raises(ValueError, match='qualified identity'):
        build_portfolio_preview(
            projection, graph, task['id'], 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')

@pytest.mark.parametrize('mutated_task', [
    {'plan': 'bad:plan'},
    {'local_id': 'bad:task'},
    {'project': 'other'},
])
def test_build_portfolio_preview_rejects_mismatched_qualified_task_fields(mutated_task):
    projection = replay(_events(), scope='scope-a')
    graph = _portfolio()
    graph['tasks'] = [graph['tasks'][0] | mutated_task]
    with pytest.raises(ValueError, match='qualified identity'):
        build_portfolio_preview(
            projection, graph, 'sdk:plan:T0', 'implementation', 'fixture-v1', {}, [],
            inquiry=_inquiry(), authorized_replay_scope='scope-a')




def test_portfolio_request_cli_emits_rust_preview_envelope(tmp_path, capsys):
    import json

    projection = replay(_events(), scope='scope-a')
    replay_path = tmp_path / 'replay.json'
    graph_path = tmp_path / 'graph.json'
    plan_path = tmp_path / 'plan.json'
    replay_path.write_text(json.dumps(projection))
    graph_path.write_text(json.dumps(_portfolio()))
    plan_path.write_text(json.dumps({
        'phase': 'implementation', 'rubric': 'fixture-v1',
        'policy': {'objective': 'highest_quality', 'confidence': 'P95'},
        'inquiry': _inquiry(),
        'routes': [{'approved': True, 'route': {
            'id': 'loopback', 'catalog_id': 'test/model', 'model_revision': 'rev-1',
            'execution': {'harness': 'native', 'tool_protocol': 'openai'},
            'eligible': True, 'available': True, 'local': True,
        }}],
    }))
    assert main([str(replay_path), str(plan_path), '--portfolio', str(graph_path),
                 '--task-id', 'sdk:plan:T0', '--authorized-replay-scope', 'scope-a']) is None
    emitted = json.loads(capsys.readouterr().out)
    assert emitted['schema'] == 'ozagia.portfolio-route-preview.v1'
    assert emitted['portfolio']['snapshot_digest'] == 'graph-snapshot'
    assert emitted['replay_scope'] == 'scope-a'
