# SPDX-License-Identifier: MIT
"""Persistent append-only causal ledger for validated ChangeIR histories."""

import hashlib
import json
import sqlite3
from contextlib import closing
from graphlib import TopologicalSorter


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


class Ledger:
    """SQLite-backed ledger whose points are content-addressed causal identities."""

    def __init__(self, path):
        self.path = str(path)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("""CREATE TABLE IF NOT EXISTS delta_ledger (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, point TEXT NOT NULL UNIQUE,
                scope TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, parents TEXT NOT NULL)""")

    def append(self, scope, kind, ref, *, parents=()):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            return self._insert(db, scope, kind, ref, parents)

    @staticmethod
    def _insert(db, scope, kind, ref, parents):
        if not all(isinstance(value, str) and value for value in (scope, kind)):
            raise ValueError('scope and kind must be non-empty strings')
        if not isinstance(parents, (list, tuple)) or any(not isinstance(p, str) or not p for p in parents):
            raise ValueError('parents must be point strings')
        parents = list(parents)
        if len(set(parents)) != len(parents):
            raise ValueError('duplicate parent')
        encoded_ref = _json(ref)
        ref = json.loads(encoded_ref)
        if _json(ref) != encoded_ref:
            raise ValueError('noncanonical reference')
        identity = _json([scope, kind, ref, parents])
        point = hashlib.sha256(identity.encode('utf-8')).hexdigest()
        for parent in parents:
            if not db.execute('SELECT 1 FROM delta_ledger WHERE point=?', (parent,)).fetchone():
                raise ValueError('unknown parent point')
        row = db.execute('SELECT scope,kind,ref,parents FROM delta_ledger WHERE point=?', (point,)).fetchone()
        values = (scope, kind, encoded_ref, _json(parents))
        if row is None:
            db.execute(
                'INSERT INTO delta_ledger(point,scope,kind,ref,parents) VALUES (?,?,?,?,?)', (point, *values)
            )
        elif row != values:
            raise ValueError('point identity collision')
        return point

    def feed(self, *, after=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError('limit must be in 1..1000')
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            if after is None:
                rows = db.execute(
                    'SELECT point,scope,kind,ref,parents FROM delta_ledger ORDER BY seq LIMIT ?', (limit,)
                ).fetchall()
            else:
                cursor = db.execute('SELECT seq FROM delta_ledger WHERE point=?', (after,)).fetchone()
                if cursor is None:
                    raise ValueError('unknown ledger cursor')
                rows = db.execute(
                    'SELECT point,scope,kind,ref,parents FROM delta_ledger WHERE seq>? ORDER BY seq LIMIT ?',
                    (cursor[0], limit),
                ).fetchall()
        return [
            {
                'point': point,
                'scope': scope,
                'kind': kind,
                'ref': json.loads(ref),
                'parents': json.loads(parents),
            }
            for point, scope, kind, ref, parents in rows
        ]

    def impact(self, point):
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            rows = db.execute('SELECT point,scope,kind,ref,parents FROM delta_ledger ORDER BY seq').fetchall()
        seen = set()
        affected = {point}
        result = []
        for candidate, scope, kind, ref, encoded in rows:
            parents = json.loads(encoded)
            identity = _json([scope, kind, json.loads(ref), parents])
            if (
                not isinstance(parents, list)
                or not seen.issuperset(parents)
                or hashlib.sha256(identity.encode()).hexdigest() != candidate
            ):
                raise ValueError('inconsistent ledger history')
            seen.add(candidate)
            if candidate != point and any(parent in affected for parent in parents):
                affected.add(candidate)
                result.append(candidate)
        if point not in seen:
            raise ValueError('unknown ledger point')
        return result

    def ingest(self, history, *, parents=(), links=None):
        from . import change_ir

        change_ir.validate(history)
        changes = history['changes']
        mapping = history['mapping']
        ordered = TopologicalSorter({key: c['parents'] for key, c in changes.items()}).static_order()
        links = {} if links is None else links
        if not isinstance(links, dict) or set(links) - changes.keys():
            raise ValueError('unknown linked change')
        for group in (parents, *links.values()):
            if not isinstance(group, (tuple, list)) or any(type(p) is not str or not p for p in group):
                raise ValueError('expected parent point list')
        translated = {}
        supplied = list(parents)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for key in ordered:
                change = changes[key]
                linked = [translated[parent] for parent in change['parents']]
                if not linked:
                    linked = supplied.copy()
                linked.extend(links.get(key, ()))
                ref = {'change': key, 'result': change['result'], 'parents': change['parents']}
                translated[key] = self._insert(
                    db, history['scope'], mapping, ref, list(dict.fromkeys(linked))
                )
        return translated
