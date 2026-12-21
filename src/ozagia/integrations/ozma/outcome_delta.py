"""Incremental OzmaDelta history for every validated native outcome journal."""

import os
import sqlite3
from contextlib import closing

from ._delta.delta_ledger import Ledger


def project(directory, records, *, intent=None):
    """Called under the native journal lock. Rebuild from sequence one on cache loss."""
    if not records:
        return None
    path = directory / 'ozmadelta.sqlite3'
    scope = 'ozagia:journal:' + records[0].record_hash
    if path.is_symlink():
        raise ValueError('Refusing a linked outcome ledger.')
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    ledger = Ledger(path)
    with closing(sqlite3.connect(ledger.path, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("""CREATE TABLE IF NOT EXISTS ozagia_events (
            seq INTEGER PRIMARY KEY, hash TEXT NOT NULL, intent TEXT NOT NULL, point TEXT UNIQUE)""")
        db.execute('CREATE INDEX IF NOT EXISTS ozagia_intents ON ozagia_events(intent,seq)')
        tail = db.execute(
            'SELECT seq,hash,point FROM ozagia_events ORDER BY seq DESC LIMIT 1'
        ).fetchone()
        if tail and (tail[0] > len(records) or records[tail[0] - 1].record_hash != tail[1]):
            # An operator restored a different journal. Retain immutable prior facts.
            db.execute('DELETE FROM ozagia_events')
            tail = None
        point = tail[2] if tail else None
        for record in records[tail[0] if tail else 0 :]:
            prior = db.execute(
                'SELECT point FROM ozagia_events WHERE intent=? ORDER BY seq DESC LIMIT 1',
                (record.intent_id,),
            ).fetchone()
            point = Ledger._insert(
                db, scope, 'ozagia-outcome/1', record.to_dict(), [prior[0]] if prior else []
            )
            db.execute(
                'INSERT INTO ozagia_events VALUES (?,?,?,?)',
                (record.seq, record.record_hash, record.intent_id, point),
            )
        if intent is not None:
            row = db.execute(
                'SELECT point FROM ozagia_events WHERE intent=? ORDER BY seq DESC LIMIT 1',
                (intent,),
            ).fetchone()
            if not row:
                raise ValueError('Missing intent history.')
            return row[0]
        return point
