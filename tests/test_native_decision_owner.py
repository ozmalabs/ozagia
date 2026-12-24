"""Exercise native selection through the real OIDC fixture and console HTTP owner."""
import json
import multiprocessing
import os
import threading
from types import SimpleNamespace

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
    assert workspace(site, host.sign_in(site, idp)[0])[0].readback() is None
    assert workspace(site, other)[0].readback() is None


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


def _crashing_host(root, issuer, pipe, after_append):
    config = host.OidcConfig(issuer=issuer, client_id=host.CLIENT_ID, client_secret=host.SECRET,
                             redirect_uri='http://127.0.0.1:9/auth/callback', allow_loopback_http=True)
    config.discover()
    server = host.console.create_server(
        root, port=0, ui='next', oidc=host.OidcClient(config), public_url='http://127.0.0.1:9',
        projects=[host.ProjectRegistration('proj', 'Project', root)], manage_registry=False,
        allow_remote_writes=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    pipe.send(server.server_address)
    owner, shell = workspace(server, pipe.recv())
    review(shell)
    request = owner._request

    def crash(path, body=None):
        if body is None:
            return request(path)
        assert owner._marker.is_file()
        if after_append:
            request(path, body)
        os._exit(42)

    owner._request = crash
    select(shell, 'Confirm rejection')


@pytest.mark.parametrize('after_append', [False, True])
def test_process_loss(site, idp, after_append, monkeypatch):
    host._gate(site)
    ctx = multiprocessing.get_context('spawn')
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_crashing_host, args=(site.state.root, idp.issuer, child, after_append))
    process.start()
    try:
        assert parent.poll(15)
        remote = SimpleNamespace(server_address=parent.recv(), state=site.state)
        cookies = host._signed(remote, idp)
        parent.send(cookies)
        process.join(20)
        assert process.exitcode == 42
    finally:
        if process.is_alive():
            process.kill()
            process.join()
        parent.close()
        child.close()

    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    original = DecisionOwner._request

    def read_only(self, path, body=None):
        if body is not None:
            pytest.fail('replayed a submission after restart')
        return original(self, path)

    monkeypatch.setattr(DecisionOwner, '_request', read_only)
    owner, shell = workspace(site, host.sign_in(site, idp)[0])
    assert not owner._armed
    raw = owner._marker.read_text()
    assert cookies[host.console.SESSION_COOKIE] not in raw
    assert set(json.loads(raw)) == {'schema', 'key', 'policy', 'digest'}
    assert owner._marker.stat().st_mode & 0o777 == 0o600
    expected = 'verified' if after_append else 'unknown'
    assert expected in select(shell, 'Needs you')['title']
    assert expected in select(shell, 'Check journal again')['title']
    assert expected in owner().view()['title']
    decisions = list(store.materialize().decisions.values())
    assert len(decisions) == int(after_append)
    assert owner.readback() == (decisions[0].record_id if after_append else None)
    assert store.journal.read_bytes() == before


def test_recovery_checks_identity_and_grant_epoch(site, idp):
    host._gate(site)
    other = host._signed(site, idp, subject='other')
    cookies = host._signed(site, idp)
    owner, shell = workspace(site, cookies)
    review(shell)
    select(shell, 'Confirm rejection')
    raw = owner._marker.read_text()
    assert all(value not in raw for value in (owner._session_id, owner._csrf, owner._actor, host.SECRET))
    receipt = owner.readback()
    assert receipt and workspace(site, host.sign_in(site, idp)[0])[0].readback() == receipt
    stranger, _ = workspace(site, other)
    assert stranger.readback() is None and receipt not in str(stranger().view())
    access.revoke(site.state.root, idp.issuer, 'user-1', 'proj', actor='local-operator')
    with pytest.raises(ValueError):
        workspace(site, cookies)
    restored, _ = workspace(site, host._signed(site, idp))
    assert restored.readback() is None and 'unknown' in restored().view()['title']


def test_bad_marker_never_rearms(site, idp):
    host._gate(site)
    cookies = host._signed(site, idp)
    owner, shell = workspace(site, cookies)
    review(shell)
    select(shell, 'Confirm rejection')
    marker = owner._marker
    raw = marker.read_bytes()
    for bad in (b'', b'{', b'x' * 1025, raw + b' ', raw.replace(b'v1', b'v2'),
                json.dumps(dict(json.loads(raw), digest='0' * 64)).encode()):
        marker.write_bytes(bad)
        recovered, _ = workspace(site, cookies)
        assert recovered.readback() is None and 'unknown' in recovered().view()['title']
    marker.write_bytes(raw)
    marker.chmod(0o644)
    assert 'unknown' in workspace(site, cookies)[0]().view()['title']
    marker.unlink()
    marker.symlink_to('missing')
    assert 'unknown' in workspace(site, cookies)[0]().view()['title']


def test_recovery_after_revision_change(site, idp):
    host._gate(site)
    cookies = host._signed(site, idp)
    owner, shell = workspace(site, cookies)
    review(shell)
    select(shell, 'Confirm rejection')
    assert owner.readback()
    store = OutcomeStore(site.state.root)
    store.revise_intent('goal', 'Changed', reason='scope', expected_revision=1)
    before = store.journal.read_bytes()
    recovered, _ = workspace(site, cookies)
    assert recovered.readback() is None and 'unknown' in recovered().view()['title']
    assert before == store.journal.read_bytes()


@pytest.mark.parametrize('fail_sync', [False, True])
def test_preexisting_owner_cannot_bypass_reservation(site, idp, monkeypatch, fail_sync):
    host._gate(site)
    cookies = host._signed(site, idp)
    first, shell = workspace(site, cookies)
    second, other = workspace(site, cookies)
    review(shell)
    review(other)
    posts = []
    request = DecisionOwner._request

    def interrupt(self, path, body=None):
        if body is not None:
            posts.append(path)
            raise TimeoutError
        return request(self, path)

    monkeypatch.setattr(DecisionOwner, '_request', interrupt)
    if fail_sync:
        def fail(fd):
            raise OSError('sync failed')

        monkeypatch.setattr(os, 'fsync', fail)
    select(shell, 'Confirm rejection')
    raw = first._marker.read_bytes()
    assert 'unavailable' in select(other, 'Confirm rejection')['title']
    assert second._marker.read_bytes() == raw and not second._armed
    assert posts == ([] if fail_sync else ['/api/decision/record'])
    assert not OutcomeStore(site.state.root).materialize().decisions


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs SDK + Qt display')
def test_qt_decision(site, idp):
    from ozagia.native_host import _run
    host._gate(site)
    owner, shell = workspace(site, host._signed(site, idp))
    result = _run(shell.current, shell.open, shell.back,
                  keys=iter(['space', 'space', 'tab-space', 'tab-space', 'render']))
    assert result['surface'] == 'qt' and 'verified' in shell.current['title']
    assert owner.readback() == OutcomeStore(site.state.root).materialize().records[-1].record_id
