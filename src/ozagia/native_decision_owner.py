"""Trusted, one-shot Needs you factory for a co-located disposable OIDC console.

The embedding host supplies an already authenticated session and the running
server. Only the console accepts writes. Nothing here is a CLI or a route.
"""
from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPConnection
from ipaddress import ip_address
import json
import os
import re
from secrets import token_hex
import stat
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from . import console
from .core import access, gate_policy, instruction_store
from .core.outcomes import OutcomeStore
from .core.outcomes.gates import _snapshot_gate_status

DETAIL = 'Rejected after native gate review'
_MAX_MARKER = 1024


def _require(condition):
    if not condition:
        raise ValueError('Decision unavailable; check access and review again')


def _body(project, intent, gate, revision, policy, digest, key):
    return dict(project_id=project, intent_id=intent, gate_id=gate, decision='rejected',
                detail=DETAIL, revision_hash=revision, assurance_policy_version=policy,
                binding_digest=digest, idempotency_key=key)


@dataclass(frozen=True)
class _Review:
    intent: str
    gate: str
    gate_ref: str
    revision: str
    cursor: int
    policy: str
    level: str
    digest: str
    summary: str
    key: str
    expires: float


class DecisionOwner:
    """Pass as Workspace(..., factories={'decisions': owner}). One submission at most."""

    def __init__(self, server: console.ConsoleServer, project_id: str, session_id: str):
        self._server = server
        self._address = server.server_address[:2]
        state = server.state
        _require(ip_address(self._address[0]).is_loopback and state.oidc and state.public_origin)
        self._registration, = [p for p in state.projects if p.project_id == project_id]
        self._project = project_id
        self._store = OutcomeStore(self._registration.root, state_dir=self._registration.state_dir)
        self._session_id = session_id
        self._lock = Lock()
        self._armed = True
        self._submitted = None
        self._grant = access.read_registry(state.root)['revision']
        self._actor, self._csrf, self._principal = self._session()
        self._marker = self._store.directory / 'native-decision-owner.v1'
        self._recover()

    def __call__(self):
        return _Controller(self)

    def disarm(self):
        """Irreversibly stop new submissions; wait for any in-flight POST."""
        with self._lock:
            self._armed = False

    def _request(self, path, body=None):
        state = self._server.state
        _require(not self._server.stop_streams.is_set() and state.oidc.session(self._session_id))
        prefix = '__Host-' if state.public_origin.startswith('https://') else ''
        headers = {'Cookie': f'{prefix}{console.SESSION_COOKIE}={self._session_id}'}
        if body is not None:
            headers.update({'Origin': state.public_origin, console.CSRF_HEADER: self._csrf,
                            'Content-Type': 'application/json'})
        conn = HTTPConnection(*self._address, timeout=5)
        try:
            conn.request('GET' if body is None else 'POST', path,
                         None if body is None else json.dumps(body).encode(), headers)
            reply = conn.getresponse()
            _require(reply.status == (200 if body is None else 201))
            return json.loads(reply.read())
        finally:
            conn.close()

    def _session(self):
        state = self._server.state
        data = self._request('/api/session')
        session = state.oidc.session(self._session_id)
        _require(session and data['schema'] == 'ozagia.console.session.v1' and data['mode'] == 'oidc'
                 and data['signed_in'] is True and data['writes'] is True and data['csrf']
                 and data['csrf'] == session.csrf and data['principal']['issuer'] == session.issuer
                 and data['principal']['subject'] == session.subject
                 and data['roles'].get(self._project) in ('owner', 'approver')
                 and [p for p in state.projects if p.project_id == self._project] == [self._registration]
                 and access.read_registry(state.root)['revision'] == self._grant)
        key = console._principal_key(session.issuer, session.subject)
        caller = console._Caller('oidc', access.grants_for(state.root, session.issuer, session.subject),
                                 key, session)
        _require(caller.grants.allows(self._project, 'approver'))
        return console._journal_actor(caller), data['csrf'], (session.issuer, session.subject)

    def _authorize(self):
        _require(self._session() == (self._actor, self._csrf, self._principal))

    def _encode(self, body, gate_ref):
        # Persist only lookup data and a commitment to the exact reviewed request.
        scope = dict(principal=self._principal, actor=self._actor, grant=self._grant,
                     registry=str(access.registry_path(self._server.state.root).resolve()),
                     root=str(self._store.root), journal=str(self._store.journal),
                     gate_ref=gate_ref, request=body)
        raw = gate_policy.canonical(dict(schema='native-decision-owner.v1',
                                         key=body['idempotency_key'], policy=body['assurance_policy_version'],
                                         digest=gate_policy.digest(scope)))
        _require(len(raw) <= _MAX_MARKER)
        return raw

    def _load(self):
        try:
            fd = os.open(self._marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                     and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
                     and 0 < info.st_size <= _MAX_MARKER)
            raw = stream.read(_MAX_MARKER + 1)
            _require(len(raw) == info.st_size)
            return raw

    def _recover(self):
        with self._lock:
            if self._submitted is not None:
                return
            try:
                self._submitted = self._load()
            except Exception:
                self._submitted = b''  # An unreadable reservation also consumes the drill.
            if self._submitted is not None:
                self._armed = False

    def _reserve(self, raw):
        # Exclusive creation fences owners that both reviewed before either confirmed.
        # Never unlink, even on a short write, sync error or process death.
        fd = os.open(self._marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            _require(stream.write(raw) == len(raw))
            stream.flush()
            os.fsync(fd)
        directory = os.open(self._store.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        _require(self._load() == raw)

    def _linked(self, state, intent):
        return any(link.payload.get('project_id') == self._project for link in state.project_links_for(intent))

    def _queue(self):
        self._authorize()
        state = self._store.read_snapshot()
        rows = []
        for gate, record in state.gates.items():
            intent = record.intent_id
            if self._linked(state, intent):
                status = _snapshot_gate_status(self._store, state, intent, gate)
                if status.status == 'pending':
                    rows.append(dict(id=gate, label=f'{intent} · {gate}',
                                     detail=f'Revision {state.intent(intent).revision} · Pending'))
        return dict(title=f'Needs you · {self._project}', rows=rows)

    def _review(self, gate, key, expires):
        self._authorize()
        _require(self._armed and monotonic() < expires)
        state = self._store.read_snapshot()
        record = state.gates[gate]
        intent = record.intent_id
        status = _snapshot_gate_status(self._store, state, intent, gate)
        _require(self._linked(state, intent) and status.status == 'pending')
        query = dict(project_id=self._project, intent_id=intent, gate_id=gate, decision='rejected')
        preview = self._request('/api/gate/assurance?' + urlencode(query))
        level = preview['level']
        policy = preview['assurance_policy_version']
        binding = gate_policy.decision_binding(status.revision_hash, record.payload, self._project,
                                               intent, gate, 'rejected', policy,
                                               instruction_store.effective_digest(self._store, intent))
        digest = gate_policy.digest(binding)
        _require(preview['schema'] == 'ozagia.console.gate_assurance.v1' and preview['available'] is True
                 and preview['gate_status'] == 'pending' and preview['reason'] is None
                 and (level == 'confirm' or (level == 'reauthenticate' and preview['reauth_ready'] is True))
                 and preview['binding'] == binding and preview['binding_digest'] == digest
                 and self._store.read_snapshot().cursor == state.cursor)
        summary = (f'Reject {gate} · {self._project} / {intent} · Revision {state.intent(intent).revision}\n'
                   f'Operator: {json.dumps(self._actor)}\nTarget: {json.dumps(status.target)}\n'
                   f'Base: {json.dumps(status.expected_base)} · Action: {status.action_digest or "none"}\n'
                   f'Evidence: {json.dumps(status.evidence_refs)}\nAssurance: {level} · {policy}\n'
                   f'Binding: {digest}\nRecord “{DETAIL}”. No work will run.')
        _require(len(summary) <= 1024)
        return _Review(intent, gate, record.record_id, status.revision_hash, state.cursor,
                       policy, level, digest, summary, key, expires)

    def _confirm(self, review):
        with self._lock:
            _require(self._armed and self._review(review.gate, review.key, review.expires) == review
                     and monotonic() < review.expires)
            self._armed = False
            body = _body(self._project, review.intent, review.gate, review.revision,
                         review.policy, review.digest, review.key)
            raw = self._encode(body, review.gate_ref)
            try:
                self._reserve(raw)
            except Exception:
                self._submitted = b''
                raise
            self._submitted = raw
            self._authorize()
            _require(monotonic() < review.expires)
            try:
                self._request('/api/decision/record', body)
            except Exception:
                # Even a transport failure can follow an append. Never resubmit.
                pass

    def readback(self):
        """Return the exact committed record ID, or None if still unknown. Never retry."""
        self._recover()
        raw = self._submitted
        if not raw:
            return None
        try:
            self._authorize()
            _require(self._load() == raw)
            marker = json.loads(raw)
            key, policy = marker['key'], marker['policy']
            _require(re.fullmatch('[0-9a-f]{32}', key) and isinstance(policy, str) and policy)
            state = self._store.read_snapshot()
            record = state.idempotency[key]
            intent, gate = record.intent_id, record.payload['gate_id']
            status = _snapshot_gate_status(self._store, state, intent, gate)
            _require(self._linked(state, intent) and status.status == 'rejected'
                     and status.decision_ref == record.record_id and record.record_id in state.decisions
                     and record.actor == self._actor and record.idempotency_key == key
                     and record.payload['decision'] == 'rejected' and record.payload['detail'] == DETAIL
                     and record.payload['revision_hash'] == status.revision_hash == state.intent(intent).revision_hash)
            binding = gate_policy.decision_binding(status.revision_hash, state.gates[gate].payload,
                                                   self._project, intent, gate, 'rejected', policy,
                                                   instruction_store.effective_digest(self._store, intent))
            body = _body(self._project, intent, gate, status.revision_hash, policy,
                         gate_policy.digest(binding), key)
            _require(self._encode(body, status.gate_ref) == raw)
            self._authorize()
            return record.record_id
        except Exception:
            return None


class _Controller:
    def __init__(self, owner):
        self.owner = owner
        self.review = None
        self.confirming = False
        self.offered = set()

    def view(self):
        # Re-entry, including a cached controller after Home, cancels review.
        self.review = None
        self.confirming = False
        self.offered.clear()
        self.owner._recover()
        if self.owner._submitted is not None:
            receipt = self.owner.readback()
            return dict(title='Rejected · verified' if receipt else 'Outcome unknown', show_details=True,
                        rows=[dict(id='read', label='Check journal again',
                                   detail=receipt or 'Do not resubmit. Check access and read back.')])
        if not self.owner._armed:
            return dict(title='Decision owner disarmed', rows=[])
        queue = self.owner._queue()
        self.offered = {row['id'] for row in queue['rows']}
        return queue

    def open(self, key):
        if self.owner._submitted is not None and key == 'read':
            return self.view()
        review, self.review = self.review, None
        if review is None:
            _require(key in self.offered)
            self.offered.clear()
            self.review = self.owner._review(key, token_hex(16), monotonic() + 60)
            return dict(title='Inspect decision', show_details=True, rows=[
                dict(id='cancel', label='Return to queue', detail=self.review.summary),
                dict(id='review', label='Review rejection')])
        if key == 'cancel':
            return dict(self.view(), focus=review.gate)
        if self.confirming:
            _require(key == 'confirm:' + review.key)
            self.owner._confirm(review)
            return self.view()
        _require(key == 'review' and self.owner._review(review.gate, review.key, review.expires) == review)
        self.confirming = True
        self.review = review
        return dict(title='Review rejection', show_details=True, rows=[
            dict(id='cancel', label='Cancel', detail=review.summary),
            dict(id='confirm:' + review.key, label='Confirm rejection')])

    def back(self):
        if self.review:
            return self.open('cancel')
        return None
