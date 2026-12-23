"""On-demand OzmaDelta projection compatible with Ozagia main 554b3aea."""

import os
import sqlite3
from contextlib import closing

from ._authority_sdk.delta_ledger import Ledger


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
    st = path.lstat()
    if not path.is_file() or st.st_nlink != 1 or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise ValueError('Expected a private outcome ledger.')
    ledger = Ledger(path)
    with closing(sqlite3.connect(ledger.path, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("""CREATE TABLE IF NOT EXISTS ozagia_events (
            seq INTEGER PRIMARY KEY, hash TEXT NOT NULL, intent TEXT NOT NULL, point TEXT UNIQUE)""")
        db.execute('CREATE INDEX IF NOT EXISTS ozagia_intents ON ozagia_events(intent,seq)')
        # Rebuild the derived index from validated records, never trust a cached point.
        db.execute('DELETE FROM ozagia_events')
        heads = {}
        for record in records:
            prior = heads.get(record.intent_id)
            point = Ledger._insert(
                db, scope, 'ozagia-outcome/1', record.to_dict(), [prior] if prior else []
            )
            heads[record.intent_id] = point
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
