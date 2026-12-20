"""Durable, single-host supervised work queue. Host supplies trusted adapters."""
import json
from ozagia.core.candidate_history import CandidateHistory, identity
from pathlib import Path
import os
import tempfile

from ozagia.core.decision_worker import Question, recommend


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def tick(state, audit, queue, packets, jobs, worker, *, plans=None):
    """Caller holds an exclusive lock. No dynamically loaded jobs or commands."""
    state = Path(state)
    state.mkdir(exist_ok=True)
    snapshot = audit['snapshot']
    if (not snapshot or audit['dispatch_authorized'] is not False
            or snapshot != queue['snapshot_digest'] or len(queue['candidates']) != audit['queue']['candidates']):
        raise ValueError('unbound audit')
    choices = []
    review = {}
    history = CandidateHistory(state,snapshot,save)
    for row in queue['candidates']:
        task = row['id']
        p = packets[task]
        if (task in review or p['ok'] is not True or p['task']['id'] != task
                or p['snapshot'] != snapshot or p['dispatch_authorized'] is not False):
            raise ValueError('ambiguous or stale handoff')
        if plans and task in plans:
            p = dict(p, plan=plans[task])
        review[task] = p
        if (row['blockers'] or p['blockers'] or p['unknown_dependencies']
                or row['source_revision_state'] != 'current'
                or len(p['prerequisites']) != len(p['task']['needs'])
                or {x['id'].split(':')[-1] for x in p['prerequisites']} != set(p['task']['needs'])
                or any(x['readiness'] != 'verified_done' for x in p['prerequisites'])):
            p = dict(p, disposition='missing prerequisite evidence')
        elif task not in jobs:
            p = dict(p, disposition='; '.join(p['plan']['gaps']) if 'plan' in p else 'needs scoped implementation')
        else:
            version, _ = jobs[task]
            key = identity(snapshot,task,version)
            record = state / (key + '.json')
            previous = history.inspect(task,version,p.get('revision'))
            if previous is not None:
                p = dict(p, disposition=previous['status'], record=record.name)
            else:
                choices.append((task, p['task']['summary']))
                p = dict(p, disposition='pending', record=record.name)
        review[task] = p
    selected = recommend(Question('Prioritize one scoped offline job', (), tuple(choices)), worker) if choices else None
    if selected:
        p = review[selected]
        record = state / p['record']
        entry = dict(snapshot=snapshot, task=selected, status='running', dispatch_authorized=False)
        history.reserve(selected,jobs[selected][0],p.get('revision'))
        save(record, entry)
        try:
            result = jobs[selected][1](packets[selected])
            if (result['status'] not in ('review_required', 'blocked', 'suite_passed', 'suite_reused') or result['task'] != selected
                    or result['snapshot'] != snapshot or result['dispatch_authorized'] is not False
                    or result['approval'] is not None):
                raise ValueError('unexpected job result')
            if result['status'] in ('suite_passed','suite_reused'):
                if result['status']=='suite_reused' and (result['executed'] is not False
                        or not result['source_snapshot'] or not result['source_sha256']):
                    raise ValueError('missing original observation')
                evidence = result['result']
                if (result['revision'] != packets[selected]['revision'] or not result['inputs']
                        or result['executed'] is not (result['status']=='suite_passed')
                        or type(evidence['failures']) is not int or evidence.get('failed_tests')
                        or type(evidence['count']) is not int or evidence['count'] < 1
                        or evidence['errors'] != [] or evidence['failures'] != 0):
                    raise ValueError('missing suite evidence')
            json.dumps(result,allow_nan=False)
            entry.update(status=result['status'], evidence=result)
        except Exception as exc:
            entry.update(status='blocked', error=type(exc).__name__)
        history.complete(record.stem,entry)
        p['disposition'] = entry['status']
    report = dict(snapshot=snapshot, selected=selected, candidates=review, dispatch_authorized=False,
                  profile=audit['qwen_review_profile'], queue=audit['queue'])
    save(state/'latest.json', report)
    return report
