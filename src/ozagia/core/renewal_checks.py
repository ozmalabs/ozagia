"""Run an offline host verifier once for an exact due batch under the writer lock."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from ozagia.core.round_loop import save
from ozagia.core.renewal_review import _unique


def _finish(path, record):
    # The separate confirmation survives a crash before publication. It is
    # evidence of the callback result only, never an approval or a CI receipt.
    _reserve(path.with_suffix('.finished'), record)
    save(path, record)


def _load(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
        raise ValueError('missing or indirect verification history')
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def _running(row):
    return row['status'] == 'running' and set(row) == {
        'scope', 'status', 'started_at', 'approval', 'dispatch_authorized'
    }


def _reserve(marker,scope):
    with marker.open('x') as out:
        json.dump(scope,out,sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    fd=os.open(marker.parent,os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def renewal_attention(state,snapshot):
    path=Path(state)/'renewal.json'
    if not path.exists():
        return {}
    plan=json.loads(path.read_bytes())
    if plan['snapshot']!=snapshot:
        return {}
    if plan['approval'] is not None or plan['dispatch_authorized'] is not False:
        raise ValueError('unexpected renewal authority')
    due={tuple(batch['tasks']) for batch in plan['batches'] if batch['phase']=='due'}
    held={}
    for key,row in plan.items():
        if not key.endswith('_verification'):
            continue
        tasks=tuple(row['tasks'])
        if tasks not in due:
            if row['status']!='upcoming':
                raise ValueError('unexpected renewal state')
            continue
        due.remove(tasks)
        if row['status'] not in ('blocked','interrupted','outside_window','review_required'):
            raise ValueError('unknown renewal outcome')
        held['renewal:'+key.removesuffix('_verification')]=row['status']
    if due:
        raise ValueError('missing due renewal result')
    return held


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
    marker=path.with_suffix('.started')
    terminal=path.with_suffix('.finished')
    if any(p.is_symlink() for p in (path,marker,terminal)):
        raise ValueError('indirect verification history')
    if marker.exists():
        if _load(marker)!=scope or not path.is_file():
            raise ValueError('unreconciled renewal start')
    elif path.exists() or terminal.exists():
        raise ValueError('missing renewal start')
    if path.exists():
        previous = _load(path)
        if (previous['scope']!=scope or previous['approval'] is not None
                or previous['dispatch_authorized'] is not False
                or previous['status'] not in ('running','blocked','interrupted','review_required')):
            raise ValueError('changed verification history')
        if terminal.exists():
            final = _load(terminal)
            if (final['scope']!=scope or final['started_at']!=previous['started_at']
                    or final['approval'] is not None or final['dispatch_authorized'] is not False
                    or final['status'] not in ('blocked','interrupted','review_required')):
                raise ValueError('invalid renewal confirmation')
            if _running(previous):
                save(path,final)
            elif json.dumps(previous,sort_keys=True)!=json.dumps(final,sort_keys=True):
                raise ValueError('changed renewal completion')
        elif _running(previous):
            previous['status']='interrupted'
            _finish(path,previous)
        else:
            raise ValueError('missing renewal confirmation')
        return path
    record = dict(scope=scope,status='running',started_at=now.isoformat(),approval=None,dispatch_authorized=False)
    _reserve(marker,scope)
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
    _finish(path,record)
    return path
