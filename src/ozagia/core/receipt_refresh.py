"""Publish an independently verified, receipt-only refresh under the host writer lock."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re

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


def reviewed_rows(root, version, reviewed, audit, load, project):
    """Host supplies independently reviewed batch digests, never observation times."""
    from ozagia.core.renewal_review import _read, _unique, renewal_diff

    root = Path(root).resolve()
    state = root / 'ozagia-rounds'
    prior = root / f'portfolio-v{version - 1}'
    if not reviewed or any(
        not isinstance(v, tuple) or len(v) != 2
        or not all(isinstance(x, str) and re.fullmatch('[a-f0-9]{64}', x) for x in v)
        for v in reviewed.values()
    ):
        raise ValueError('missing independent manifest review')

    def controls():
        if any(os.path.lexists(state / name) for name in ('STOP', 'PAUSE')):
            raise ValueError('receipt publication held')

    controls()
    raw = _read(state, 'renewal.json')
    report = json.loads(raw, object_pairs_hook=_unique)
    frozen = {k: v for k, v in report.items() if k != 'evaluated_at'}
    if audit(prior) != sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest():
        raise ValueError('changed renewal audit')
    prior_rows = json.loads(_read(prior, 'portfolio.json'), object_pairs_hook=_unique)['ci']
    graph = load(prior / 'portfolio.json')
    if (graph['snapshot_digest'] != report['snapshot']
            or graph != json.loads(_read(prior, 'graph.json'), object_pairs_hook=_unique)
            or project(graph) != json.loads(_read(prior, 'queue.json'), object_pairs_hook=_unique)):
        raise ValueError('changed source portfolio')
    checks = {k.removesuffix('_verification'): v for k, v in report.items() if k.endswith('_verification')}
    now = _now()
    preview = renewal_diff(prior_rows, report, checks, now)
    if preview != report['preview'] or _read(state, 'renewal.json') != raw:
        raise ValueError('changed renewal preview')
    old = {r['task']: r for r in prior_rows}
    rows = []
    for change in preview['changes']:
        name = change['batch']
        if name in reviewed:
            record = _read(state, checks[name]['record'])
            if (change['manifest_sha256'], sha256(record).hexdigest()) != reviewed[name]:
                raise ValueError('unreviewed verifier output')
            rows.append(dict(old[change['task']], observed_at=change['proposed']))
    if not set(reviewed) <= {c['batch'] for c in preview['changes']}:
        raise ValueError('reviewed batch unavailable')
    merge_verified(prior_rows, rows, now)
    controls()
    return rows


def _review(graph, queue):
    return dict(
        mode='observation only, no admission', counts=graph['counts'],
        sources=Counter(t['source_revision_state'] for t in graph['tasks']),
        unresolved_dependencies={t['id']: t['unknown_dependencies'] for t in graph['tasks']
                                 if t.get('unknown_dependencies')},
        members={m['id']: dict(state=m['observed']['state'], omissions=m['omissions'])
                 for m in graph['members']},
        partitions={k: len(queue[k]) for k in ('candidates','blocked','unknown','ambiguous','verified_done')},
        candidates_for_review_only=[t['id'] for t in queue['candidates']],
    )


def publish(root, version, staged, ledger, reviewed, load, project, *, audit):
    """Publish only observations from an externally reviewed, current verifier bundle."""
    staged = Path(staged)
    if (staged.stat().st_mode & 0o077 or staged.is_symlink() or not staged.is_dir()
            or set(p.name for p in staged.iterdir()) != {'portfolio.json','queue.json','graph.json','review.json'}
            or any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 for p in staged.iterdir())):
        raise ValueError('expected private portfolio staging files')
    reviewed = dict(reviewed)
    def inspect():
        return reviewed_rows(root, version, reviewed, audit, load, project)

    def checked_project(graph):
        from ozagia.core.renewal_review import _unique
        queue = project(graph)
        summary = json.loads((staged/'review.json').read_bytes(), object_pairs_hook=_unique)
        if json.dumps(summary, sort_keys=True) != json.dumps(_review(graph, queue), sort_keys=True):
            raise ValueError('changed observation-only review')
        return queue

    return _publish(root, version, staged, ledger, inspect(), load, checked_project, inspect)


def _publish(root, version, staged, ledger, verified, load, project, inspect):
    """Re-read source and queue before exposing the next numbered directory to watchers."""
    root, staged, ledger = map(Path, (root, staged, ledger))
    latest = max(int(p.name[11:]) for p in root.glob('portfolio-v*') if p.name[11:].isdigit())
    dest = root/f'portfolio-v{version}'
    if (version != latest+1 or dest.exists() or dest.is_symlink() or staged.parent != root
            or not staged.name.startswith('.') or staged.name=='..' or staged.is_symlink()):
        raise ValueError('expected a private staging directory and next portfolio version')
    prior=root/f'portfolio-v{latest}/portfolio.json'
    if ledger.is_symlink() or (ledger.exists() and (
            not ledger.is_file() or ledger.stat().st_nlink != 1
            or f'Prepared receipt refresh v{version} ' in ledger.read_text())):
        raise ValueError('invalid ledger or unreconciled preparation')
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
    staged_files = {p.name: sha256(p.read_bytes()).digest() for p in staged.iterdir()
                    if p.is_file() and not p.is_symlink()}
    def recheck():
        if (load(manifest) != graph or project(graph) != queue or inspect() != verified
                or dest.exists() or dest.is_symlink() or staged.is_symlink()
                or any(os.path.lexists(root/'ozagia-rounds'/name) for name in ('STOP','PAUSE'))
                or any(int(p.name[11:]) >= version for p in root.glob('portfolio-v*') if p.name[11:].isdigit())
                or any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1
                       or p.name not in ('portfolio.json','queue.json','graph.json','review.json') for p in staged.iterdir())
                or {p.name: sha256(p.read_bytes()).digest() for p in staged.iterdir()} != staged_files
                or json.loads(prior.read_bytes())!=previous or manifest.read_bytes()!=manifest_bytes
                or (staged/'queue.json').read_bytes()!=queue_bytes
                or json.loads((staged/'graph.json').read_bytes())!=published_graph
                or merge_verified(previous['ci'],verified,_now())!=expected):
            raise ValueError('changed refresh inputs')
    for path in staged.iterdir():
        if path.is_symlink() or not path.is_file():
            raise ValueError('indirect staged evidence')
        with path.open('rb') as f:
            os.fsync(f.fileno())
    fd = os.open(staged, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    recheck()
    with ledger.open('a') as out:
        # The watcher checks for the digest immediately upon directory publication.
        _note(out,f'Prepared receipt refresh v{version} {digest}; publication pending.')
        try:
            recheck()
            if not os.path.samestat(os.fstat(out.fileno()), ledger.lstat()):
                raise ValueError('replaced refresh ledger')
            staged.rename(dest)
        except Exception:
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
