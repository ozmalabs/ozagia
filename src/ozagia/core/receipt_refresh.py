"""Publish an independently verified, receipt-only refresh under the host writer lock."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from ozagia.core.round_loop import save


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


def publish(root, version, staged, ledger, verified, load, project):
    """Re-read source and queue before exposing the next numbered directory to watchers."""
    root, staged, ledger = map(Path, (root, staged, ledger))
    latest = max(int(p.name[11:]) for p in root.glob('portfolio-v*') if p.name[11:].isdigit())
    dest = root/f'portfolio-v{version}'
    if version != latest+1 or dest.exists() or staged.parent != root or not staged.name.startswith('.'):
        raise ValueError('expected a private staging directory and next portfolio version')
    previous = json.loads((root/f'portfolio-v{latest}/portfolio.json').read_bytes())
    expected = merge_verified(previous['ci'], verified, datetime.now(timezone.utc))
    manifest = staged/'portfolio.json'
    if json.loads(manifest.read_bytes()) != {**previous, 'ci':expected}:
        raise ValueError('unexpected revision or manifest change')
    graph = load(manifest)
    digest = graph['snapshot_digest']
    queue = project(graph)
    if (not graph['ok'] or not digest or queue['snapshot_digest'] != digest
            or queue != json.loads((staged/'queue.json').read_bytes())
            or graph['counts']['stale_ci'] or graph['counts']['rejected_ci']
            or any(m['observed']['state']!='clean' or m['observed']['head']!=m['revision'] for m in graph['members'])
            or load(manifest)['snapshot_digest'] != digest):
        raise ValueError('unstable snapshot or queue')
    save(staged/'graph.json', dict(graph,manifest=str(dest/'portfolio.json')))
    with ledger.open('a') as out:
        out.write(f'\nVerified receipt refresh v{version} {digest}; {len(verified)} fresh checks.\n')
        out.flush()
        os.fsync(out.fileno())
    staged.rename(dest)
    return digest
