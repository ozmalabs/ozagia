"""Disposable OIDC decisions across native review and console assurance boundaries."""
import json

import pytest

import test_console_oidc as host
from test_console_oidc import idp as idp, site as site
from test_native_decision_owner import review, select, workspace
from ozagia import native_decision_owner
from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore


RECORD = '/api/decision/record'


def decision_audit(site):
    audit = site.state.root / '.ozagia/access/audit.jsonl'
    lines = audit.read_text().splitlines() if audit.exists() else []
    return [row for row in map(json.loads, lines) if row['route'] == RECORD]


def blocked_review(site, cookies):
    owner, shell = workspace(site, cookies)
    select(shell, 'Needs you')
    view = select(shell, 'goal · gate-review')
    assert 'unavailable' in view['title'] and 'Confirm rejection' not in str(view)
    assert not owner._marker.exists() and not decision_audit(site)


@pytest.fixture
def challenged(site, idp):
    cookies = host._signed(site, idp)
    gate = host._gate(site)
    host._set_policy(site, assurance='reauthenticate', decision='reauthenticate')
    preview = host._assurance(site, cookies, gate)
    assert preview['level'] == 'reauthenticate' and not preview['reauth_ready']
    blocked_review(site, cookies)
    digest = preview['binding_digest']
    fresh, _ = host._reauthenticate(site, idp, cookies, digest)
    assert fresh and host.request(site, 'GET', '/api/session', cookies=cookies)[0] == 401
    assert host._assurance(site, fresh, gate)['reauth_ready']
    return fresh, gate, digest


def test_only_challenged_session_can_confirm(site, idp, challenged):
    fresh, gate, digest = challenged
    peer = host.sign_in(site, idp)[0]
    assert not host._assurance(site, peer, gate)['reauth_ready']
    blocked_review(site, peer)
    other = host._assurance(site, fresh, gate, 'approved')
    assert other['binding_digest'] != digest and not other['reauth_ready']
    owner, shell = workspace(site, fresh)
    view = review(shell)
    assert digest in str(view) and 'Assurance: reauthenticate' in str(view)
    assert 'verified' in select(shell, 'Confirm rejection')['title']
    assert 'verified' in select(shell, 'Check journal again')['title']
    state = OutcomeStore(site.state.root).materialize()
    record, = state.decisions.values()
    assert owner.readback() == record.record_id and not state.attempts
    assert record.actor == f'oidc:user-1@{idp.issuer}' and record.payload['decision'] == 'rejected'
    assert not site.state.oidc.has_reauth(fresh[host.console.SESSION_COOKIE], digest)
    entry, = decision_audit(site)
    assert entry['status'] == 201 and entry['reauth_grant_used'] and entry['binding_digest'] == digest


@pytest.mark.parametrize('change,status', [('expire', 403), ('revoke', 403), ('policy', 409)])
def test_change_after_native_preflight(site, idp, challenged, monkeypatch, change, status):
    fresh, gate, digest = challenged
    owner, shell = workspace(site, fresh)
    assert digest in str(review(shell))
    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    request = owner._request
    sent = []
    replies = []

    class ObservedConnection(native_decision_owner.HTTPConnection):
        def request(self, method, *args, **kwargs):
            self.is_post = method == 'POST'
            return super().request(method, *args, **kwargs)

        def getresponse(self):
            reply = super().getresponse()
            if self.is_post:
                replies.append(reply.status)
            return reply

    def intervene(path, body=None):
        if body is not None:
            if change == 'expire':
                monkeypatch.setattr(host.oidc_module, 'REAUTH_TTL_S', -1)
            elif change == 'revoke':
                access.revoke(site.state.root, idp.issuer, 'user-1', 'proj', actor='local-operator')
            else:
                host._set_policy(site, assurance='reauthenticate', gates={gate: 'reauthenticate'})
            sent.append((path, body['binding_digest'], owner._marker.is_file()))
        return request(path, body)

    monkeypatch.setattr(native_decision_owner, 'HTTPConnection', ObservedConnection)
    monkeypatch.setattr(owner, '_request', intervene)
    assert 'unknown' in select(shell, 'Confirm rejection')['title']
    assert 'unknown' in select(shell, 'Check journal again')['title']
    assert sent == [(RECORD, digest, True)] and owner.readback() is None
    assert replies == [status]
    if change != 'revoke':
        entry, = decision_audit(site)
        assert entry['status'] == status
        current = host._assurance(site, fresh, gate)
        assert (current['binding_digest'] != digest) == (change == 'policy')
        assert not current['reauth_ready']
    state = store.materialize()
    assert store.journal.read_bytes() == before and not state.decisions and not state.attempts


@pytest.mark.parametrize('change', ['expire', 'binding', 'remove'])
def test_outstanding_physical_challenge(site, idp, monkeypatch, change):
    fresh, auth = host._physical_signed(site, idp)
    gate = host._gate(site)
    host._set_policy(site, assurance='terminal', decision='physical')
    blocked_review(site, fresh)
    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    body = host._physical_decision(site, fresh, auth, gate)
    if change == 'expire':
        monkeypatch.setattr(host.oidc_module, 'WEBAUTHN_TTL_S', -1)
        expected = 'webauthn_challenge_missing'
    elif change == 'binding':
        other = host._decision_body(site, fresh, gate, decision='approved')
        assert other['binding_digest'] != body['binding_digest']
        body = dict(other, webauthn=body['webauthn'])
        expected = 'webauthn_challenge_mismatch'
    else:
        # Remove the key in another session so the pending session stays authenticated.
        peer = host.sign_in(site, idp)[0]
        url = f'/api/webauthn/binding?purpose=remove&credential_id={auth.credential_b64}'
        digest = host._json(host.request(site, 'GET', url, cookies=peer))['binding_digest']
        renewed, _ = host._reauthenticate(site, idp, peer, digest)
        removal = dict(credential_id=auth.credential_b64,
                       webauthn=host._physical_assertion(site, renewed, auth, digest))
        response = host._post_json(site, '/api/webauthn/credentials/remove', renewed, removal)
        assert response[0] == 201 and json.loads(response[2])['remaining'] == 0
        assert host.request(site, 'GET', '/api/session', cookies=fresh)[0] == 200
        expected = 'no_security_key'
    status, _, raw, _ = host._post_json(site, RECORD, fresh, body)
    assert status == 403 and host._error_code(raw) == expected, raw
    state = store.materialize()
    assert store.journal.read_bytes() == before and not state.decisions and not state.attempts
