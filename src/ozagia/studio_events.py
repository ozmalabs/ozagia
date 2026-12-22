"""Publish a bounded, redacted event graph for one registered Studio project."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import time

from ozagia.config import state_path
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import project_workspace
from ozagia.core.outcomes.store import _scan_journal
from ozagia.core.project_registry import active_registrations
from ozagia.studio_feed import _replace
from ozagia.studio_cursor import read_cursor

MAX_EVENTS = 500

class _Changed(ValueError):
    """Concurrent appends can invalidate a projection without revoking access."""


def _registration(root: Path, project: str):
    rows = [r for r in active_registrations(root) if r.project_id == project]
    if len(rows) != 1:
        raise ValueError('project is not actively registered')
    return rows[0]


def _snapshot(root: Path, project: str, registration, db: sqlite3.Connection) -> tuple[dict, int]:
    if _registration(root, project) != registration:
        raise ValueError('project registration changed')
    row, = project_workspace((registration,), project_id=project)['projects']
    if (row.get('error') or row.get('stale_snapshot') or not row.get('snapshot_consistent')
            or row['source']['journal_state'] == 'unavailable'):
        raise ValueError('project is unavailable or snapshot is stale')
    linked = {item['intent_id'] for item in row['linked_intents']}
    store = OutcomeStore(registration.root, state_dir=registration.state_dir)
    scan = _scan_journal(store.journal)
    if scan.torn_bytes or scan.cursor != row['source']['cursor']:
        raise _Changed('journal changed during event projection')
    head = db.execute('SELECT seq,prefix FROM cursor WHERE project=?', (project,)).fetchone()
    expected = (scan.cursor, scan.records[-1].record_hash) if scan.records else None
    if head != expected:
        raise _Changed('cursor head does not match journal')
    stored = db.execute('SELECT seq,kind FROM events WHERE project=? ORDER BY seq', (project,))
    events = []
    seen = 0
    for seq, kind in stored:
        seen += 1
        if seq != seen or seq > len(scan.records):
            raise ValueError('cursor is ahead of verified journal')
        record = scan.records[seq - 1]
        if record.seq != seq or record.event != kind:
            raise ValueError('cursor does not match verified journal')
        if record.intent_id in linked:
            events.append({'seq': seq, 'kind': kind})
    if seen != len(scan.records):
        raise _Changed('journal changed while reading the durable cursor')
    omitted = max(0, len(events) - MAX_EVENTS)
    events = events[-MAX_EVENTS:]
    nodes = [{'id': f'event:{e["seq"]}', 'seq': e['seq'], 'kind': e['kind'], 'group': project,
              'label': f'{e["seq"]} · {e["kind"]}'} for e in events]
    links = [{'source': f'event:{a["seq"]}', 'target': f'event:{b["seq"]}', 'kind': 'observed'}
             for a, b in zip(events, events[1:])]
    if _registration(root, project) != registration:
        raise ValueError('project registration changed')
    return {'nodes': nodes, 'edges': links}, omitted


def publish(owner: str | Path, project_id: str, *, once: bool = False, interval: float = 1.0) -> Path:
    root = Path(owner).expanduser().resolve(strict=True)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', project_id):
        raise ValueError('invalid project ID')
    if not 0.1 <= interval <= 10:
        raise ValueError('invalid interval')
    folder = state_path(root, 'studio', 'events')
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError('refusing symlinked publisher directory')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder / f'{project_id}.json'
    counter = folder / f'.{project_id}.events.revision'
    lock_path = folder / f'.{project_id}.events.lock'
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('event publisher already running') from exc
        keep = False
        db = None
        try:
            registration = _registration(root, project_id)
            cursor_path = read_cursor(root, project_id, once=True)
            if cursor_path.is_symlink() or not cursor_path.is_file():
                raise ValueError('durable event cursor is unavailable')
            db = sqlite3.connect(f'{cursor_path.as_uri()}?mode=ro', uri=True)
            if counter.is_symlink() or target.is_symlink():
                raise ValueError('refusing symlinked publisher state')
            revision = int(counter.read_text()) if counter.exists() else 0
            # A fresh publisher generation always has a greater revision, even
            # when its first graph is byte-for-byte equal to the prior one.
            generation = revision + 1
            previous = None
            while True:
                if previous is not None:
                    read_cursor(root, project_id, once=True)
                for attempt in range(4):
                    try:
                        graph, omitted = _snapshot(root, project_id, registration, db)
                        break
                    except _Changed:
                        if attempt == 3:
                            raise
                        read_cursor(root, project_id, once=True)
                if (graph, omitted) != previous:
                    revision += 1
                    if not 0 < revision < 2**53:
                        raise ValueError('invalid event revision')
                    data = {'source': 'ozagia.events', 'revision': revision, 'graph': graph,
                            'aperture': {'id': f'project:{project_id}', 'scope': 'linked-event-order',
                                         'stale': False, 'generation': generation,
                                         'omittedNodes': omitted, 'omittedEdges': omitted}}
                    _replace(counter, str(revision).encode())
                    encoded = json.dumps(data, separators=(',', ':')).encode()
                    if _registration(root, project_id) != registration:
                        raise ValueError('project registration changed')
                    _replace(target, encoded)
                    previous = graph, omitted
                else:
                    if target.is_symlink() or target.stat().st_size != len(encoded) or target.read_bytes() != encoded:
                        raise ValueError('published snapshot changed')
                    os.utime(target, follow_symlinks=False)
                if once:
                    keep = True
                    return target
                time.sleep(interval)
        finally:
            if db is not None:
                db.close()
            if not keep:
                target.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--project', required=True)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        publish(args.root, args.project, once=args.once)
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
