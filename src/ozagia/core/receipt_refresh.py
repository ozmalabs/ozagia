"""Publish an independently verified, receipt-only refresh under the host writer lock."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from ozagia.core.round_loop import save


def renewal_plan(graph, snapshot, now, *, lead_seconds=7200):
    """Select current receipts for supervised revalidation. No writes or grants."""
    if (not snapshot or graph['snapshot_digest'] != snapshot or graph['ok'] is not True
            or now.tzinfo is None or type(lead_seconds) is not int or not 0 < lead_seconds <= 86400):
        raise ValueError('invalid renewal context')
    now = now.astimezone(timezone.utc)
    heads = {m['id']:m['revision'] for m in graph['members'] if m['observed']['state']=='clean'
             and m['observed']['head']==m['revision']}
    if len(heads)!=len(graph['members']):
        raise ValueError('changed or ambiguous member')
    groups = {}
    events = []
    for task, row in graph['ci_evidence'].items():
        age = row.get('max_age_seconds')
        revision = heads.get(task.partition(':')[0])
        if (not revision or row.get('revision')!=revision or row.get('observed_revision')!=revision
                or type(age) is not int or not 0 < age <= 86400 or row.get('state')!='passed'):
            raise ValueError('unqualified renewal input')
        at = datetime.fromisoformat(row['observed_at'])
        if at.tzinfo is None or at > now:
            raise ValueError('invalid observation time')
        expiry = at.astimezone(timezone.utc)+timedelta(seconds=age)
        start = max(at, expiry-timedelta(seconds=lead_seconds))
        phase = 'expired' if now>=expiry else 'due' if now>=start else 'upcoming'
        groups.setdefault((expiry,revision,phase), []).append(task)
        events.extend(t for t in (start,expiry) if t>now)
    return dict(snapshot=snapshot, evaluated_at=now.isoformat(), lead_seconds=lead_seconds,
                batches=[dict(expires_at=end.isoformat(),revision=rev,phase=phase,tasks=sorted(tasks))
                         for (end,rev,phase),tasks in sorted(groups.items())],
                next_event=min(events).isoformat() if events else None,
                dispatch_authorized=False,approval=None)


def merge_verified(previous, verified, now):
    """The caller owns verifier selection. Never infer success or change scope or lifetime."""
    old = {row['task']: row for row in previous}
    if not verified or len(old) != len(previous) or len({r['task'] for r in verified}) != len(verified):
        raise ValueError('empty refresh or ambiguous receipts')
    for row in verified:
        prior = old.get(row['task'])
        if (not prior or row['state'] != 'passed' or row['revision'] != row['observed_revision']
                or row != {**prior, 'observed_at':row['observed_at']}
                or type(row['max_age_seconds']) is not int or not 0 < row['max_age_seconds'] <= 86400):
            raise ValueError('receipt scope changed')
        at = datetime.fromisoformat(row['observed_at'])
        if not datetime.fromisoformat(prior['observed_at']) < at <= now:
            raise ValueError('observation must be new and not future dated')
        old[row['task']] = row
    for row in old.values():
        age = (now-datetime.fromisoformat(row['observed_at'])).total_seconds()
        if not 0 <= age < row['max_age_seconds']:
            raise ValueError('receipt outside validity window')
    return list(old.values())


def _now():
    return datetime.now(timezone.utc)


def _note(out, text):
    out.write('\n'+text+'\n')
    out.flush()
    os.fsync(out.fileno())


def publish(root, version, staged, ledger, verified, load, project):
    """Re-read source and queue before exposing the next numbered directory to watchers."""
    root, staged, ledger = map(Path, (root, staged, ledger))
    latest = max(int(p.name[11:]) for p in root.glob('portfolio-v*') if p.name[11:].isdigit())
    dest = root/f'portfolio-v{version}'
    if (version != latest+1 or dest.exists() or dest.is_symlink() or staged.parent != root
            or not staged.name.startswith('.') or staged.name=='..' or staged.is_symlink()):
        raise ValueError('expected a private staging directory and next portfolio version')
    prior=root/f'portfolio-v{latest}/portfolio.json'
    previous = json.loads(prior.read_bytes())
    expected = merge_verified(previous['ci'], verified, _now())
    manifest = staged/'portfolio.json'
    manifest_bytes=manifest.read_bytes()
    queue_bytes=(staged/'queue.json').read_bytes()
    if json.loads(manifest_bytes) != {**previous, 'ci':expected}:
        raise ValueError('unexpected revision or manifest change')
    graph = load(manifest)
    digest = graph['snapshot_digest']
    queue = project(graph)
    if (not graph['ok'] or not digest or queue['snapshot_digest'] != digest
            or queue != json.loads(queue_bytes)
            or graph['counts']['stale_ci'] or graph['counts']['rejected_ci']
            or any(m['observed']['state']!='clean' or m['observed']['head']!=m['revision'] for m in graph['members'])
            or load(manifest) != graph):
        raise ValueError('unstable snapshot or queue')
    published_graph=dict(graph,manifest=str(dest/'portfolio.json'))
    save(staged/'graph.json', published_graph)
    def recheck():
        if (dest.exists() or dest.is_symlink() or staged.is_symlink()
                or any((staged/name).is_symlink() for name in ('portfolio.json','queue.json','graph.json'))
                or json.loads(prior.read_bytes())!=previous or manifest.read_bytes()!=manifest_bytes
                or (staged/'queue.json').read_bytes()!=queue_bytes
                or json.loads((staged/'graph.json').read_bytes())!=published_graph
                or merge_verified(previous['ci'],verified,_now())!=expected):
            raise ValueError('changed refresh inputs')
    recheck()
    with ledger.open('a') as out:
        # The watcher checks for the digest immediately upon directory publication.
        _note(out,f'Prepared receipt refresh v{version} {digest}; publication pending.')
        try:
            recheck()
            staged.rename(dest)
        except (OSError,ValueError,TypeError,KeyError):
            _note(out,f'Receipt refresh v{version} {digest} not confirmed; reconcile before retry.')
            raise
        try:
            fd=os.open(root,os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            _note(out,f'Published receipt refresh v{version} {digest}; {len(verified)} fresh checks.')
        except OSError as exc:
            raise RuntimeError('refresh already renamed; reconcile destination and ledger before retry') from exc
    return digest
