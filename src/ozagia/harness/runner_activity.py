"""Bounded, read-only browser projection of runner and Outcomes activity."""
import json
import os
from pathlib import Path

from ozagia.core.outcomes import state as outcomes
from ozagia.core.outcomes.quota import MAX_SNAPSHOT_AGE_MS
from ozagia.core.outcomes.records import INTENT_REVISED
from ozagia.harness import parked_verifier

RUN_LIMIT = 12
ATTEMPT_LIMIT = 48
WORK_LIMIT = 48
_ACTOR = 'local-project-runner'


def _controller(directory):
    try:
        info = (directory / 'project-runner.lock').stat()
    except FileNotFoundError:
        return 'not attached'
    except OSError:
        return 'unknown'
    # Observing via a competing flock can cause a real controller's nonblocking
    # startup to fail. Query Linux's kernel lock snapshot without taking a lock.
    try:
        for line in Path('/proc/locks').read_text().splitlines():
            fields = line.split()
            if fields[1:4] != ['FLOCK', 'ADVISORY', 'WRITE']:
                continue
            major, minor, inode = fields[5].split(':')
            if (int(major, 16), int(minor, 16), int(inode)) == (
                    os.major(info.st_dev), os.minor(info.st_dev), info.st_ino):
                return 'lock held'
    except (OSError, ValueError):
        return 'unknown'
    return 'not attached'


def _admission_window(state, attempts, auth, policy, intent, approved_tasks):
    """Only report a hard window directly linked to this approval's work."""
    if not policy.get('policy') or not approved_tasks:
        return None
    latest = None
    for attempt in attempts:
        if attempt.work_id not in approved_tasks:
            continue
        reservation = state.quota_reservations.get(attempt.quota_reservation_id)
        if (not reservation or reservation.seq <= auth.seq or reservation.actor != _ACTOR
                or attempt.assignment_ref != policy['policy'] or reservation.intent_id != auth.intent_id
                or reservation.payload['work_id'] != attempt.work_id
                or reservation.payload['revision_hash'] != intent.revision_hash
                or reservation.payload['unit'] != 'runner-seconds'):
            continue
        if latest is None or reservation.seq > latest.seq:
            latest = reservation
    if latest:
        windows = latest.payload['windows']
        if (len(windows) == 1 and windows[0]['mode'] == 'hard'
                and windows[0]['window_id'] in latest.payload['required_window_ids']):
            window = windows[0]
            return {'starts_at_ms': window['starts_at_ms'], 'ends_at_ms': window['ends_at_ms'],
                    'observed_at_ms': window['observed_at_ms'],
                    'fresh_until_ms': window['observed_at_ms'] + MAX_SNAPSHOT_AGE_MS}
    return None


def _in_project(state, item, project_id, projects):
    # A new link to the same project does not restore the original binding.
    if item.project_link_id is not None:
        link = state.project_links.get(item.project_link_id)
        return (link is not None and link.intent_id == item.intent_id
                and link.payload['project_id'] == item.project_ref == project_id)
    return item.project_ref == project_id or (item.project_ref is None and len(projects) <= 1)


def _work_rows(state, intent, work, approved, claimed, project_id, projects):
    """Describe prerequisites from this snapshot only; never perform admission."""
    rows = []
    for item in work[:WORK_LIMIT]:
        pending = outcomes._unresolved_work_prerequisites(state, item)
        # Keep dependency titles within the existing projection. Typed workflow
        # parents not listed on this work item get a generic reason instead.
        titles = [state.work[dep].title for dep in item.depends_on if dep in pending]
        if approved is None:
            reason = 'unknown'
        elif item.work_id not in approved:
            reason = 'milestone'
        elif not _in_project(state, item, project_id, projects):
            reason = 'scope'
        elif item.revision_hash != intent.revision_hash:
            reason = 'revision'
        elif item.work_id in claimed:
            reason = 'claimed'
        elif item.state != 'queued':
            reason = 'state'
        elif (item.workflow_node or {}).get('node_type') in {'branch', 'consultation'}:
            reason = 'decision'
        elif not outcomes._workflow_branch_prerequisites_satisfied(state, item):
            reason = 'branch'
        elif pending:
            reason = 'dependencies'
        else:
            reason = 'clear'
        rows.append({'work_id': item.work_id, 'title': item.title, 'state': item.state,
                     'blocked_by': titles, 'prerequisites': reason})
    return rows


def _shown_attempts(attempts, work):
    if len(attempts) <= ATTEMPT_LIMIT:
        return attempts
    # Keep unfinished attempts and the latest result first. A visible blocker
    # and the attempt that closed it share a journal sequence, unlike retries
    # or a manual work transition. Preserve recency within the selected rows.
    blockers = {(w.work_id, w.last_seq) for w in work[:WORK_LIMIT]
                if w.state in {'failed', 'cancelled', 'waiting', 'stale'}}
    latest = next((a for a in attempts if a.state == 'terminal'), None)

    def priority(a):
        if a.state != 'terminal':
            return 0
        if a is latest:
            return 1
        return 2 if (a.work_id, a.last_seq) in blockers else 3

    shown = {a.attempt_id for a in sorted(attempts, key=priority)[:ATTEMPT_LIMIT]}
    return [a for a in attempts if a.attempt_id in shown]


def runner_activity(store, project_id, *, observe_controller=True):
    state = store.materialize()
    approvals, controls, statuses, parked, dispatched = {}, {}, {}, {}, {}
    revision_seq = {}
    for record in state.records:
        if record.event == INTENT_REVISED:
            revision_seq[record.intent_id] = record.seq
        if record.actor != _ACTOR:
            continue
        data = record.payload.get('data', {})
        kind = record.payload.get('kind')
        key = record.intent_id
        if kind == 'project.runner.authorization':
            if isinstance(data, dict):
                approvals[key] = record, data
            continue
        if not isinstance(data, dict):
            continue
        if kind == 'project.runner.control' and data.get('action') in {'pause', 'resume'}:
            controls[key] = record, data
        elif kind == 'project.runner.status':
            statuses[key] = record, data
        elif kind == 'project.runner.parked':
            parked[key, data.get('attempt_id')] = data
        elif kind == 'project.runner.verifier-dispatch':
            dispatched[key, data.get('attempt_id')] = data.get('candidate')

    controller = _controller(store.directory) if observe_controller else 'not observable from this server'
    linked_projects = {}
    for link in state.project_links.values():
        linked_projects.setdefault(link.intent_id, set()).add(link.payload['project_id'])
    runs = []
    eligible = [(key, auth, policy) for key, (auth, policy) in approvals.items()
                if key not in linked_projects or project_id in linked_projects[key]]
    eligible.sort(key=lambda row: row[1].seq, reverse=True)
    for key, auth, policy in eligible[:RUN_LIMIT]:
        intent = state.intent(key)
        all_attempts = list(state.attempts_for(key))
        claimed = {a.work_id for a in all_attempts if a.state in {'queued', 'running'}}
        attempts = [a for a in all_attempts if a.worker_ref == _ACTOR]
        attempts.sort(key=lambda a: (a.state == 'running', a.last_seq), reverse=True)
        configured = policy.get('tasks')
        # The milestone belongs in the work display, but cannot establish
        # admission scope. Require every task ID to resolve in this intent.
        approved_tasks = None
        if isinstance(configured, list) and all(
                isinstance(task, str) and task in state.work and state.work[task].intent_id == key
                for task in configured):
            approved_tasks = set(configured)
        tasks = ({value for value in [*configured, policy.get('milestone')] if isinstance(value, str)}
                 if isinstance(configured, list) else None)
        work = [w for w in state.work_for(key) if tasks is None or w.work_id in tasks]
        if len(work) > WORK_LIMIT:
            work.sort(key=lambda item: item.state not in {'failed', 'cancelled', 'waiting', 'stale'})
        split = policy.get('split') or any((key, a.attempt_id) in parked for a in attempts)
        control, control_data = controls.get(key, (auth, {}))
        status, status_data = statuses.get(key, (auth, {}))
        # The run title follows the latest objective. Older status records
        # cannot describe it, even when the previous work remains complete.
        status_current = status.seq > max(control.seq, auth.seq, revision_seq.get(key, 0))
        rows = []
        for a in _shown_attempts(attempts, work):
            marker = (key, a.attempt_id)
            pin = parked.get(marker)
            latest = max((state.evidence[ref] for ref in a.evidence_refs if ref in state.evidence
                          and state.evidence[ref].payload.get('method') == 'parked-verification'
                          and state.evidence[ref].payload.get('source') == _ACTOR),
                         key=lambda record: record.seq, default=None)
            try:
                timing = json.loads(latest.payload['detail']) if latest else {}
            except (ValueError, TypeError, KeyError):
                timing = {}
            if not isinstance(timing, dict):
                timing = {}
            phase = a.outcome or a.state
            if a.state == 'running':
                if pin is None:
                    phase = ('inference / preparation' if split else 'running (phase unreported)')
                elif marker not in dispatched:
                    phase = 'queued for verification'
                elif dispatched[marker] != pin.get('candidate'):
                    phase = 'verifier candidate mismatch; needs review'
                else:
                    receipt = parked_verifier.inspect(store.directory / 'split-verifiers', a.attempt_id,
                                                      read_only=True)
                    # The supervisor can be interrupted after publishing a claim
                    # or a start marker. Neither record establishes liveness.
                    if receipt is None:
                        phase = 'verifier claim unavailable'
                    elif receipt['status'] == 'running':
                        phase = ('verifier claimed; start unconfirmed' if receipt.get('started_ms') is None
                                 else 'verifier started; result pending')
                    else:
                        phase = {'passed': 'pass awaiting reconciliation', 'failed': 'failure awaiting reconciliation',
                                 'unknown': 'verifier result unknown'}[receipt['status']]
                if a.revision_hash != intent.revision_hash:
                    phase = 'prior revision: ' + phase
            elif (pin is not None and latest and a.outcome == 'succeeded'
                  and timing.get('job_id') == a.attempt_id and timing.get('status') == 'passed'):
                phase = 'verified'
            rows.append({'attempt_id': a.attempt_id, 'work_id': a.work_id,
                         'title': state.work[a.work_id].title, 'generation': a.lease_generation,
                         'phase': phase, 'started_at': a.started_at, 'finished_at': a.finished_at,
                         'detail': a.detail, 'timing': {field: timing.get(field) for field in (
                             'inference_slot_ms', 'verification_wait_ms', 'verification_ms', 'task_elapsed_ms')}})
        policy_ref = policy.get('policy')
        scope_known = bool(approved_tasks and isinstance(policy_ref, str) and policy_ref.strip())
        projects = linked_projects.get(key, set())
        scoped = {task for task in approved_tasks or ()
                  if _in_project(state, state.work[task], project_id, projects)}
        runs.append({'intent_id': key, 'title': intent.current_revision.requested_outcome,
                     'approval_scope_known': scope_known,
                     'intent_state': intent.state,
                     'authorized_at': auth.timestamp,
                     'admission_window': _admission_window(state, attempts, auth, policy, intent,
                                                           scoped if scope_known else None),
                     'objective_changed': revision_seq.get(key, 0) > auth.seq,
                     'authorized_tasks': len(approved_tasks) if approved_tasks is not None else None,
                     'inference_slots': policy.get('inference_slots'), 'verifier_slots': policy.get('verifier_slots'),
                     # ProjectRunner.is_paused follows the last pause/resume even across renewals.
                     'paused': control_data.get('action') == 'pause',
                     'last_status': status_data.get('status') if status_current else None,
                     'last_status_at': status.timestamp if status_current else None,
                     'attempts': rows, 'attempts_omitted': max(0, len(attempts) - ATTEMPT_LIMIT),
                     'work': _work_rows(state, intent, work, approved_tasks if scope_known else None,
                                        claimed, project_id, projects),
                     'work_omitted': max(0, len(work) - WORK_LIMIT)})
    outcomes = []
    for attempt in state.attempts.values():
        if attempt.worker_ref == _ACTOR and attempt.intent_id in approvals:
            continue
        projects = linked_projects.get(attempt.intent_id)
        link = state.project_links.get(attempt.project_link_id)
        work = state.work[attempt.work_id]
        if attempt.project_link_id is not None:
            if link is None or link.intent_id != attempt.intent_id or link.payload['project_id'] != project_id:
                continue
        elif projects and (project_id not in projects or work.project_ref not in (None, project_id)
                           or (work.project_ref is None and len(projects) > 1)):
            continue
        outcomes.append(attempt)
    outcomes.sort(key=lambda a: (a.state in {'queued', 'running'}, a.last_seq), reverse=True)
    return {'controller': controller, 'cursor': state.cursor, 'runs': runs,
            'runs_omitted': max(0, len(eligible) - RUN_LIMIT),
            'outcomes_attempts': [
                {'intent_id': a.intent_id, 'intent_title': state.intent(a.intent_id).current_revision.requested_outcome,
                 'attempt_id': a.attempt_id, 'work_id': a.work_id, 'title': state.work[a.work_id].title,
                 'state': a.state, 'outcome': a.outcome, 'started_at': a.started_at,
                 'finished_at': a.finished_at, 'detail': a.detail,
                 'revision_current': a.revision_hash == state.intent(a.intent_id).revision_hash}
                for a in outcomes[:ATTEMPT_LIMIT]],
            'outcomes_attempts_omitted': max(0, len(outcomes) - ATTEMPT_LIMIT)}
