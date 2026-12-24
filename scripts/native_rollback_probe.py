"""Installed-wheel probe; invoked only in the disposable rehearsal directory."""
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import ozagia
from ozagia.core import access
from ozagia.core.intent_assignment import LocalAssignmentOwner
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.gates import gate_status
from ozagia.core.project_registry import add_project

sys.path.append(str(Path.cwd()))
import test_console_oidc as host  # noqa: E402

GOAL = '/api/goal?project_id=proj&intent_id=goal'
POST = '/api/decision/record'


class Codes:
    def __setitem__(self, code, claims):
        assert code == 'code-1'
        Path('claims.json').write_text(json.dumps(claims))


def budget(stage):
    from ozagia.core.intent_assignment import Authority
    from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
    from ozagia.core.intent_routing import CatalogSnapshot, Deployment

    calls = Path('calls')

    def timeout(*args):
        with calls.open('a') as log:
            log.write('call\n')
        raise TimeoutError

    owner = LocalAssignmentOwner(Path('ledger.db'), timeout)
    if stage == 'clean':
        rule = IntentRule('budget_cap', 3, 'mandatory', Provenance('explicit', 'test'))
        model = Deployment('local', True, True, ('answer',), max_cost=3)
        result = owner.assign(authority=Authority('p', 'task', 'rev', True, True, True),
                              task='question', policy=resolve_policy([rule]),
                              catalog=CatalogSnapshot('cat', (model,)), capability='answer',
                              max_cost=3, ttl=60, enabled=True)
        assert result.status == 'unknown'
        Path('hold.json').write_text(json.dumps(owner.recover()))
    row, = owner.recover()
    assert row['state'] == 'unknown' and row['budget_amount'] == '3'
    assert [row] == json.loads(Path('hold.json').read_text())
    assert calls.read_text() == 'call\n'


def exercise(stage, site, idp, store):
    root = site.state.root
    saved = Path('checkpoint.json')
    journal = Path('checkpoint.bin')
    if stage == 'clean':
        for gate in ('first', 'second', 'pending'):
            host._gate(site, gate)
        for subject in ('reviewer', 'retired'):
            access.grant(root, idp.issuer, subject, 'proj', 'approver')
        receipts = []
    else:
        checkpoint = json.loads(saved.read_text())
        assert store.journal.read_bytes() == journal.read_bytes()
        assert access.read_registry(root) == checkpoint['registry']
        assert host.request(site, 'GET', GOAL, cookies=checkpoint['cookies'])[0] == 401
        receipts = checkpoint['receipts']
    cookies, _, _ = host.sign_in(site, idp, subject='reviewer')
    retired, _, _ = host.sign_in(site, idp, subject='retired')
    response = host.request(site, 'GET', GOAL, cookies=cookies)
    assert response[0] == 200
    view = host._json(response)
    assert view['role'] == 'approver' and view['writes'] == (stage != 'rollback')
    assert view['console_writes'] == view['writes']
    assert len(view['decisions']) == len(receipts)
    assert view['cursor'] == store.materialize().cursor
    assert host.request(site, 'GET', GOAL, cookies=retired)[0] == (403 if stage == 'rollback' else 200)
    before = store.materialize().cursor
    if stage == 'upgrade':
        from ozagia.native_workspace import decision_queue
        assert {r['id'] for r in decision_queue(root.parent, 'proj')['rows']} == {'second', 'pending'}
        duplicate = host._post_json(site, POST, cookies, checkpoint['request'])
        assert duplicate[0] == 201 and host._json(duplicate)['duplicate'] is True
        assert host._json(duplicate)['record_id'] == receipts[0]
        assert store.journal.read_bytes() == journal.read_bytes()
        access.revoke(root, idp.issuer, 'retired', 'proj', actor='local-operator')
        assert host.request(site, 'GET', GOAL, cookies=retired)[0] == 403
    gate = {'clean': 'first', 'upgrade': 'second', 'rollback': 'pending'}[stage]
    body = host._decision_body(site, cookies, gate, key=gate)
    result = host._post_json(site, POST, cookies, body)
    if stage == 'rollback':
        assert result[0] == 403
        assert host._post_json(site, POST, cookies, checkpoint['request'])[0] == 403
        assert store.journal.read_bytes() == journal.read_bytes()
        assert access.read_registry(root) == checkpoint['registry']
    else:
        assert result[0] == 201
        receipts.append(host._json(result)['record_id'])
        saved.write_text(json.dumps(dict(receipts=receipts, request=body, cookies=cookies,
                                         registry=access.read_registry(root))))
        journal.write_bytes(store.journal.read_bytes())
    state = store.materialize()
    assert state.cursor == before + int(stage != 'rollback')
    assert list(state.decisions) == receipts and not state.attempts
    for key, receipt in zip(('first', 'second'), receipts):
        record = state.idempotency[key]
        assert record.record_id == receipt and record.actor == f'oidc:reviewer@{idp.issuer}'
        assert record.payload['gate_id'] == key and gate_status(store, 'goal', key).status == 'rejected'
    assert gate_status(store, 'goal', 'pending').status == 'pending'
    print(stage, 'cursor', state.cursor, 'decisions', len(receipts), 'writes', view['writes'],
          'POST', result[0], 'held 3, driver calls 1')


def main(stage, issuer):
    assert Path(sys.prefix) == Path.cwd() / 'env'
    assert Path(ozagia.__file__).is_relative_to(sys.prefix)
    native = stage == 'upgrade'
    assert (find_spec('ozagia.native_workspace') is not None) == native
    assert Path('env/bin/ozagia-workspace').exists() == native
    root = Path.cwd() / 'repo'
    if stage == 'clean':
        root.mkdir()
        add_project(root.parent, 'proj', 'Project', root)
    store = OutcomeStore(root)
    if stage == 'clean':
        store.submit_intent('Example', intent_id='goal')
        store.link_project('goal', 'proj', primary=True)
    budget(stage)
    config = host.OidcConfig(issuer=issuer, client_id=host.CLIENT_ID, client_secret=host.SECRET,
                             redirect_uri=host.ORIGIN + '/auth/callback', allow_loopback_http=True)
    config.discover()
    with host.console.create_server(
        root, port=0, ui='next', oidc=host.OidcClient(config), public_url=host.ORIGIN,
        projects=[host.ProjectRegistration('proj', 'Project', root)], manage_registry=False,
        allow_remote_writes=stage != 'rollback',
    ) as site:
        thread = threading.Thread(target=site.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            exercise(stage, site, SimpleNamespace(issuer=issuer, codes=Codes()), store)
        finally:
            site.shutdown()
            thread.join()


if __name__ == '__main__':
    main(*sys.argv[1:])
