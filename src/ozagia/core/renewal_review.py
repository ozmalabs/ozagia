"""Reconcile local verifier output with independent host expectations, without approval."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core.receipt_refresh import merge_verified


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate evidence field')
    return result


def _read(root, name):
    path = root / name
    if (not name or Path(name).is_absolute() or '..' in Path(name).parts
            or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError('missing or indirect evidence')
    return path.read_bytes()


def inspect_bundle(record, folder, root, *, snapshot, batch, verifier, pins, artifacts, repos, now,
                   check_results=None):
    """Call with trusted local paths and a reviewed inventory, never paths supplied by a manifest."""
    record, folder, root = map(Path, (record, folder, root))
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('invalid evidence folder')
    folder, root = folder.resolve(), root.resolve()
    row = json.loads(_read(record.parent.resolve(),record.name),object_pairs_hook=_unique)
    tasks = batch['tasks']
    scope = dict(snapshot=snapshot, revision=batch['revision'], tasks=tasks,
                 verifier=verifier, expires_at=batch['expires_at'])
    if (not tasks or tasks != sorted(set(tasks)) or not snapshot or not verifier
            or row['scope'] != scope or row['status'] != 'review_required'
            or row['approval'] is not None or row['dispatch_authorized'] is not False):
        raise ValueError('unexpected scope or authority')
    start, end, expiry = map(datetime.fromisoformat,
                             (row['started_at'],row['finished_at'],batch['expires_at']))
    if not expiry-timedelta(hours=2) <= start <= end <= now < expiry:
        raise ValueError('outside review window')
    raw = _read(folder,'manifest.json')
    digest = sha256(raw).hexdigest()
    if row['evidence'] != dict.fromkeys(tasks,digest):
        raise ValueError('manifest does not match record')
    manifest = json.loads(raw,object_pairs_hook=_unique)
    if (not pins or not artifacts or manifest['revision'] != scope['revision']
            or manifest['tasks'] != tasks or manifest['inputs'] != pins
            or manifest.get('repos',{}) != repos or set(manifest['artifacts']) != set(artifacts)
            or any(Path(name).name != name for name in artifacts)):
        raise ValueError('unexpected manifest inventory')
    verified = {}
    for directory, entries in ((root,pins),(folder,manifest['artifacts'])):
        for name, expected in entries.items():
            data = _read(directory,name)
            if sha256(data).hexdigest() != expected:
                raise ValueError('evidence digest mismatch')
            verified[name] = data
    report = dict(status='integrity_checked',manifest_sha256=digest,artifacts=len(artifacts),
                  inputs=len(pins),approval=None,dispatch_authorized=False)
    if check_results is not None:
        counts = check_results(verified)
        if (not isinstance(counts,dict) or not counts or any(type(n) is not int or n<=0 for n in counts.values())):
            raise ValueError('missing result observations')
        report.update(checked_counts=counts,scope=scope,finished_at=row['finished_at'])
    return report


def renewal_diff(previous, plan, checks, now):
    """Describe possible changes from in-memory bundle inspections. Never issue CI rows."""
    old = {r['task']:r for r in previous}
    if len(old)!=len(previous) or not plan['snapshot'] or plan['approval'] is not None or plan['dispatch_authorized'] is not False:
        raise ValueError('invalid renewal baseline')
    seen = set()
    changes = []
    for name, check in sorted(checks.items()):
        tasks = check['tasks']
        if not tasks or tasks!=sorted(set(tasks)) or seen.intersection(tasks) or not set(tasks)<=old.keys():
            raise ValueError('ambiguous receipt inventory')
        seen.update(tasks)
        if check['status']!='review_required':
            continue
        batch, = [b for b in plan['batches'] if b['tasks']==tasks]
        proof = check['integrity']
        scope = dict(snapshot=plan['snapshot'],revision=batch['revision'],tasks=tasks,
                     verifier=check['verifier'],expires_at=batch['expires_at'])
        if (batch['phase']!='due' or proof['status']!='integrity_checked' or proof['scope']!=scope
                or proof['approval'] is not None or proof['dispatch_authorized'] is not False
                or not isinstance(proof['checked_counts'],dict) or not proof['checked_counts']
                or any(type(n) is not int or n<=0 for n in proof['checked_counts'].values())
                or not re.fullmatch('[0-9a-f]{64}',check['verifier'])
                or not re.fullmatch('[0-9a-f]{64}',proof['manifest_sha256'])):
            raise ValueError('unverified renewal scope')
        expiry = datetime.fromisoformat(batch['expires_at'])
        finished = datetime.fromisoformat(proof['finished_at'])
        if not expiry-timedelta(hours=2) <= finished <= now < expiry:
            raise ValueError('stale review')
        for task in tasks:
            row = old[task]
            lifetime = timedelta(seconds=row['max_age_seconds'])
            if row['revision']!=batch['revision'] or datetime.fromisoformat(row['observed_at'])+lifetime!=expiry:
                raise ValueError('receipt changed since planning')
            changes.append(dict(task=task,batch=name,revision=row['revision'],before=row['observed_at'],
                                proposed=proof['finished_at'],expires_if_accepted=(finished+lifetime).isoformat(),
                                manifest_sha256=proof['manifest_sha256']))
    if seen!=old.keys():
        raise ValueError('missing receipt batch')
    if changes:
        merge_verified(previous,[dict(old[c['task']],observed_at=c['proposed']) for c in changes],now)
    return dict(snapshot=plan['snapshot'],changes=changes,unchanged=sorted(seen-{c['task'] for c in changes}),
                status='review_required' if changes else 'no_proposal',approval=None,dispatch_authorized=False)
