"""Exercise native selection through the real OIDC fixture and console HTTP owner."""
import json
import os

import pytest

import test_console_oidc as host
from test_console_oidc import idp as idp, site as site, readonly_site as readonly_site
from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.native_decision_owner import DecisionOwner
from ozagia.native_navigation import Workspace


def workspace(site, cookies):
    owner = DecisionOwner(site, 'proj', cookies[host.console.SESSION_COOKIE])
    return owner, Workspace({}, 'Disposable OIDC', factories={'decisions': owner}, demo=True)


def select(shell, label):
    row, = [r for r in shell.current['rows'] if r['label'] == label]
    return shell.open(row['id'])


def review(shell):
    select(shell, 'Needs you')
    select(shell, 'goal · gate-review')
    view = select(shell, 'Review rejection')
    assert [r['label'] for r in view['rows']] == ['Cancel', 'Confirm rejection']
    return view


def test_exact_review_and_journal(site, idp):
    cookies = host._signed(site, idp)
    digest = host._assurance(site, cookies, host._gate(site))['binding_digest']
    owner, shell = workspace(site, cookies)
    view = review(shell)
    assert digest in str(view) and 'console-review' in str(view)
    assert owner._session_id not in str(view) and owner._csrf not in str(view)
    old = view['rows'][1]['id']
    select(shell, 'Cancel')
    with pytest.raises(ValueError):
        shell.open(old)
    select(shell, 'goal · gate-review')
    select(shell, 'Review rejection')
    assert not OutcomeStore(site.state.root).materialize().decisions
    assert 'verified' in select(shell, 'Confirm rejection')['title']
    state = OutcomeStore(site.state.root).materialize()
    record, = state.decisions.values()
    assert not state.attempts and owner.readback() == record.record_id
    assert record.actor == f'oidc:user-1@{idp.issuer}' and record.payload['decision'] == 'rejected'
    audit = (site.state.root / '.ozagia/access/audit.jsonl').read_text().splitlines()
    entry, = [json.loads(line) for line in audit if json.loads(line)['route'] == '/api/decision/record']
    assert entry['status'] == 201 and entry['binding_digest'] == digest


@pytest.mark.parametrize('change', ['revision', 'policy', 'revoke', 'regrant', 'disarm', 'expired'])
def test_stale_or_disarmed(site, idp, monkeypatch, change):
    cookies = host._signed(site, idp)
    gate = host._gate(site)
    if change == 'expired':
        host._set_policy(site, assurance='reauthenticate', decision='reauthenticate')
        digest = host._assurance(site, cookies, gate)['binding_digest']
        cookies, _ = host._reauthenticate(site, idp, cookies, digest)
    owner, shell = workspace(site, cookies)
    review(shell)
    store = OutcomeStore(site.state.root)
    if change == 'revision':
        store.revise_intent('goal', 'Changed', reason='scope', expected_revision=1)
    elif change == 'policy':
        host._set_policy(site, assurance='reauthenticate', decision='reauthenticate')
    elif change in ('revoke', 'regrant'):
        access.revoke(site.state.root, idp.issuer, 'user-1', 'proj', actor='local-operator')
        if change == 'regrant':
            access.grant(site.state.root, idp.issuer, 'user-1', 'proj', 'approver')
    elif change == 'expired':
        monkeypatch.setattr(host.oidc_module, 'REAUTH_TTL_S', -1)
    else:
        owner.disarm()
    before = store.journal.read_bytes()
    assert 'unavailable' in select(shell, 'Confirm rejection')['title']
    assert not store.materialize().decisions and store.journal.read_bytes() == before
    assert owner._submitted is None


@pytest.mark.parametrize('after_append', [True, False])
def test_lost_response_never_retries(site, idp, monkeypatch, after_append):
    host._gate(site)
    owner, shell = workspace(site, host._signed(site, idp))
    review(shell)
    calls = []
    send = owner._request

    def drop(path, body=None):
        if body is None:
            return send(path)
        calls.append(path)
        if after_append:
            send(path, body)
        raise TimeoutError('private failure')

    monkeypatch.setattr(owner, '_request', drop)
    expected = 'verified' if after_append else 'unknown'
    assert expected in select(shell, 'Confirm rejection')['title']
    assert expected in select(shell, 'Check journal again')['title']
    assert expected in shell.browse('decisions')['title']
    assert calls == ['/api/decision/record']
    assert len(OutcomeStore(site.state.root).materialize().decisions) == int(after_append)
    access.revoke(site.state.root, idp.issuer, 'user-1', 'proj', actor='local-operator')
    assert owner.readback() is None and 'unknown' in select(shell, 'Check journal again')['title']


def test_read_only(readonly_site, idp):
    with pytest.raises(ValueError):
        workspace(readonly_site, host._signed(readonly_site, idp))


def test_unknown_then_verified_after_read_recovers(site, idp, monkeypatch):
    host._gate(site)
    owner, shell = workspace(site, host._signed(site, idp))
    review(shell)
    send = owner._request

    with monkeypatch.context() as patch:
        def unavailable():
            raise ConnectionError

        def interrupt(path, body=None):
            reply = send(path, body)
            if body is not None:
                patch.setattr(owner, '_authorize', unavailable)
                raise TimeoutError
            return reply

        patch.setattr(owner, '_request', interrupt)
        assert 'unknown' in select(shell, 'Confirm rejection')['title']
    owner.disarm()
    store = OutcomeStore(site.state.root)
    journal = store.journal.read_bytes()
    assert 'verified' in select(shell, 'Check journal again')['title']
    assert store.journal.read_bytes() == journal and len(store.materialize().decisions) == 1


def test_competing_operator_cannot_supply_our_receipt(site, idp, monkeypatch):
    host._gate(site)
    other = host._signed(site, idp, subject='other')
    owner, shell = workspace(site, host._signed(site, idp))
    review(shell)
    send = owner._request

    def race(path, body=None):
        if body is not None:
            assert host._post_json(site, path, other, body)[0] == 201
        return send(path, body)

    monkeypatch.setattr(owner, '_request', race)
    assert 'unknown' in select(shell, 'Confirm rejection')['title']
    decision, = OutcomeStore(site.state.root).materialize().decisions.values()
    assert decision.actor == f'oidc:other@{idp.issuer}' and owner.readback() is None


def test_back_and_reentry_cancel_review(site, idp):
    host._gate(site)
    owner, shell = workspace(site, host._signed(site, idp))
    confirm = review(shell)['rows'][1]['id']
    assert 'Needs you' in shell.back()['title']
    with pytest.raises(ValueError):
        shell.open(confirm)
    select(shell, 'goal · gate-review')
    select(shell, 'Review rejection')
    shell.home()
    assert 'Confirm' not in str(select(shell, 'Needs you'))
    assert owner.readback() is None and not OutcomeStore(site.state.root).materialize().decisions


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs SDK + Qt display')
def test_qt_decision(site, idp):
    from ozagia.native_host import _run
    host._gate(site)
    owner, shell = workspace(site, host._signed(site, idp))
    result = _run(shell.current, shell.open, shell.back,
                  keys=iter(['space', 'space', 'tab-space', 'tab-space', 'render']))
    assert result['surface'] == 'qt' and 'verified' in shell.current['title']
    assert owner.readback() == OutcomeStore(site.state.root).materialize().records[-1].record_id
