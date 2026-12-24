"""Disposable single-owner decision drill. No listener, user-supplied root or live adapter."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .core import access
from .core.outcomes import OutcomeStore
from .core.outcomes.gates import _snapshot_gate_status, decide_gate
from .native_workspace import Rehearsal, _registration

CLIENTS = ('desktop', 'terminal')
ISSUER = 'https://drill.invalid'
PROJECT = 'atlas'


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class _Fixture:
    root: Path
    gates: dict[str, str]

    @property
    def store(self):
        return OutcomeStore(self.root / 'workspace')


@contextmanager
def disposable_project():
    """Keep the temporary fixture alive across spawned owner processes."""
    _require(not os.environ.get('OZAGIA_STATE_DIR'), 'isolated state required')
    with ExitStack() as stack:
        demo = Rehearsal(stack)
        for client in CLIENTS:
            access.grant(demo.store.root, ISSUER, client, PROJECT, 'approver')
        with _database(demo) as db:
            db.executescript('''
                CREATE TABLE fence (generation INTEGER, rollback INTEGER);
                INSERT INTO fence VALUES (0, 0);
                CREATE TABLE operations (id TEXT PRIMARY KEY, request TEXT, phase TEXT);
            ''')
        yield _Fixture(demo.root, demo.gates)


def _database(demo):
    path = demo.store.directory / 'drill.sqlite'
    return closing(sqlite3.connect(path))


@contextmanager
def _owner(demo):
    """Only cooperating drill owners contend here. Restart always disarms both writers."""
    import fcntl

    _require(not os.environ.get('OZAGIA_STATE_DIR'), 'isolated state required')
    with (demo.store.directory / 'drill.lock').open('a') as lock, _database(demo) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        owner = _DecisionOwner(demo, db)
        owner.switch(None)
        yield owner


class _DecisionOwner:
    """One serialized command loop. The transport supplies identity and separates admin calls."""

    def __init__(self, demo, db):
        self.demo = demo
        self.store = demo.store
        self.db = db
        self.writer = None

    def _authorize(self, client):
        _require(client in CLIENTS, 'unknown client')
        reg = _registration(self.demo.root, PROJECT)
        _require(reg.root == self.store.root and reg.state_dir is None, 'scope changed')
        grants = access.grants_for(self.store.root, ISSUER, client)
        _require(grants.allows(PROJECT, 'approver'), 'revoked')

    def switch(self, client, *, rollback=False):
        if client is not None:
            with access._locked(access.registry_path(self.store.root)):
                self._authorize(client)
                _require(not rollback and not self.read_only, 'read only')
                self.grant_revision = access.read_registry(self.store.root)['revision']
        self.writer = None
        with self.db:
            self.db.execute('UPDATE fence SET generation=generation+1, rollback=max(rollback, ?)',
                            (int(rollback),))
        self.generation, self.read_only = self.db.execute('SELECT * FROM fence').fetchone()
        self.writer = client
        return self.generation

    def _pending(self, state, gate):
        intent = self.demo.gates[gate]
        _require(any(link.payload.get('project_id') == PROJECT
                     for link in state.project_links_for(intent)), 'unlinked')
        status = _snapshot_gate_status(self.store, state, intent, gate)
        _require(status.status == 'pending', 'expired review')
        return status

    def review(self, client, gate):
        with access._locked(access.registry_path(self.store.root)):
            self._authorize(client)
            revision = access.read_registry(self.store.root)['revision']
        _require(gate in self.demo.gates, 'unknown gate')
        state = self.store.read_snapshot()
        status = self._pending(state, gate)
        request = dict(operation_id=uuid4().hex, client=client, generation=self.generation,
                       project=PROJECT, intent=self.demo.gates[gate], gate=gate, grant_revision=revision,
                       gate_ref=status.gate_ref, revision_hash=status.revision_hash,
                       cursor=state.cursor, decision='rejected', detail='Temporary review rejected',
                       expires_ns=time.monotonic_ns() + 60_000_000_000)
        with self.db:
            self.db.execute("INSERT INTO operations VALUES (?, ?, 'reviewed')",
                            (request['operation_id'], _canonical(request)))
        return request

    def _lookup(self, client, request):
        self._authorize(client)
        row = self.db.execute('SELECT request, phase FROM operations WHERE id=?',
                              (request['operation_id'],)).fetchone()
        _require(row and row[0] == _canonical(request) and client == request['client'],
                 'binding mismatch')
        return row[1]

    def confirm(self, client, request):
        phase = self._lookup(client, request)
        gate = request['gate']
        key = request['operation_id']

        def check(state):
            self._authorize(client)
            _require(self.writer == client and self.generation == request['generation']
                     and not self.read_only, 'fenced')
            _require(self.grant_revision == request['grant_revision'] ==
                     access.read_registry(self.store.root)['revision'], 'grant changed')
            _require(time.monotonic_ns() < request['expires_ns'], 'expired review')
            _require(phase == 'reviewed', 'reconcile first')
            status = self._pending(state, gate)
            _require((state.cursor, status.gate_ref, status.revision_hash) ==
                     (request['cursor'], request['gate_ref'], request['revision_hash']), 'stale review')

        # Serialize registry revocations through the journal append. Check before
        # decide_gate too: duplicate resolution can skip its locked precondition.
        with access._locked(access.registry_path(self.store.root)):
            check(self.store.read_snapshot())
            with self.db:
                self.db.execute("UPDATE operations SET phase='submitted' WHERE id=?", (key,))
            decide_gate(self.store, request['intent'], gate, 'rejected',
                        actor='drill:' + client, revision_hash=request['revision_hash'],
                        detail=request['detail'], idempotency_key=key, policy_version='v1',
                        evidence_refs=[], precondition=check)
        return self.reconcile(client, request)

    def reconcile(self, client, request):
        phase = self._lookup(client, request)
        key = request['operation_id']
        state = self.store.read_snapshot()
        record = state.idempotency.get(key)
        if record is None:
            _require(phase != 'committed', 'missing receipt')
            return dict(operation_id=key, status='absent' if phase == 'submitted' else 'unsubmitted')
        status = _snapshot_gate_status(self.store, state, request['intent'], request['gate'])
        _require(phase in ('submitted', 'committed') and record.actor == 'drill:' + client
                 and record.intent_id == request['intent'] and status.gate_ref == request['gate_ref']
                 and status.decision_ref == record.record_id and status.status == 'rejected'
                 and record.payload.get('gate_id') == request['gate']
                 and all(record.payload.get(k) == request[k] for k in ('revision_hash', 'decision', 'detail')),
                 'receipt mismatch')
        with self.db:
            self.db.execute("UPDATE operations SET phase='committed' WHERE id=?", (key,))
        return dict(operation_id=key, status='committed', record_id=record.record_id)
