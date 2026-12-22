"""Lossless, private incremental reader for registered OutcomeStore journals."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import sqlite3
import stat
import time
from pathlib import Path

from ozagia.core.outcomes import OutcomeStore
from ozagia.config import state_path
from ozagia.core.outcomes.store import _scan_journal
from ozagia.core.project_registry import active_registrations
from ozagia.studio_watch import JournalWatch
from ozagia.core.outcomes import records as R
from ozagia.core import contracts as C

MAX_BATCH = 500


def _registration(owner: Path, project: str):
    rows = [row for row in active_registrations(owner) if row.project_id == project]
    if len(rows) != 1:
        raise ValueError('project is not actively registered')
    return rows[0]


def _check(owner: Path, project: str, expected):
    current = _registration(owner, project)
    if current != expected:
        raise ValueError('project registration changed')
    return current


def _open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('refusing symlinked cursor store')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    db = sqlite3.connect(path)
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        db.close()
        raise ValueError('cursor database is not owner-only')
    db.execute('PRAGMA journal_mode=DELETE')
    db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE IF NOT EXISTS cursor (project TEXT PRIMARY KEY, binding TEXT NOT NULL, seq INTEGER NOT NULL, prefix TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS events (project TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, PRIMARY KEY(project,seq))')
    # The byte offset is a private optimization anchor, not authority: it is
    # used only after the saved chain head and journal identity are checked.
    db.execute('CREATE TABLE IF NOT EXISTS ingest (project TEXT PRIMARY KEY, offset INTEGER NOT NULL, dev INTEGER NOT NULL, ino INTEGER NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS verified (project TEXT PRIMARY KEY, digest TEXT NOT NULL)')
    db.commit()
    return db


def read_cursor(owner: str | Path, project: str, *, once: bool = False,
                watch: bool = False, interval: float = 1.0, limit: int = MAX_BATCH) -> Path:
    """Persist redacted sequence/kind rows, transactionally, without gaps."""
    root = Path(owner).expanduser().resolve(strict=True)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', project):
        raise ValueError('invalid project ID')
    if not 1 <= limit <= MAX_BATCH or not 0.1 <= interval <= 10:
        raise ValueError('invalid cursor bounds')
    registration = _registration(root, project)
    store = OutcomeStore(registration.root, state_dir=registration.state_dir)
    journal = store.journal
    db_path = state_path(root, 'studio', f'{project}.cursor.sqlite3')
    binding = hashlib.sha256(json.dumps([project, str(registration.root), str(registration.state_dir or '')], separators=(',', ':')).encode()).hexdigest()
    db = _open_db(db_path)
    watcher = JournalWatch(journal, poll_interval=min(interval, .25)) if watch and not once else None
    try:
        while True:
            db.execute('BEGIN IMMEDIATE')
            _check(root, project, registration)
            if journal.is_symlink() or (journal.exists() and not journal.is_file()):
                raise ValueError('invalid journal file')
            row = db.execute('SELECT binding,seq,prefix FROM cursor WHERE project=?', (project,)).fetchone()
            seq = row[1] if row else 0
            batch = ()
            next_offset = 0
            info = journal.stat() if journal.exists() else None
            anchor = db.execute('SELECT offset,dev,ino,size,mtime FROM ingest WHERE project=?', (project,)).fetchone()
            saved = db.execute('SELECT digest FROM verified WHERE project=?', (project,)).fetchone()
            digest = hashlib.sha256()
            if row and saved and anchor and info and 0 < anchor[0] <= info.st_size and (anchor[1], anchor[2]) == (info.st_dev, info.st_ino):
                if row[0] != binding:
                    raise ValueError('journal binding or prefix changed')
                with os.fdopen(os.open(journal, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as source:
                    if not os.path.samestat(info, os.fstat(source.fileno())):
                        raise ValueError('journal changed while opening')
                    remaining = anchor[0]
                    while remaining:
                        chunk = source.read(min(remaining, 1024*1024))
                        if not chunk:
                            raise ValueError('journal prefix changed')
                        remaining -= len(chunk)
                        digest.update(chunk)
                    if digest.hexdigest() != saved[0]:
                        raise ValueError('journal prefix changed')
                    previous = row[2]
                    parsed = []
                    while len(parsed) < limit and source.tell() < info.st_size:
                        line = source.readline(R.MAX_RECORD_BYTES + 2)
                        if not line.endswith(b'\n') or len(line) > R.MAX_RECORD_BYTES + 1:
                            raise ValueError('journal has an incomplete or oversized tail')
                        obj = json.loads(line.decode('utf-8'))
                        if not isinstance(obj, dict) or C.canonical_json(obj).encode() != line[:-1]:
                            raise ValueError('journal append is not canonical')
                        record = R.OutcomeRecord.from_dict(obj)
                        if record.seq != seq + len(parsed) + 1 or record.prev_hash != previous:
                            raise ValueError('journal sequence or hash chain changed')
                        previous = record.record_hash
                        parsed.append(record)
                        digest.update(line)
                    batch = tuple(parsed)
                    next_offset = source.tell()
            else:
                scan = _scan_journal(journal)
                if scan.torn_bytes:
                    raise ValueError('journal has an incomplete tail')
                if row:
                    old_binding, seq, prefix = row
                    if old_binding != binding or seq > len(scan.records):
                        raise ValueError('journal binding or prefix changed')
                    actual = scan.records[seq - 1].record_hash
                    if prefix != actual:
                        raise ValueError('journal prefix changed')
                batch = scan.records[seq:seq + limit]
                for record in scan.records[:seq + len(batch)]:
                    line = C.canonical_json(record.to_dict()).encode() + b'\n'
                    digest.update(line)
                    next_offset += len(line)
            if batch:
                try:
                    for record in batch:
                        if record.seq != seq + 1:
                            raise ValueError('journal sequence gap')
                        db.execute('INSERT INTO events(project,seq,kind) VALUES(?,?,?)', (project, record.seq, record.event))
                        seq = record.seq
                    next_seq = batch[-1].seq
                    next_prefix = batch[-1].record_hash
                    db.execute('INSERT INTO cursor(project,binding,seq,prefix) VALUES(?,?,?,?) ON CONFLICT(project) DO UPDATE SET binding=excluded.binding,seq=excluded.seq,prefix=excluded.prefix', (project, binding, next_seq, next_prefix))
                    current = journal.stat()
                    if not info or not os.path.samestat(info, current) or current.st_size < next_offset:
                        raise ValueError('journal changed while reading')
                    db.execute('INSERT OR REPLACE INTO verified VALUES(?,?)', (project, digest.hexdigest()))
                    db.execute('INSERT INTO ingest VALUES(?,?,?,?,?,?) ON CONFLICT(project) DO UPDATE SET offset=excluded.offset,dev=excluded.dev,ino=excluded.ino,size=excluded.size,mtime=excluded.mtime', (project, next_offset, current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns))
                    _check(root, project, registration)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
            db.commit()
            _check(root, project, registration)
            if batch and len(batch) == limit:
                continue
            if once:
                return db_path
            if watcher:
                watcher.wait(interval)
            else:
                time.sleep(interval)
    finally:
        if watcher:
            watcher.close()
        db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--project', required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--once', action='store_true')
    mode.add_argument('--watch', action='store_true')
    parser.add_argument('--interval', type=float, default=1.0)
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        read_cursor(args.root, args.project, once=args.once, watch=args.watch, interval=args.interval)
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
