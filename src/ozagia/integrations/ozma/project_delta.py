"""OzmaDelta projection of an approved native Ozagia project, rebuilt from its journal."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()


def definition(runner, detail):
    """Pin the work graph independently of mutable attempt state and quota counters."""
    policy = runner.policy
    if detail['intent']['revision_hash'] != runner.revision:
        raise ValueError('OzmaDelta intent revision changed.')
    work = {w['work_id']: w for w in detail['work']}
    selected = set(runner.tasks) | {policy['milestone']}
    nodes = {}
    requests = {}
    for key in sorted(selected):
        row = work[key]
        config = runner.tasks.get(key)
        if row['revision_hash'] != runner.revision or not set(row['depends_on']) <= selected:
            raise ValueError('OzmaDelta requires a closed graph of current work.')
        nodes[key] = {
            # The runner's completion gate also covers independent policy tasks.
            'parents': sorted(row['depends_on'] if config else runner.tasks),
            'duration': config['edit_seconds'] + config['verify_seconds'] if config else 0,
            'assignee': 'ozagia-runner',
            'capability': 'implementation' if config else 'milestone',
        }
        requests[key] = {
            'title': row['title'],
            'kind': row['kind'],
            'details': row['details'],
            'configuration': config,
        }
    return {
        'intent': runner.intent,
        'revision': runner.revision,
        'policy': policy['policy_id'],
        'requests': requests,
        'plan': {'title': detail['intent']['requested_outcome'], 'nodes': nodes},
    }


def _receipt(runner, attempt, evidence, parked):
    from ozagia.harness.project_runner import ACTOR, digest

    ident = attempt['attempt_id']
    if len(attempt['evidence_refs']) != 1:
        raise ValueError('Expected one native verification record.')
    record = evidence[attempt['evidence_refs'][0]]
    facts = json.loads(record['detail'])
    if (
        record['source'] != ACTOR
        or record['revision_hash'] != runner.revision
        or record['freshness'] != 'current'
        or attempt['revision_hash'] != runner.revision
        or record['refs'] != [ident, attempt['work_id']]
        or facts['policy'] != attempt['assignment_ref']
        or digest((runner.artifacts / (ident + '.log')).read_bytes()) != record['artifact_digest']
    ):
        raise ValueError('OzmaDelta evidence is stale or its artifact changed.')
    if 'inference_slots' in runner.policy:
        pin = parked[ident]
        runner.pin_check(pin, historical=True)
        if (
            record['method'] != 'parked-verification'
            or facts['job_id'] != ident
            or facts['status'] != 'passed'
            or pin['work_id'] != attempt['work_id']
            or any(
                facts[k] != pin[k] for k in ('candidate', 'delta', 'raw_pin', 'policy', 'verifier')
            )
        ):
            raise ValueError('Unverified split candidate.')
    elif (
        record['method'] != 'independent-test-exit'
        or facts['attempt_id'] != ident
        or facts['work_id'] != attempt['work_id']
        or facts['exit_code'] != 0
        or facts['passed'] is not True
        or facts['verifier'] != runner.policy['verify_sha256']
        or facts['policy'] != runner.policy['policy_id']
    ):
        raise ValueError('Unverified serial candidate.')
    return {
        'record': record['record_id'],
        'digest': record['artifact_digest'],
        'verifier': facts['verifier'],
        'policy': facts['policy'],
        'candidate': facts.get('candidate', facts.get('after')),
    }


def sync(runner):
    """Recheck native evidence on every synchronization, even for previously credited nodes."""
    try:
        return _sync(runner)
    except sqlite3.Error as exc:
        raise ValueError(f'OzmaDelta synchronization failed: {exc}') from exc


def _sync(runner):
    from ._delta.delta_changes import Changes
    from ._delta.delta_ledger import Ledger
    from ._delta.delta_projects import Projects
    from ._delta.delta_project import schedule
    from ._delta.delta_relations import anchor
    from ._delta.delta_intent import trace
    from ozagia.harness.project_runner import candidate

    runner.authorize()
    detail = runner.store.inspect(runner.intent)
    spec = definition(runner, detail)
    pin = fingerprint(spec)
    approval = runner.events('authorization')[-1]
    expected = approval.get('delta_definition')
    if expected is None:
        prior = [e for e in runner.events('delta-binding') if e['policy'] == spec['policy']]
        if prior:
            expected = prior[-1]['definition']
        else:
            runner.log('delta-binding', {'policy': spec['policy'], 'definition': pin})
            expected = pin
            detail = runner.store.inspect(runner.intent)
    if expected != pin or fingerprint(definition(runner, detail)) != pin:
        raise ValueError('OzmaDelta definition differs from the approved project.')
    runner.store.delta_head()
    order = schedule(spec['plan'])['order']
    work = {r['work_id']: r for r in detail['work']}
    evidence = {e['record_id']: e for e in detail['evidence']}
    parked = {p['attempt_id']: p for p in runner.events('parked')}
    completed = {}
    for key in order:
        if work[key]['state'] != 'completed':
            continue
        successes = [
            a for a in detail['attempts'] if a['work_id'] == key and a['outcome'] == 'succeeded'
        ]
        if (
            len(successes) != 1
            or not set(spec['plan']['nodes'][key]['parents']) <= completed.keys()
        ):
            raise ValueError('Unsubstantiated native completion.')
        attempt = successes[0]
        if key == runner.policy['milestone']:
            refs = sorted(v[1]['record'] for v in completed.values())
            if (
                sorted(attempt['evidence_refs']) != refs
                or attempt['revision_hash'] != runner.revision
                or attempt['assignment_ref'] != runner.policy['policy_id']
            ):
                raise ValueError('Milestone evidence mismatch.')
            receipt = {'verified_tasks': refs}
        else:
            receipt = _receipt(runner, attempt, evidence, parked)
        completed[key] = (attempt['attempt_id'], receipt)
    accepted = runner.accepted_candidate()
    ledger = Ledger(runner.store.directory / 'ozmadelta.sqlite3')
    scope = 'ozagia:' + pin

    def allow(actor, action, _scope, _key):
        return actor in {'ozagia-runner', 'ozagia-verifier'} and (
            action in {'read', 'reference'}
            or action
            in ({'create', 'realize', 'capability'} if actor == 'ozagia-runner' else {'verify'})
        )

    changes = Changes(ledger, scope, authorize=allow, admit=lambda a, k, t, old, v: old is None)
    trusted = set()
    projects = Projects(changes, verify=lambda request, a, e: (request['point'], a, e) in trusted)

    def ensure(key, kind, value):
        try:
            current = changes.read('ozagia-runner', key)
        except KeyError:
            return changes.create(
                'ozagia-runner', key, kind, value, policy=None if kind == 'policy' else '@rules'
            )
        if current['kind'] != kind or current['version'] != 1 or current['value'] != value:
            raise ValueError('OzmaDelta projection changed outside Ozagia.')
        return current['point']

    # Native work identifiers cannot start with @.
    ensure('@rules', 'policy', {'reviewers': ['ozagia-verifier'], 'quorum': 1})
    objective = ensure(
        '@objective',
        'objective',
        {'intent': runner.intent, 'revision': runner.revision, 'outcome': spec['plan']['title']},
    )
    pins = {}
    for key in order:
        pins[key] = ensure(
            key,
            'request',
            {
                'outcome': work[key]['title'],
                'contract': 'ozagia:' + fingerprint(spec['requests'][key]),
            },
        )
    resources = {key: changes.read('ozagia-runner', key) for key in [*order, '@objective']}
    for key in order:
        targets = list(spec['plan']['nodes'][key]['parents'])
        if key == runner.policy['milestone']:
            targets.append('@objective')
        for target in targets:
            ensure(
                '@link:' + fingerprint([key, target]),
                'relation',
                {
                    'kind': 'realizes' if target == '@objective' else 'requires',
                    'source': anchor(resources[key], ['outcome']),
                    'target': anchor(resources[target], ['outcome']),
                },
            )
    base = ensure('@project', 'project', {'plan': spec['plan'], 'pins': pins})
    prior = projects.view('ozagia-runner', '@project')['results']
    if not prior.keys() <= completed.keys():
        raise ValueError('Native completion was withdrawn; reconcile before dispatch.')
    attempts = {}
    with closing(sqlite3.connect(ledger.path)) as db:
        for row in detail['attempts']:
            if row['work_id'] in pins:
                event = db.execute(
                    'SELECT point FROM ozagia_events WHERE seq=? AND intent=?',
                    (row['last_seq'], runner.intent),
                ).fetchone()
                if not event:
                    raise ValueError('Missing OzmaDelta attempt history.')
                facts = {
                    k: row[k]
                    for k in (
                        'attempt_id',
                        'work_id',
                        'state',
                        'outcome',
                        'lease_generation',
                        'assignment_ref',
                        'started_at',
                        'finished_at',
                        'quota_reservation_id',
                    )
                }
                attempts[row['attempt_id']] = ledger.append(
                    scope,
                    'ozagia-attempt/1',
                    facts,
                    parents=[base, objective, pins[row['work_id']], event[0]],
                )
    for key, (ident, receipt) in completed.items():
        if key in prior:
            continue
        attempt = projects.realize('ozagia-runner', '@project', base, key, attempts[ident])
        proof = ledger.append(scope, 'ozagia-verification/1', receipt, parents=[attempt])
        trusted.add((pins[key], attempt, proof))
        projects.satisfy('ozagia-verifier', '@project', base, key, attempt, proof)
    view = projects.view('ozagia-runner', '@project')
    ready = [k for k in view['schedule']['ready'] if work[k]['state'] == 'queued']
    return {
        'definition': pin,
        'baseline': base,
        'scope': scope,
        'cursor': detail['cursor'],
        'ready': ready,
        'states': {k: work[k]['state'] for k in order},
        'attempts': attempts,
        'results': view['results'],
        'schedule': view['schedule'],
        'trace': trace(changes, 'ozagia-runner', runner.policy['milestone']),
        'workspace_matches': candidate(runner.store.root) == accepted,
    }
