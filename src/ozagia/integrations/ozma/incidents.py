"""OzmaDelta incidents for local workers and approved project attempts."""
import json
import re
import sqlite3
import time
from contextlib import closing
from hashlib import sha256

from ._delta.delta_lease import Leases
from ._delta import delta_events
from ._delta.delta_ledger import Ledger
from ._delta.delta_operations import Operations
from ._delta.infrastructure import DeploymentPolicy, Infrastructure


def _operations(directory, scope, authorize, *, clock=None):
    path = directory / 'incidents.sqlite3'
    policy = DeploymentPolicy('ozagia-requeue/1', authorize, lambda plan, actual: actual == plan['desired'])
    journal = Infrastructure(path, scope, policy=policy)
    return Operations(Ledger(path), Leases(path), journal, obligation='verified-work/1',
                      grace_ns=0, max_age_ns=86_400_000_000_000, clock=clock or time.time_ns)


def worker_failure(directory, worker, reason):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    ops = _operations(directory, 'worker:' + worker, lambda *_: False)
    return ops.observe({'worker': worker, 'reason': reason}, satisfied=False)


def signed_failure(directory, point, *, signer, private_key):
    """Export only a selected failure notification with a host-supplied signing key."""
    cursor = None
    ledger = Ledger(directory / 'incidents.sqlite3')
    while records := ledger.feed(after=cursor):
        for row in records:
            cursor = row['point']
            if cursor == point and row['kind'] == delta_events.FAILURE_KIND:
                return delta_events.envelope(row, signer=signer, private_key=private_key)
    raise ValueError('Unknown failure notification.')


def _scope(runner, attempt):
    return 'attempt:' + ':'.join((runner.intent, runner.revision, attempt['assignment_ref'],
                                 attempt['work_id'], attempt['attempt_id']))


def project_failures(runner, detail, completed):
    """Replay terminal failures. Only a later independently checked receipt clears one."""
    reports = {}
    for attempt in detail['attempts']:
        key = attempt['work_id']
        if (key not in runner.tasks or attempt['revision_hash'] != runner.revision or attempt['outcome'] != 'failed'
                or (attempt['assignment_ref'] != runner.policy['policy_id'] and not (
                    'inference_slots' in runner.policy and runner.compatible_policy(attempt['assignment_ref'])))):
            continue
        aid = attempt['attempt_id']
        ops = _operations(runner.store.directory, _scope(runner, attempt), lambda *_: False)
        facts = {'attempt': aid, 'work': key, 'evidence': attempt['evidence_refs'],
                 'reason': 'not-accepted' if attempt['evidence_refs'] else 'reconcile-effects'}
        try:
            current = ops.status()
        except ValueError as exc:
            if str(exc) != 'no observations':
                raise
            # Catch-up must never turn an old failure into a fresh retry permit.
            initial = _operations(runner.store.directory, ops.scope, lambda *_: False,
                                  clock=lambda: attempt['finished_at'] * 1_000_000)
            initial.observe(facts, satisfied=False)
            current = ops.status()
        if key in completed and current['facts'] == facts:
            ident, receipt = completed[key]
            success = next(a for a in detail['attempts'] if a['attempt_id'] == ident)
            if success['last_seq'] > attempt['last_seq'] and success['assignment_ref'] == attempt['assignment_ref']:
                current = ops.status(at=ops.observe({'attempt': ident, 'receipt': receipt['record']}, satisfied=True))
        history = ops.journal.history()
        if history['changes']:
            ops.project()
        last = history['native']['events'][-1] if history['changes'] else {}
        with closing(sqlite3.connect(ops.ledger.path)) as db:
            notices = [row[0] for row in db.execute(
                'SELECT point FROM delta_ledger WHERE scope=? AND kind=? ORDER BY seq',
                (ops.scope, delta_events.FAILURE_KIND))]
        reports[aid] = {'point': current['point'], 'status': current['status'], 'facts': current['facts'],
                        'requeue': last.get('kind'), 'verified': last.get('verified'),
                        'notifications': notices}
    return reports


def reconcile(runner, aid):
    """Operator read-back under the controller lock, after the old executor stopped."""
    runner.authorize()
    detail = runner.store.inspect(runner.intent)
    attempt = next((a for a in detail['attempts'] if a['attempt_id'] == aid), None)
    if (not attempt or 'inference_slots' not in runner.policy or not runner.compatible_policy(attempt['assignment_ref'])
            or attempt['revision_hash'] != runner.revision or attempt['outcome'] != 'failed'
            or attempt['work_id'] not in runner.tasks):
        raise ValueError('Expected a failed attempt under this policy.')
    key = attempt['work_id']

    def authorize(operation, actor, plan):
        return (operation == 'recover' and actor == 'local-operator' and plan['before'] == {key: 'failed'}
                and plan['desired'] == {key: 'queued'})

    ops = _operations(runner.store.directory, _scope(runner, attempt), authorize)
    history = ops.journal.history()
    if not history['changes']:
        raise ValueError('No requeue history.')
    last = history['native']['events'][-1]
    started = last.get('attempt', next(reversed(history['changes'])))
    receipt = ops.journal.reconcile_interrupted(
        started, lambda: {key: runner.store.materialize().work[key].state}, actor='local-operator')
    ops.project()
    return receipt


def requeue(runner, attempt, entry, incident, check):
    """Fence just the existing reserved-exit retry, never a checkout write or model dispatch."""
    aid, key = attempt['attempt_id'], attempt['work_id']
    point = incident['point']
    if incident['status'] != 'violated' or incident['facts']['attempt'] != aid:
        raise ValueError('Repair requires a current failure.')
    artifact = json.dumps({'attempt': aid, 'work': key, 'policy': runner.policy['policy_id'],
                           'evidence': entry['record_id'], 'digest': entry['artifact_digest'],
                           'configuration': runner.tasks[key]}, sort_keys=True).encode()
    desired = {key: 'queued'}
    actor = 'ozagia-runner'
    reviewer = 'reserved-exit-policy:' + runner.policy['policy_id']

    def authorize(operation, principal, plan):
        return ((operation, principal) in {('approve', reviewer), ('apply', actor)}
                and plan['source'] == 'incident:' + point and plan['desired'] == desired
                and plan['before'] == {key: 'failed'} and plan['artifact'] == sha256(artifact).hexdigest())

    def observe():
        return {key: runner.store.materialize().work[key].state}

    ops = _operations(runner.store.directory, _scope(runner, attempt), authorize)
    lease = ops.leases.acquire(ops.scope, actor, 60_000_000_000)
    try:
        check()
        head = runner.policy['baseline']['head']
        if re.fullmatch('[0-9a-f]{40}', head):
            delta_events.record_failure(ops.ledger, ops.scope, project=runner.intent, head=head,
                                        signal=key, exit_code=runner.policy['repair_exit_code'], parents=[point])
        history = ops.journal.history()
        events = history['native']['events']
        if not events:
            plan = ops.propose(point, artifact, desired, observe)
        elif events[-1]['kind'] == 'plan':
            plan = next(reversed(history['changes']))
        elif events[-1]['kind'] == 'approved':
            plan = None
        else:
            raise ValueError('Reconcile prior requeue effects before retrying.')
        approval = (ops.journal.approve(plan, reviewer=reviewer) if plan else next(reversed(history['changes'])))

        def execute(_artifact, fence):
            check()
            ops.leases.check(lease)
            runner.store.retry_work(runner.intent, key, reason=f'Verified failure {point}; fence {fence}',
                                    idempotency_key='auto-repair:' + aid)
            return 0

        result = ops.repair(point, approval, artifact, lease=lease, actor=actor, execute=execute, observe=observe)
        if result['verified'] is not True:
            raise ValueError('Requeue was not confirmed; reconcile before dispatch.')
    finally:
        ops.leases.release(lease)
