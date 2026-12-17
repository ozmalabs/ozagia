"""Join a validated MR0 replay and an authorized plan snapshot for offline MR1."""
from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from ozagia.eval.route_evidence import SCHEMA as REPLAY_SCHEMA

SCHEMA = 'ozagia.route-request.v1'
PLAN_FIELDS = frozenset({'snapshot', 'scope', 'phase', 'rubric', 'policy', 'routes'})
MAX_REQUEST_BYTES = 16 * 1024 * 1024


def build_request(replay: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Build a detached request; authorization and replay validation are caller preconditions.

    The plan supplies MR1 policy and candidate facts in Rust request format.
    Historical measurements do not supply current availability or pricing.
    """
    if not isinstance(plan, dict) or plan.keys() != PLAN_FIELDS:
        raise ValueError('plan must supply snapshot, scope, phase, rubric, policy and routes')
    for key in ('snapshot', 'scope', 'phase', 'rubric'):
        if not isinstance(plan[key], str) or not plan[key].strip():
            raise ValueError(f'plan {key} must be a nonempty string')
    if not isinstance(plan['policy'], dict) or not isinstance(plan['routes'], list):
        raise ValueError('plan policy must be an object and routes must be an array')
    if (not isinstance(replay, dict) or replay.get('schema') != REPLAY_SCHEMA
            or not isinstance(replay.get('attempts'), list)
            or not isinstance(replay.get('observations'), list)):
        raise ValueError('expected the validated MR0 replay projection, not raw events')
    if plan['scope'] != replay.get('scope'):
        raise ValueError('plan scope does not match replay scope')
    return deepcopy({'schema': SCHEMA, **plan, 'replay': replay})


def build_portfolio_preview(replay: dict[str, Any], portfolio: dict[str, Any], task_id: str,
                            phase: str, rubric: str, policy: dict[str, Any],
                            routes: list[dict[str, Any]], *, inquiry: dict[str, Any],
                            authorized_replay_scope: str, risk_tier: str | None = None) -> dict[str, Any]:
    """Bind a validated replay and caller-approved routes to one portfolio task snapshot."""
    if not isinstance(portfolio, dict) or portfolio.get('schema') != 'ozagia.portfolio.v1':
        raise ValueError('expected an authorized ozagia.portfolio.v1 snapshot')
    digest = portfolio.get('snapshot_digest')
    members, tasks = portfolio.get('members'), portfolio.get('tasks')
    if not isinstance(digest, str) or not digest or not isinstance(members, list) or not isinstance(tasks, list):
        raise ValueError('portfolio snapshot is missing its digest, members or tasks')
    if (not isinstance(authorized_replay_scope, str) or not authorized_replay_scope.strip()
            or not isinstance(replay, dict) or replay.get('scope') != authorized_replay_scope):
        raise ValueError('replay scope does not match caller-authorized scope')
    matching = [row for row in tasks if isinstance(row, dict) and row.get('id') == task_id]
    if not matching:
        raise ValueError('task is not present in the portfolio snapshot')
    if len(matching) != 1:
        raise ValueError('task ID is ambiguous in the portfolio snapshot')
    task = matching[0]
    project, plan, local_id = task.get('project'), task.get('plan'), task.get('local_id')
    if (not all(isinstance(value, str) and value.strip() == value and ':' not in value
                for value in (project, plan, local_id))
            or task_id != f'{project}:{plan}:{local_id}'):
        raise ValueError('task qualified identity does not match portfolio fields')
    member_ids = [member.get('id') for member in members if isinstance(member, dict)]
    if (len(member_ids) != len(members)
            or any(not isinstance(member_id, str) or not member_id.strip()
                   or ':' in member_id for member_id in member_ids)
            or len(set(member_ids)) != len(member_ids)):
        raise ValueError('portfolio member scope is invalid or ambiguous')
    if project not in member_ids:
        raise ValueError('task is outside the portfolio member scope')
    status = task.get('status')
    if not isinstance(status, str) or not status.strip() or status.strip().casefold() == 'unknown':
        raise ValueError('task status or readiness is unknown')
    normalized_status = status.strip().casefold()
    terminal = ('done', 'complete', 'completed', 'cancelled', 'canceled', 'failed',
                'rejected', 'abandoned', 'skipped', 'superseded')
    active_status = normalized_status.split('·', 1)[0].replace('-', ' ').replace('_', ' ')
    active_status = ' '.join(active_status.split())
    if any(active_status == value or
           (active_status.startswith(value) and len(active_status) > len(value)
            and not active_status[len(value)].isalnum())
           for value in ('active', 'claimed', 'in progress', 'running', 'started', 'implemented')):
        raise ValueError('active task cannot produce a routing preview')
    terminal_match = next((value for value in sorted(terminal, key=len, reverse=True)
                           if normalized_status.startswith(value)), None)
    if terminal_match is not None:
        if normalized_status == terminal_match or (
                normalized_status[len(terminal_match)].isspace()
                or normalized_status[len(terminal_match)] in '·:/(['):
            raise ValueError('terminal task cannot produce a routing preview')
        raise ValueError('task readiness is not queue-candidate eligible')
    readiness = task.get('readiness')
    blockers = task.get('blockers', [])
    if not isinstance(readiness, str) or readiness not in {'unknown', 'unblocked_unknown'}:
        raise ValueError('task readiness is not queue-candidate eligible')
    if not isinstance(blockers, list) or any(not isinstance(blocker, str) for blocker in blockers):
        raise ValueError('task blockers are malformed')
    if blockers:
        raise ValueError('task readiness is not queue-candidate eligible')
    if task.get('source_revision_state') != 'current':
        raise ValueError('task source revision is not current')
    ci = task.get('ci', {})
    if not isinstance(ci, dict):
        raise ValueError('task CI state is unsupported')
    ci_state = ci.get('state', 'unknown')
    if not isinstance(ci_state, str) or ci_state not in {'unknown', 'passed', 'stale', 'failed'}:
        raise ValueError('task CI state is unsupported')
    if ci_state == 'stale':
        raise ValueError('task CI state is not queue-candidate eligible')
    if ci_state == 'failed':
        raise ValueError('failed CI task cannot produce a routing preview')
    if not isinstance(phase, str) or not phase.strip() or not isinstance(rubric, str) or not rubric.strip():
        raise ValueError('phase and rubric must be nonempty strings')
    if not isinstance(policy, dict) or not isinstance(routes, list):
        raise ValueError('policy must be an object and routes must be an array')
    if not isinstance(inquiry, dict):
        raise ValueError('inquiry must be an object')
    recipient = inquiry.get('recipient')
    parties = inquiry.get('affected_parties')
    normalized_parties = ([party.strip() for party in parties]
                          if isinstance(parties, list)
                          and all(isinstance(party, str) and party.strip() for party in parties)
                          else [])
    if (not isinstance(recipient, dict) or not isinstance(recipient.get('id'), str)
            or not recipient['id'].strip() or not normalized_parties
            or len(set(normalized_parties)) != len(normalized_parties)
            or recipient['id'].strip() not in normalized_parties):
        raise ValueError('inquiry recipient must be one of the affected parties')
    if any(not isinstance(candidate, dict) or set(candidate) != {'approved', 'route'}
           or type(candidate['approved']) is not bool or not isinstance(candidate['route'], dict)
           for candidate in routes):
        raise ValueError('route candidates require Boolean approved and route object fields')
    plan = {'snapshot': digest, 'scope': replay.get('scope') if isinstance(replay, dict) else None,
            'phase': phase, 'rubric': rubric, 'policy': policy,
            'routes': [candidate['route'] for candidate in routes]}
    build_request(replay, plan)
    preview = {
        'schema': 'ozagia.portfolio-route-preview.v1', 'portfolio': deepcopy(portfolio),
        'task_id': task_id, 'phase': phase, 'rubric': rubric,
        'replay_scope': authorized_replay_scope, 'policy': deepcopy(policy),
        'inquiry': deepcopy(inquiry),
        'approved_routes': [{'approved': candidate['approved'],
                             'route': deepcopy(candidate['route'])} for candidate in routes],
        'replay': deepcopy(replay),
    }
    if risk_tier is not None:
        preview['risk_tier'] = risk_tier
    encoded = json.dumps(preview, allow_nan=False, separators=(',', ':'))
    if len(encoded) + 1 > MAX_REQUEST_BYTES:
        raise ValueError('route preview exceeds input limit (16 MiB)')
    return preview


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('replay', type=Path, help='Validated MR0 projection JSON')
    parser.add_argument('plan', type=Path, help='MR1 policy and route candidates JSON')
    parser.add_argument('--portfolio', type=Path, help='Authorized ozagia.portfolio.v1 snapshot JSON')
    parser.add_argument('--task-id', help='Qualified task ID required with --portfolio')
    parser.add_argument('--authorized-replay-scope', help='Caller-approved MR0 scope required with --portfolio')
    parser.add_argument('--risk-tier', choices=('routine', 'elevated', 'critical'))
    args = parser.parse_args(argv)
    try:
        replay = json.loads(args.replay.read_text(encoding='utf-8'))
        plan = json.loads(args.plan.read_text(encoding='utf-8'))
        if args.portfolio is None:
            if args.task_id or args.authorized_replay_scope or args.risk_tier:
                raise ValueError('--task-id, --authorized-replay-scope and --risk-tier require --portfolio')
            request = build_request(replay, plan)
        else:
            if not args.task_id or not args.authorized_replay_scope:
                raise ValueError('--portfolio requires --task-id and --authorized-replay-scope')
            if not isinstance(plan, dict) or set(plan) != {'phase', 'rubric', 'policy', 'routes', 'inquiry'}:
                raise ValueError('portfolio plan must supply phase, rubric, policy, routes and inquiry')
            request = build_portfolio_preview(
                replay, json.loads(args.portfolio.read_text(encoding='utf-8')), args.task_id,
                plan['phase'], plan['rubric'], plan['policy'], plan['routes'],
                inquiry=plan['inquiry'], authorized_replay_scope=args.authorized_replay_scope,
                risk_tier=args.risk_tier,
            )
        encoded = json.dumps(request, allow_nan=False, separators=(',', ':'))
        if len(encoded) + 1 > MAX_REQUEST_BYTES:
            raise ValueError('route request exceeds MR1 input limit (16 MiB)')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(encoded)


if __name__ == '__main__':
    main()
