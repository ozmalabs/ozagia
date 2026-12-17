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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('replay', type=Path, help='Validated MR0 projection JSON')
    parser.add_argument('plan', type=Path, help='Authorized plan snapshot JSON')
    args = parser.parse_args(argv)
    try:
        request = build_request(json.loads(args.replay.read_text(encoding='utf-8')),
                                json.loads(args.plan.read_text(encoding='utf-8')))
        encoded = json.dumps(request, allow_nan=False, separators=(',', ':'))
        if len(encoded) + 1 > MAX_REQUEST_BYTES:
            raise ValueError('route request exceeds MR1 input limit (16 MiB)')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(encoded)


if __name__ == '__main__':
    main()
