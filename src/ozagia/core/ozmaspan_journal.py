"""Local observation journal. The host authenticates owners and sources before use."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .ozmaspan import Traversal, identifier, identity, validate
from .ozmaspan_hardware import SCHEMA as HARDWARE, sample
from .ozmaspan_resource import SCHEMA as RESOURCE, resource


def _record(raw):
    if isinstance(raw, dict):
        if raw.get('schema') == HARDWARE:
            return sample(raw)
        if raw.get('schema') == RESOURCE:
            return resource(raw)
    return validate(raw)


def _base(record):
    return record.get('observation', record)


def _encode(event):
    return json.dumps(event, sort_keys=True, separators=(',', ':'))


def _events(db, scope, occurrence, through, *, envelopes=False):
    rows = db.execute(
        'SELECT source_key, payload FROM observations '
        'WHERE scope=? AND occurrence=? AND revision<=? ORDER BY revision',
        (scope, occurrence, through),
    )
    for key, payload in rows:
        record = _record(json.loads(payload))
        event = _base(record)
        if (identity(event) != key or event['occurrence'] != occurrence
                or _encode(record) != payload):
            raise ValueError('Inconsistent observation')
        yield record if envelopes else event


class Journal:
    """One file, fixed scope grants. Each operation opens its own transaction."""

    def __init__(self, path):
        self._uri = Path(path).absolute().as_uri() + '?mode=rw'

    @classmethod
    def create(cls, path, owners, *, capacity=4096):
        """Provision once in a private directory. Never adopt an existing database."""
        if type(owners) is not dict or not 1 <= len(owners) <= 32:
            raise ValueError('Expected 1..32 explicit scope owners')
        grants = [(identifier(s), identifier(o)) for s, o in owners.items()]
        if type(capacity) is not int or not 1 <= capacity <= 4096:
            raise ValueError('Invalid per-scope capacity')
        Path(path).touch(mode=0o600, exist_ok=False)
        journal = cls(path)
        with journal._transaction() as db:
            db.execute('''CREATE TABLE grants (
                scope TEXT PRIMARY KEY, owner TEXT NOT NULL,
                capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 4096),
                revision INTEGER NOT NULL DEFAULT 0 CHECK(revision >= 0)
            ) STRICT''')
            db.execute('''CREATE TABLE observations (
                scope TEXT NOT NULL REFERENCES grants ON DELETE CASCADE,
                revision INTEGER NOT NULL, occurrence TEXT NOT NULL, source_key TEXT NOT NULL,
                payload TEXT NOT NULL CHECK(length(payload) <= 65536),
                PRIMARY KEY(scope, source_key), UNIQUE(scope, revision)
            ) STRICT''')
            db.execute('CREATE INDEX observation_history ON observations(scope, occurrence, revision)')
            db.execute('''CREATE TABLE erased (
                scope TEXT NOT NULL REFERENCES grants ON DELETE CASCADE,
                occurrence TEXT NOT NULL, PRIMARY KEY(scope, occurrence)
            ) STRICT''')
            db.executemany('INSERT INTO grants(scope, owner, capacity) VALUES (?, ?, ?)',
                           [(s, o, capacity) for s, o in grants])
            db.execute('PRAGMA user_version=1')
        return journal

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self._uri, uri=True)) as db, db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA secure_delete=ON')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            yield db

    @contextmanager
    def _access(self, scope, owner):
        identifier(scope)
        identifier(owner)
        with self._transaction() as db:
            if db.execute('PRAGMA user_version').fetchone() != (1,):
                raise ValueError('Unsupported journal version')
            grant = db.execute('SELECT revision, capacity FROM grants WHERE scope=? AND owner=?',
                               (scope, owner)).fetchone()
            if grant is None:
                raise PermissionError('Scope unavailable')
            yield db, grant[0], grant[1]

    def append(self, scope, owner, event):
        """Return the scope-local arrival revision; a retry returns the original revision."""
        return self.append_many(scope, owner, [event])[0]

    def append_many(self, scope, owner, events):
        """Commit one bounded batch. Reject the whole batch on conflict, overflow or cycle."""
        with self._access(scope, owner) as (db, revision, capacity):
            if type(events) not in (list, tuple) or not 1 <= len(events) <= 4096:
                raise ValueError('Expected 1..4096 observations')
            free = capacity - db.execute('SELECT count(*) FROM observations WHERE scope=?',
                                         (scope,)).fetchone()[0]
            touched, revisions = set(), []
            for raw in events:
                record = _record(raw)
                event = _base(record)
                occurrence = event['occurrence']
                if db.execute('SELECT 1 FROM erased WHERE scope=? AND occurrence=?',
                              (scope, occurrence)).fetchone():
                    raise ValueError('Erased occurrence')
                key, payload = identity(event), _encode(record)
                prior = db.execute('SELECT revision, payload FROM observations '
                                   'WHERE scope=? AND source_key=?', (scope, key)).fetchone()
                if prior:
                    if prior[1] != payload:
                        raise ValueError('Conflicting observation')
                    revisions.append(prior[0])
                    continue
                if free <= 0:
                    raise ValueError('Observation limit exceeded')
                free -= 1
                revision += 1
                db.execute('INSERT INTO observations VALUES (?, ?, ?, ?, ?)',
                           (scope, revision, occurrence, key, payload))
                revisions.append(revision)
                touched.add(occurrence)
            if not touched:
                return revisions
            # Reserve a tombstone for every live occurrence, even at capacity.
            total = db.execute('SELECT (SELECT count(*) FROM erased WHERE scope=?) + '
                               '(SELECT count(DISTINCT occurrence) FROM observations WHERE scope=?)',
                               (scope, scope)).fetchone()[0]
            if total > 4096:
                raise ValueError('Lifetime occurrence limit exceeded')
            # A late predecessor can close a cycle. Roll back the entire write if so.
            for occurrence in touched:
                Traversal(_events(db, scope, occurrence, revision))
            db.execute('UPDATE grants SET revision=? WHERE scope=?', (revision, scope))
            return revisions

    def replay(self, scope, owner, occurrence, *, through=None):
        """Return an unfinalized Traversal at an inclusive arrival revision."""
        with self._access(scope, owner) as (db, revision, _):
            identifier(occurrence)
            if through is None:
                through = revision
            if type(through) is not int or not 1 <= through <= revision:
                raise ValueError('Invalid replay revision')
            return Traversal(_events(db, scope, occurrence, through))

    def erase(self, scope, owner, occurrence):
        """Delete all versions and block late reintroduction of this occurrence."""
        with self._access(scope, owner) as (db, _, _capacity):
            identifier(occurrence)
            count = db.execute('DELETE FROM observations WHERE scope=? AND occurrence=?',
                               (scope, occurrence)).rowcount
            if count:
                db.execute('INSERT INTO erased VALUES (?, ?)', (scope, occurrence))
            return count

    def records(self, scope, owner, occurrence, *, through=None):
        """Reopen full envelopes in causal display order, retaining hardware payloads."""
        with self._access(scope, owner) as (db, revision, _):
            identifier(occurrence)
            if through is None:
                through = revision
            if type(through) is not int or not 1 <= through <= revision:
                raise ValueError('Invalid replay revision')
            rows = list(_events(db, scope, occurrence, through, envelopes=True))
            walk = Traversal(map(_base, rows))
            by_key = {identity(_base(r)): r for r in rows}
            return [by_key[identity(e)] for e in walk.events]

    def revoke(self, scope, owner):
        """Permanently retire the grant and cascade deletion to all scoped data."""
        with self._access(scope, owner) as (db, _, _capacity):
            db.execute('DELETE FROM grants WHERE scope=?', (scope,))
