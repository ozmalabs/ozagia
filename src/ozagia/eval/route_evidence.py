"""MR0: replay scoped, offline route observations without dispatching a model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ozagia.core.model_graph import ModelNode

SCHEMA = 'ozagia.route-evidence.v1'
FIELDS = {
    'decision': {'route', 'graph_snapshot', 'policy', 'estimator', 'exclusions', 'predictions', 'probability'},
    'start': {'workspace'},
    'finish': {'status', 'workspace', 'failure', 'intervention', 'measurements', 'evidence'},
    'verdict': {'result', 'workspace', 'evidence', 'rubric', 'dimensions', 'supersedes'},
}


def route_profile(node: ModelNode, *, deployment: str, model_revision: str | None, harness: str,
                  tool_protocol: str, context_strategy: str) -> dict[str, Any]:
    """Project allowlisted model-graph fields, without endpoint URLs or free-text notes."""
    return {
        'id': deployment, 'catalog_id': node.id, 'provider': node.provider, 'model': node.model,
        'model_revision': model_revision,
        'execution': {'harness': harness, 'tool_protocol': tool_protocol,
                      'context_strategy': context_strategy, 'quantization': None, 'reasoning_budget': None},
        'profile': {'family': node.family, 'variant': node.variant, 'source': node.profile_source},
        'availability': {'local': node.local, 'context': node.context, 'tool_formats': list(node.tool_formats),
                         'capabilities': list(node.capabilities), 'modalities_in': list(node.modalities_in),
                         'modalities_out': list(node.modalities_out), 'catalog_status': node.status,
                         'account': None, 'quota_pool': None},
        'economics': {'catalog_input_cost': node.input_cost, 'catalog_output_cost': node.output_cost},
    }


def replay(events, *, scope: str) -> dict[str, Any]:
    """Project an authorized scope in append order; a started attempt with no finish is uncertain."""
    seen = {}
    attempts = {}
    for event in events:
        if event['scope'] != scope:
            continue
        event_id = event['id']
        if event_id in seen:
            if seen[event_id] != event:
                raise ValueError(f'conflicting route event id: {event_id}')
            continue
        kind = event['kind']
        data = event['data']
        if event['schema'] != SCHEMA or kind not in FIELDS or set(data) != FIELDS[kind]:
            raise ValueError(f'unsupported route event: {event_id}')
        seen[event_id] = event
        key = tuple(event[field] for field in ('task_revision', 'attempt', 'phase', 'route_id'))
        if kind == 'decision':
            if key in attempts or data['route']['id'] != key[-1]:
                raise ValueError(f'invalid route decision: {event_id}')
            attempts[key] = {field: event[field] for field in ('task_revision', 'attempt', 'phase', 'route_id')}
        if key not in attempts:
            raise ValueError(f'route event has no decision: {event_id}')
        attempt = attempts[key]
        if kind == 'verdict':
            previous = attempt.get('verdict', {}).get('id')
            finish = attempt.get('finish', {}).get('data')
            if (not finish or finish['status'] != 'completed' or not finish['workspace']
                    or data['workspace'] != finish['workspace'] or not data['evidence']
                    or not data['rubric'] or data['supersedes'] != previous
                    or data['result'] not in {'accepted', 'rejected', 'reopened'}
                    or type(data['dimensions']) is not dict
                    or any(type(value) is not bool for value in data['dimensions'].values())
                    or (data['result'] == 'reopened' and data['dimensions'])):
                raise ValueError(f'invalid independent verdict: {event_id}')
        elif kind in attempt or (kind == 'finish' and ('start' not in attempt or data['status'] not in {
                'completed', 'interrupted', 'cancelled', 'provider_outage', 'runner_failure'})):
            raise ValueError(f'invalid route transition: {event_id}')
        attempt[kind] = {'id': event_id, 'recorded_at': event['recorded_at'], 'data': data}

    observations = []
    rows = list(attempts.values())
    for attempt in rows:
        attempt['status'] = attempt.get('finish', {}).get('data', {}).get(
            'status', 'uncertain' if 'start' in attempt else 'decided')
        verdict = attempt.get('verdict')
        if verdict and verdict['data']['result'] != 'reopened':
            observations.append({key: attempt[key] for key in ('task_revision', 'attempt', 'phase', 'route_id')}
                                | verdict['data'] | {'event_id': verdict['id']})
    return {'schema': SCHEMA, 'scope': scope, 'events': len(seen), 'attempts': rows, 'observations': observations}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('events', type=Path)
    parser.add_argument('--scope', required=True, help='Scope already authorized by the caller')
    args = parser.parse_args(argv)
    with args.events.open(encoding='utf-8') as source:
        print(json.dumps(replay((json.loads(line) for line in source if line.strip()), scope=args.scope), indent=2))


if __name__ == '__main__':
    main()
