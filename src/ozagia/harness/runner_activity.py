"""Bounded, read-only browser projection of runner and Outcomes activity."""
import json
import os
from pathlib import Path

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


def runner_activity(store, project_id, *, observe_controller=True):
    state = store.materialize()
    approvals, controls, statuses, parked, dispatched = {}, {}, {}, {}, set()
    for record in state.records:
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
            dispatched.add((key, data.get('attempt_id')))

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
        attempts = [a for a in state.attempts_for(key) if a.worker_ref == _ACTOR]
        attempts.sort(key=lambda a: (a.state == 'running', a.last_seq), reverse=True)
        configured = policy.get('tasks')
        tasks = ({value for value in [*configured, policy.get('milestone')] if isinstance(value, str)}
                 if isinstance(configured, list) else None)
        work = [w for w in state.work_for(key) if tasks is None or w.work_id in tasks]
        split = policy.get('split') or any((key, a.attempt_id) in parked for a in attempts)
        control, control_data = controls.get(key, (auth, {}))
        status, status_data = statuses.get(key, (auth, {}))
        rows = []
        for a in attempts[:ATTEMPT_LIMIT]:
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
                else:
                    receipt = parked_verifier.inspect(store.directory / 'split-verifiers', a.attempt_id,
                                                      read_only=True)
                    phase = {None: 'verifier claim unavailable', 'running': 'verifying',
                             'passed': 'pass awaiting reconciliation', 'failed': 'failure awaiting reconciliation',
                             'unknown': 'verifier result unknown'}[receipt['status'] if receipt else None]
            elif (pin is not None and latest and a.outcome == 'succeeded'
                  and timing.get('job_id') == a.attempt_id and timing.get('status') == 'passed'):
                phase = 'verified'
            rows.append({'attempt_id': a.attempt_id, 'work_id': a.work_id,
                         'title': state.work[a.work_id].title, 'generation': a.lease_generation,
                         'phase': phase, 'started_at': a.started_at, 'finished_at': a.finished_at,
                         'detail': a.detail, 'timing': {field: timing.get(field) for field in (
                             'inference_slot_ms', 'verification_wait_ms', 'verification_ms', 'task_elapsed_ms')}})
        runs.append({'intent_id': key, 'title': intent.current_revision.requested_outcome,
                     'inference_slots': policy.get('inference_slots'), 'verifier_slots': policy.get('verifier_slots'),
                     'paused': control.seq > auth.seq and control_data.get('action') == 'pause',
                     'last_status': status_data.get('status') if status.seq > max(control.seq, auth.seq) else None,
                     'last_status_at': status.timestamp if status.seq > max(control.seq, auth.seq) else None,
                     'attempts': rows, 'attempts_omitted': max(0, len(attempts) - ATTEMPT_LIMIT),
                     'work': [{'work_id': w.work_id, 'title': w.title, 'state': w.state,
                               'blocked_by': [state.work[dep].title for dep in w.depends_on
                                              if dep in state.work and state.work[dep].state != 'completed']}
                              for w in work[:WORK_LIMIT]], 'work_omitted': max(0, len(work) - WORK_LIMIT)})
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
