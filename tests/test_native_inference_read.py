import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest

from ozagia import native_inference as ui, native_inference_read as loopback


@pytest.fixture
def demo():
    with ExitStack() as stack:
        controller = ui.demo_controller(stack)
        yield controller
    assert not controller.root.exists()


def rows(page):
    return {r['id']: r for r in page['rows']}


def test_review_cancel_back_and_order(demo, monkeypatch):
    monkeypatch.setattr(loopback, 'TCPServer', lambda *_: pytest.fail('listener before confirmation'))
    assert list(rows(demo.view())) == ['route', 'task', 'evidence', 'revision', 'catalog', 'settings',
                                       'budget', 'service', 'compare', 'read']
    demo.open('read')
    assert 'confirm' not in rows(demo.open('confirm'))
    assert 'reserve 0.60' in rows(demo.open('review'))['confirm']['detail']
    demo.open('cancel')
    demo.open('confirm')
    demo.open('review')
    assert demo.back()['focus'] == 'read'
    assert 'confirm' not in rows(demo.open('read'))
    demo.open('review')
    demo.stale = True
    assert 'blocked' in rows(demo.open('confirm'))
    demo.stale = False
    assert 'confirm' not in rows(demo.view())
    assert demo._owner().recover() == []


@pytest.mark.parametrize('action', ['task', 'revision', 'evidence', 'deployment:cloud/fast', 'deployment:edge/code'])
def test_only_automatic_question(demo, action):
    if action.startswith('deployment:'):
        demo.open('catalog')
        demo.open(action)
        demo.back()
    else:
        demo.open(action)
    assert 'review' not in rows(demo.open('read'))
    demo.open('confirm')
    assert not demo._owner().recover()


def test_one_loopback_post_after_reservation(demo, monkeypatch):
    calls = []
    request = loopback.HTTPConnection.request

    def record(client, method, path, body, headers):
        charge, = demo._owner().recover()
        calls.append((client.host, method, path, json.loads(body), headers, charge))
        return request(client, method, path, body, headers)

    monkeypatch.setattr(loopback.HTTPConnection, 'request', record)
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    demo.open('read')
    demo.open('review')
    result = rows(demo.open('confirm'))
    assert 'Atlas' in result['answer']['label']
    assert '9 input · 1 output' in result['answer']['detail']
    assert 'Held 0 · actual 0.20' in result['cap']['detail']
    demo.open('confirm')
    demo.back()
    assert 'review' not in rows(demo.open('read'))
    (host, method, path, body, headers, charge), = calls
    assert (host, method, path) == ('127.0.0.1', 'POST', '/v1/chat/completions')
    assert body == dict(model='edge/code', messages=[dict(role='user', content=loopback.PROMPT)],
                        max_tokens=4, stream=False)
    assert headers == {'Content-Type': 'application/json', 'X-Assignment': charge['id']}
    assert charge['budget_state'] == 'reserved' and charge['budget_amount'] == '0.6'
    assert demo._owner().recover()[0]['receipt']['actual_spend'] == '0.20'


def test_drop_reopen_validate_receipt_without_replay(demo, monkeypatch):
    demo.open('budget')
    demo.open('reserve')
    demo.back()
    assert 'blocked' in rows(demo.open('read'))
    demo.back()
    demo.open('budget')
    demo.open('recover')
    demo.back()
    demo.open('read')
    demo.open('reply')
    assert 'Drop reply' in rows(demo.open('review'))['confirm']['detail']
    held = rows(demo.open('confirm'))
    assert 'Held 0.6 · actual 0.20' in held['cap']['detail'] and 'answer' not in held
    monkeypatch.setattr(loopback, 'TCPServer', lambda *_: pytest.fail('replay'))
    reopened = ui._Demo(demo.root)
    assert 'recover' not in rows(reopened.open('budget'))
    reopened.back()
    reopened.open('read')
    path = demo.root / 'loopback-receipt.json'
    receipt = json.loads(path.read_text())
    path.unlink()
    assert 'lookup' in rows(reopened.open('lookup'))
    for change in [dict(assignment_id='other'), dict(actual_spend='0'), dict(usage={}), dict(principal='other')]:
        path.write_text(json.dumps(dict(receipt, **change)))
        assert 'lookup' in rows(reopened.open('lookup'))
    path.write_text(json.dumps(receipt))
    assert 'Held 0 · actual 0.40' in rows(reopened.open('lookup'))['cap']['detail']
    assert 'lookup' not in rows(reopened.open('lookup'))
    assert len(reopened._owner().recover()) == 2


@pytest.mark.parametrize('revoke', [False, True])
def test_replace_client_before_unknown_transition(demo, monkeypatch, revoke):
    # The endpoint has closed without a response. Kill the client before
    # assign() gets to convert the durable reservation to unknown.
    client = '''
import os, sys
from pathlib import Path
from http.client import RemoteDisconnected
from ozagia import native_inference as ui, native_inference_read as read
exchange = read._exchange
def interrupted(*args):
    try:
        return exchange(*args)
    except RemoteDisconnected:
        os._exit(23)
read._exchange = interrupted
demo = ui._Demo(Path(sys.argv[1]))
for action in ('read', 'reply', 'review', 'confirm'):
    demo.open(action)
'''
    assert subprocess.run([sys.executable, '-c', client, str(demo.root)], timeout=15).returncode == 23
    replacement = ui._Demo(demo.root)
    owner = replacement._owner()
    original, = owner.recover()
    assert original['state'] == original['budget_state'] == 'reserved'
    if revoke:
        assert owner.revoke(original['id'])
    monkeypatch.setattr(loopback, 'TCPServer', lambda *_: pytest.fail('replay'))
    monkeypatch.setattr(ui.LocalAssignmentOwner, 'assign', lambda *a, **kw: pytest.fail('new reservation'))
    assert 'resume-read' in rows(replacement.open('budget'))
    pending = rows(replacement.open('resume-read'))
    assert 'lookup' in pending and 'Held 0.6' in pending['cap']['detail']
    assert not {'answer', 'confirm', 'review'} & pending.keys()
    settled = rows(replacement.open('lookup'))
    assert ('answer' in settled) is not revoke
    assert ('revoked' in settled) is revoke
    assert 'Held 0 · actual 0.20' in settled['cap']['detail']
    (demo.root / 'loopback-receipt.json').unlink()
    again = ui._Demo(demo.root)
    assert 'resume-read' not in rows(again.open('budget'))
    again.back()
    assert rows(again.open('read'))['cap'] == settled['cap']
    assert loopback.run(demo.root, demo.policy, ui._CATALOG, drop=False).status == 'blocked'
    final, = owner.recover()
    assert final['id'] == original['id'] and final['budget_amount'] == '0.20'


def test_concurrent_confirmations_single_reservation(demo):
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: loopback.run(demo.root, demo.policy, ui._CATALOG, drop=False), range(2)))
    assert sorted(r.status for r in results) == ['blocked', 'completed']
    charge, = demo._owner().recover()
    assert charge['budget_amount'] == '0.20'


def test_concurrent_receipt_checks_settle_once(demo):
    result = loopback.run(demo.root, demo.policy, ui._CATALOG, drop=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: loopback.reconcile(demo.root, result.assignment_id), range(2)))
    charge, = demo._owner().recover()
    assert charge['id'] == result.assignment_id and charge['budget_state'] == 'completed'
    assert charge['budget_amount'] == '0.20'
    assert loopback.reconcile(demo.root, result.assignment_id).receipt == charge['receipt']
    assert demo._owner().recover() == [charge]


def test_ambiguous_or_truncated_readback_keeps_hold(demo):
    result = loopback.run(demo.root, demo.policy, ui._CATALOG, drop=True)
    path = demo.root / 'loopback-receipt.json'
    valid = path.read_bytes()
    for bad in (valid[:-1], b'{"read_only": false,' + valid[1:], valid.ljust(4097) + b'junk'):
        path.write_bytes(bad)
        assert loopback.reconcile(demo.root, result.assignment_id).status == 'unknown'
        charge, = demo._owner().recover()
        assert charge['budget_amount'] == '0.6' and charge['receipt'] is None
    path.write_bytes(valid)
    assert loopback.reconcile(demo.root, result.assignment_id).status == 'completed'
