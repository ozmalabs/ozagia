# SPDX-License-Identifier: MIT
"""SQLite-backed shared leases with fencing tokens.

SQLite must be on storage shared by every authority. External providers must
also enforce the monotonically increasing fence: a lease alone cannot stop a
paused former holder from completing an already-started external operation.
"""

import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Lease:
    scope: str
    owner: str
    fence: int
    expires_ns: int
    token: str = field(repr=False)


class Leases:
    """Transactional lease manager backed by a trusted shared SQLite file."""

    def __init__(self, path, *, clock=time.time_ns):
        self.path = path
        self.clock = clock
        with closing(self._connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS lease_fences (
                scope TEXT PRIMARY KEY, fence INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS active_leases (
                scope TEXT PRIMARY KEY, owner TEXT NOT NULL, fence INTEGER NOT NULL,
                expires_ns INTEGER NOT NULL, token TEXT NOT NULL)""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute('PRAGMA busy_timeout=30000')
        return db

    @staticmethod
    def _lease(row):
        return Lease(*row)

    def acquire(self, scope, owner, ttl_ns):
        if not all(type(x) is str and x.strip() for x in (scope, owner)):
            raise ValueError('expected scope and owner')
        if type(ttl_ns) is not int or ttl_ns <= 0:
            raise ValueError('ttl_ns must be positive')
        db = self._connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            now = self.clock()
            active = db.execute('SELECT expires_ns FROM active_leases WHERE scope=?', (scope,)).fetchone()
            if active and active[0] > now:
                raise ValueError('scope already has an active lease')
            db.execute('DELETE FROM active_leases WHERE scope=?', (scope,))
            row = db.execute(
                """INSERT INTO lease_fences(scope, fence) VALUES(?, 1)
                ON CONFLICT(scope) DO UPDATE SET fence=fence+1 RETURNING fence""",
                (scope,),
            ).fetchone()
            lease = Lease(scope, owner, row[0], now + ttl_ns, secrets.token_hex(32))
            db.execute(
                'INSERT INTO active_leases VALUES(?, ?, ?, ?, ?)',
                (lease.scope, lease.owner, lease.fence, lease.expires_ns, lease.token),
            )
            db.commit()
            return lease
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _update(self, lease, ttl_ns=None):
        if ttl_ns is not None and (type(ttl_ns) is not int or ttl_ns <= 0):
            raise ValueError('ttl_ns must be positive')
        db = self._connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                """SELECT expires_ns FROM active_leases
                WHERE scope=? AND owner=? AND fence=? AND token=?""",
                (lease.scope, lease.owner, lease.fence, lease.token),
            ).fetchone()
            now = self.clock()
            if row is None or row[0] <= now:
                raise ValueError('lease is stale or expired')
            if ttl_ns is None:
                db.execute('DELETE FROM active_leases WHERE scope=?', (lease.scope,))
                result = True
            else:
                expiry = now + ttl_ns
                db.execute('UPDATE active_leases SET expires_ns=? WHERE scope=?', (expiry, lease.scope))
                result = Lease(lease.scope, lease.owner, lease.fence, expiry, lease.token)
            db.commit()
            return result
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def renew(self, lease, ttl_ns):
        if ttl_ns is None:
            raise ValueError('missing ttl')
        return self._update(lease, ttl_ns)

    def release(self, lease):
        self._update(lease)

    def check(self, lease):
        db = self._connect()
        try:
            row = db.execute(
                """SELECT expires_ns FROM active_leases
                WHERE scope=? AND owner=? AND fence=? AND token=?""",
                (lease.scope, lease.owner, lease.fence, lease.token),
            ).fetchone()
            if row is None or row[0] <= self.clock():
                raise ValueError('lease is stale or expired')
            return True
        finally:
            db.close()

    def fenced(self, lease, callback):
        """Run a short local callback under the SQLite takeover-blocking lock."""
        db = self._connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                """SELECT expires_ns FROM active_leases
                WHERE scope=? AND owner=? AND fence=? AND token=?""",
                (lease.scope, lease.owner, lease.fence, lease.token),
            ).fetchone()
            if row is None or row[0] <= self.clock():
                raise ValueError('lease is stale or expired')
            result = callback(lease.fence)
            db.commit()
            return result
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
