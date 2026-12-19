"""Run an offline host verifier once for an exact due batch under the writer lock."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core.round_loop import save


def check_batches(state, plan, snapshot, adapters, *, clock=None):
    """Preflight all host bindings before any callback. No commands from portfolio data."""
    planned = [(b['revision'], tuple(b['tasks'])) for b in plan['batches']]
    bound = [(rev, tuple(sorted(tasks))) for rev,tasks,_,_ in adapters.values()]
    flat = [task for _, tasks in bound for task in tasks]
    if (not bound or sorted(planned)!=sorted(bound) or len(set(flat))!=len(flat)
            or any(not verifier or not callable(fn) for _,_,verifier,fn in adapters.values())):
        raise ValueError('missing or ambiguous verifier mapping')
    results = {}
    for name,(rev,tasks,verifier,fn) in adapters.items():
        path = check_due(state,plan,snapshot,rev,tasks,verifier,fn,clock=clock)
        batch = next(b for b in plan['batches'] if b['tasks']==sorted(tasks))
        status = json.loads(path.read_bytes())['status'] if path else batch['phase']
        if not path and status=='due':
            status = 'outside_window'
        results[name] = dict(tasks=sorted(tasks),verifier=verifier,status=status,
                             record=path.name if path else None)
    return results


def check_due(state, plan, snapshot, revision, tasks, verifier_id, verify, *, clock=None):
    clock = clock or (lambda: datetime.now(timezone.utc))
    if (not snapshot or plan['snapshot'] != snapshot or plan['dispatch_authorized'] is not False
            or plan['approval'] is not None or not revision or not verifier_id or not tasks
            or len(tasks) != len(set(tasks)) or plan['lead_seconds'] != 7200):
        raise ValueError('invalid verification scope')
    matches = [b for b in plan['batches'] if set(tasks).intersection(b['tasks'])]
    if len(matches)!=1 or matches[0]['tasks']!=sorted(tasks) or matches[0]['revision']!=revision:
        raise ValueError('unbound verification batch')
    batch = matches[0]
    expiry = datetime.fromisoformat(batch['expires_at'])
    now = clock()
    if batch['phase']!='due' or not 0 < (expiry-now).total_seconds() <= 7200:
        return None
    scope = dict(snapshot=snapshot, revision=revision, tasks=sorted(tasks), verifier=verifier_id,
                 expires_at=batch['expires_at'])
    digest = sha256(json.dumps(scope,sort_keys=True).encode()).hexdigest()
    path = Path(state)/f'revalidation-{digest}.json'
    if path.exists():
        previous = json.loads(path.read_bytes())
        if (previous['scope']!=scope or previous['approval'] is not None
                or previous['dispatch_authorized'] is not False):
            raise ValueError('changed verification history')
        if previous['status']=='running':
            previous['status']='interrupted'
            save(path,previous)
        return path
    record = dict(scope=scope,status='running',started_at=now.isoformat(),approval=None,dispatch_authorized=False)
    save(path,record)
    try:
        evidence = verify()
        finished = clock()
        if (not now <= finished < expiry or not isinstance(evidence,dict) or sorted(evidence)!=sorted(tasks)
                or any(not re.fullmatch('[0-9a-f]{64}',v) for v in evidence.values())):
            raise ValueError('incomplete or late verification')
        record.update(status='review_required',finished_at=finished.isoformat(),evidence=evidence)
    except Exception as error:
        record.update(status='blocked',error=type(error).__name__)
    save(path,record)
    return path
