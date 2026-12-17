from __future__ import annotations

from copy import deepcopy

import pytest

from ozagia.eval.route_evidence import SCHEMA, replay


def _event(kind, event_id, *, attempt='a1', data=None, task_revision='task-r1', scope='scope-a'):
    return {
        'schema': SCHEMA,
        'id': event_id,
        'kind': kind,
        'scope': scope,
        'task_revision': task_revision,
        'attempt': attempt,
        'phase': 'implementation',
        'route_id': 'loopback',
        'recorded_at': '2026-12-17T12:00:00Z',
        'data': data or {},
    }


def _events():
    route = {'id': 'loopback', 'catalog_id': 'test/model', 'model_revision': 'rev-1',
             'execution': {'harness': 'native', 'tool_protocol': 'openai'}}
    return [
        _event('decision', 'decision-1', data={
            'route': route, 'graph_snapshot': 'snapshot-1', 'policy': 'manual',
            'estimator': 'none', 'exclusions': [], 'predictions': {}, 'probability': None,
        }),
        _event('start', 'start-1', data={'workspace': 'workspace-1'}),
        _event('finish', 'finish-1', data={
            'status': 'completed', 'workspace': 'workspace-1', 'failure': None,
            'intervention': None, 'measurements': {}, 'evidence': [],
        }),
        _event('verdict', 'verdict-1', data={
            'result': 'accepted', 'workspace': 'workspace-1', 'evidence': ['review-sha256'],
            'rubric': 'fixture-v1', 'dimensions': {}, 'supersedes': None,
        }),
    ]


def test_replay_deduplicates_exact_event_and_joins_review_to_attempt():
    events = _events()
    projection = replay([*events, deepcopy(events[-1])], scope='scope-a')
    assert projection['events'] == 4
    assert projection['attempts'][0]['status'] == 'completed'
    assert projection['observations'] == [{
        'task_revision': 'task-r1', 'attempt': 'a1', 'phase': 'implementation',
        'route_id': 'loopback', 'result': 'accepted', 'workspace': 'workspace-1',
        'evidence': ['review-sha256'], 'rubric': 'fixture-v1', 'dimensions': {},
        'supersedes': None, 'event_id': 'verdict-1',
    }]


def test_replay_reopen_withdraws_observation_and_later_verdict_supersedes():
    events = _events()
    reopen = events[-1] | {
        'id': 'verdict-reopen',
        'data': events[-1]['data'] | {'result': 'reopened', 'dimensions': {}, 'supersedes': 'verdict-1'},
    }
    reopened = replay([*events, reopen], scope='scope-a')
    assert reopened['observations'] == []
    correction = reopen | {
        'id': 'verdict-correction',
        'data': reopen['data'] | {'result': 'rejected', 'supersedes': 'verdict-reopen'},
    }
    corrected = replay([*events, reopen, correction], scope='scope-a')
    assert [row['event_id'] for row in corrected['observations']] == ['verdict-correction']
    assert corrected['observations'][0]['result'] == 'rejected'


def test_replay_rejects_conflicting_ids_and_wrong_workspace_verdict():
    events = _events()
    conflicting = deepcopy(events[0])
    conflicting['data']['route']['model_revision'] = 'other'
    with pytest.raises(ValueError, match='conflicting route event id'):
        replay([*events, conflicting], scope='scope-a')

    events[-1]['data']['workspace'] = 'other-workspace'
    with pytest.raises(ValueError, match='invalid independent verdict'):
        replay(events, scope='scope-a')
