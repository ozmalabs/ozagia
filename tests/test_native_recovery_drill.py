"""N2/N8: disposable loopback owners, one real journal, read-only Rust projection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import RemoteDisconnected
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

import test_console_oidc as host
from test_console_oidc import idp as idp
from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.gates import gate_status
from ozagia.core.project_registry import add_project
from ozagia.intent_views import project_intent_views


SPAWN = multiprocessing.get_context('spawn')
RECORD = '/api/decision/record'
LOST = 73


def _serve(root, issuer, pipe, barrier, readonly):
    config = host.OidcConfig(issuer=issuer, client_id=host.CLIENT_ID, client_secret=host.SECRET,
                             redirect_uri=host.ORIGIN + '/auth/callback', allow_loopback_http=True)
    config.discover()
    server = host.console.create_server(
        root, port=0, ui='next', oidc=host.OidcClient(config), public_url=host.ORIGIN,
        projects=[host.ProjectRegistration('proj', 'Project', root)], manage_registry=False,
        allow_remote_writes=not readonly)
    if barrier is not None:
        append = OutcomeStore.record_decision
        send = host.console._ConsoleHandler.send_response

        def race(self, *args, **kwargs):
            barrier.wait(timeout=4)  # both have passed preview and pending checks
            return append(self, *args, **kwargs)

        def drop_success(self, code, *args, **kwargs):
            if self.path == RECORD and code == 201:
                os._exit(LOST)  # before even the HTTP status line
            return send(self, code, *args, **kwargs)

        OutcomeStore.record_decision = race
        host.console._ConsoleHandler.send_response = drop_success
    pipe.send(server.server_address)
    server.serve_forever()


@contextmanager
def _owner(root, idp, barrier=None, *, readonly=False):
    reader, writer = SPAWN.Pipe(duplex=False)
    process = SPAWN.Process(target=_serve, args=(root, idp.issuer, writer, barrier, readonly))
    process.start()
    writer.close()
    try:
        assert reader.poll(15), 'console did not start'
        yield SimpleNamespace(server_address=reader.recv(), state=SimpleNamespace(root=root),
                              process=process)
    finally:
        reader.close()
        if process.is_alive():
            process.terminate()
        process.join(5)
        if process.is_alive():
            process.kill()
            process.join(5)
        assert not process.is_alive()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    add_project(tmp_path, 'proj', 'Project', root)
    store = OutcomeStore(root)
    store.submit_intent('Private prompt', intent_id='goal')
    store.link_project('goal', 'proj', primary=True)
    store.record_gate('goal', 'review-live', required=False, target='private target',
                      revision_hash=store.materialize().intent('goal').revision_hash,
                      policy_version='1')
    return root


def _submit(client):
    site, cookies, body, csrf = client
    try:
        return host._post_json(site, RECORD, cookies, body, csrf=csrf)
    except RemoteDisconnected:
        return None


def test_race_crash_reconcile_retire_and_rollback(project, idp):
    store = OutcomeStore(project)
    before = store.materialize().cursor
    barrier = SPAWN.Barrier(2)
    with _owner(project, idp, barrier) as a, _owner(project, idp, barrier) as b:
        clients = []
        for server, subject in [(a, 'first'), (b, 'second')]:
            cookies = host._signed(server, idp, subject=subject)
            body = host._decision_body(server, cookies, 'review-live', key=subject)
            clients.append((server, cookies, body, host._csrf(server, cookies)))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_submit, clients))
        assert results.count(None) == 1, results
        winner = results.index(None)
        conflict = results[1 - winner]
        assert conflict[0] == 409 and host._json(conflict)['error']['code'] == 'project_decision_conflict'
        dead, old_cookies, original, old_csrf = clients[winner]
        dead.process.join(5)
        assert dead.process.exitcode == LOST
        assert clients[1 - winner][0].process.is_alive()

    state = store.materialize()
    assert state.cursor == before + 1 and not state.attempts
    key = original['idempotency_key']
    record = state.idempotency[key]
    assert list(state.decisions) == [record.record_id]
    assert record.actor == f'oidc:{key}@{idp.issuer}'
    assert record.intent_id == original['intent_id']
    for field in ('gate_id', 'revision_hash', 'decision', 'detail'):
        assert record.payload[field] == original[field]
    assert gate_status(store, 'goal', 'review-live').status == 'rejected'
    committed = store.journal.read_bytes()

    with _owner(project, idp) as fresh:
        assert _submit((fresh, old_cookies, original, old_csrf))[0] == 401
        cookies, _, _ = host.sign_in(fresh, idp, subject=key)
        retry = host._post_json(fresh, RECORD, cookies, original)
        assert retry[0] == 201 and host._json(retry)['duplicate'] is True
        assert host._json(retry)['record_id'] == record.record_id
        changed = dict(original, detail='different')
        assert host._post_json(fresh, RECORD, cookies, changed)[0] == 409
        assert store.journal.read_bytes() == committed

        # Exercise retirement on a genuinely pending gate, independent of duplicate handling.
        pending = host._gate(fresh, 'next-review')
        delayed = host._decision_body(fresh, cookies, pending, key='delayed')
        csrf = host._csrf(fresh, cookies)
        baseline = store.journal.read_bytes()
        access.revoke(project, idp.issuer, key, 'proj', actor='local-operator')
        assert _submit((fresh, cookies, delayed, csrf))[0] in (403, 404)
        assert store.journal.read_bytes() == baseline

    with _owner(project, idp) as restarted:
        revoked, _, _ = host.sign_in(restarted, idp, subject=key)
        assert host._post_json(restarted, RECORD, revoked, delayed)[0] in (403, 404)
        assert store.journal.read_bytes() == baseline

    with _owner(project, idp, readonly=True) as rollback:
        other = clients[1 - winner][2]['idempotency_key']
        cookies, _, _ = host.sign_in(rollback, idp, subject=other)
        reviewed = host._decision_body(rollback, cookies, pending, key='after-rollback')
        assert host._post_json(rollback, RECORD, cookies, reviewed)[0] == 403
    assert store.journal.read_bytes() == baseline
    assert gate_status(store, 'goal', pending).status == 'pending'
    assert not store.materialize().attempts


@pytest.mark.skipif(not os.getenv('OZAGIA_DRILL_RUST'), reason='opt in to offline Cargo build')
def test_real_pending_snapshot_ratatui_parity(project, tmp_path):
    from ozagia.native_workspace import decision_queue
    repo = Path(__file__).resolve().parents[1]
    store = OutcomeStore(project)
    before = store.journal.read_bytes()
    row, = decision_queue(project.parent, 'proj')['rows']
    state = store.read_snapshot()
    revision = state.intent(state.gates[row['id']].intent_id).revision
    assert f'Revision {revision} · Pending' in row['detail']
    spec = json.loads((repo / 'tests/fixtures/intent_u1.json').read_text())
    spec.update(target=row['id'], revision=str(revision))
    path = tmp_path / 'decision.json'
    for case, expected in [('admitted_for_presentation', True), ('unresolved_read_only', False)]:
        spec['cases']['admitted_for_presentation'] = spec['cases'][case]
        path.write_text(json.dumps(spec))
        python = project_intent_views(spec, 'ratatui')
        rust = json.loads(subprocess.check_output([
            'cargo', 'run', '--offline', '--locked', '--quiet', '--manifest-path',
            repo / 'rust/noncore/intent-host/Cargo.toml', '--target-dir', tmp_path / 'build',
            '--', path], timeout=180))
        rendered = rust.pop('rendered')
        assert rust == {k: v for k, v in python.items() if k != 'context'}
        assert rust['admitted_for_presentation'] is expected and rust['writable'] is False
        assert f"Target: {row['id']}" in rendered and f'Revision: {revision}' in rendered
        assert ('Presentation: admitted' if expected else 'Presentation: not admitted') in rendered
        assert 'Read only · no effects' in rendered
    assert store.journal.read_bytes() == before
