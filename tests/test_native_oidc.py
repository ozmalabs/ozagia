"""Two independent sign-ins review the same disposable native decision."""
import json
import os
from pathlib import Path
import select as io_select
import subprocess
from types import SimpleNamespace

import pytest

import test_console_oidc as host
from test_console_oidc import idp as idp, site as site
from test_native_decision_owner import review, select, workspace
from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore


@pytest.fixture
def http_pair(site, idp):
    first = host._signed(site, idp)
    second = host.sign_in(site, idp)[0]

    def logout():
        response = host._post_json(site, '/auth/logout', first, {})
        assert response[0] == 200
        assert host.cookie_value(response[3], host.console.SESSION_COOKIE) == ''

    return SimpleNamespace(site=site, issuer=idp.issuer, subject='user-1',
                           cookies=(first, second), logout=logout)


# Use the web project's installed Playwright, without fetching any packages.
_BROWSER = r'''
const {chromium} = require('playwright');
const {createInterface} = require('node:readline');
const [origin, cookie] = process.argv.slice(1);
(async () => {
  const browser = await chromium.launch({args: ['--disable-background-networking']});
  try {
    const pages = [];
    const sessions = [];
    for (let i = 0; i < 2; ++i) {
      const context = await browser.newContext();
      const page = await context.newPage();
      pages.push(page);
      await page.goto(origin + '/auth/login?return=/api/session');
      if (page.url() !== origin + '/api/session') throw Error('login failed');
      sessions.push((await context.cookies(origin)).find(c => c.name === cookie).value);
    }
    console.log(JSON.stringify(sessions));
    for await (const command of createInterface({input: process.stdin})) {
      if (command === 'logout') {
        const status = await pages[0].evaluate(async header => {
          const {csrf} = await (await fetch('/api/session')).json();
          return (await fetch('/auth/logout', {method: 'POST', body: '{}',
            headers: {'Content-Type': 'application/json', [header]: csrf}})).status;
        }, process.argv[3]);
        console.log(JSON.stringify(status));
      } else if (command === 'roles') {
        console.log(JSON.stringify(await Promise.all(pages.map(page => page.evaluate(async () => {
          const r = await fetch('/api/session');
          return r.ok ? (await r.json()).roles.proj : r.status;
        })))));
      }
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
'''


@pytest.fixture
def browser_pair(tmp_path, monkeypatch):
    from dataclasses import replace
    from web.e2e import serve_oidc_fixture as provider

    server, issuer = provider.start_idp(host.ORIGIN)
    try:
        # Bind port zero first, then configure the callback for the actual listener.
        site, thread = host._site(tmp_path, SimpleNamespace(issuer=issuer), monkeypatch)
        try:
            origin = f'http://127.0.0.1:{site.server_port}'
            config = host.OidcConfig(issuer=issuer, client_id=provider.CLIENT_ID,
                                     client_secret='e2e-secret', redirect_uri=origin + '/auth/callback',
                                     allow_loopback_http=True)
            config.discover()
            site.state = replace(site.state, public_origin=origin, oidc=host.OidcClient(config))
            access.grant(site.state.root, issuer, provider.SUBJECT, 'proj', 'approver')
            name = host.console.SESSION_COOKIE
            with subprocess.Popen(['node', '-e', _BROWSER, origin, name, host.console.CSRF_HEADER],
                                  cwd=Path(__file__).resolve().parents[1] / 'web', text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as node:
                def command(value=None):
                    if value:
                        print(value, file=node.stdin, flush=True)
                    if not io_select.select([node.stdout], [], [], 45)[0]:
                        pytest.fail('Chromium did not respond within 45 seconds')
                    return json.loads(node.stdout.readline())

                def logout():
                    assert command('logout') == 200

                try:
                    cookies = tuple({name: value} for value in command())
                    yield SimpleNamespace(site=site, issuer=issuer, subject=provider.SUBJECT,
                                          cookies=cookies, logout=logout, roles=lambda: command('roles'))
                finally:
                    node.stdin.close()
                    try:
                        node.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        node.kill()
                        raise
                    assert node.returncode == 0
        finally:
            site.shutdown()
            site.server_close()
            thread.join(timeout=3)
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize('pair', ['http_pair', pytest.param('browser_pair', marks=pytest.mark.skipif(
    os.getenv('OZAGIA_NATIVE_OIDC_BROWSER') != '1', reason='needs web Playwright and Chromium'))])
@pytest.mark.parametrize('change', ['logout', 'downgrade'])
def test_change_between_review_and_confirmation(request, pair, change):
    clients = request.getfixturevalue(pair)
    site = clients.site
    first, second = clients.cookies
    assert first != second and host._csrf(site, first) != host._csrf(site, second)
    gate = host._gate(site)
    digest = host._assurance(site, first, gate)['binding_digest']
    a, b = [workspace(site, cookies) for cookies in clients.cookies]
    for owner, shell in (a, b):
        assert digest in str(review(shell))
    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    if change == 'logout':
        clients.logout()
        assert host.request(site, 'GET', '/api/session', cookies=first)[0] == 401
        expected = [401, 'approver']
    else:
        access.grant(site.state.root, clients.issuer, clients.subject, 'proj', 'viewer')
        expected = ['viewer', 'viewer']
    if pair == 'browser_pair':
        assert clients.roles() == expected
    for cookies, role in zip(clients.cookies, expected):
        if role != 401:
            session = host._json(host.request(site, 'GET', '/api/session', cookies=cookies))
            assert session['roles']['proj'] == role and session['principal']['subject'] == clients.subject

    def refused(client):
        owner, shell = client
        confirm = shell.current['rows'][1]['id']
        assert 'unavailable' in select(shell, 'Confirm rejection')['title']
        with pytest.raises(ValueError):
            shell.open(confirm)
        assert not owner._marker.exists() and owner.readback() is None
        assert store.journal.read_bytes() == before and not store.materialize().decisions

    refused(a)
    if change == 'downgrade':
        # Restoring authority must not revive the other browser's prior review.
        access.grant(site.state.root, clients.issuer, clients.subject, 'proj', 'approver')
        refused(b)
        b = workspace(site, second)
        review(b[1])
    assert 'verified' in select(b[1], 'Confirm rejection')['title']
    state = store.materialize()
    decision, = state.decisions.values()
    assert decision.actor == f'oidc:{clients.subject}@{clients.issuer}'
    assert decision.payload['decision'] == 'rejected' and not state.attempts
    assert b[0].readback() == decision.record_id and a[0].readback() is None
    audit = (site.state.root / '.ozagia/access/audit.jsonl').read_text().splitlines()
    entry, = [row for row in map(json.loads, audit) if row['route'] == '/api/decision/record']
    assert entry['status'] == 201 and entry['binding_digest'] == digest
