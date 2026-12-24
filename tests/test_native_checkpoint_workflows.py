import json
from contextlib import ExitStack

import pytest

from ozagia import native_sessions_fixture as fixture
from ozagia.native_sessions import demo_controller
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def ui():
    with ExitStack() as stack:
        yield demo_controller(stack)


def key(page, prefix):
    match, = [row['id'] for row in page['rows'] if row['id'].startswith(prefix)]
    return match


def start(ui, request='Total ledger'):
    assert 'Total ledger' in ui.open('start')['input']['label']
    return ui.open(key(ui.submit(request), 'confirm:'))


def pause(ui):
    running = start(ui)
    assert 'read · ledger.txt' in str(running)
    ui.open(key(running, 'checkpoint:'))
    return ui.bridge.owner_root / f'{ui.session}.json'


def resume(ui):
    return ui.open(key(ui.open('resume'), 'confirm:'))


def test_native_workspace_ledger():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        page = shell.browse('sessions')

        def choose(page, label):
            row, = [r for r in page['rows'] if r['label'] == label]
            return shell.open(row['id'])

        assert 'Total ledger' in str(choose(page, 'Start session'))
        review = shell.submit('Total ledger')
        running = shell.open(review['rows'][0]['id'])
        paused = choose(running, 'Allow once and checkpoint')
        review = choose(paused, 'Restore checkpoint and continue')
        assert '3/6 entries · 100 balance' in str(review)
        running = choose(review, 'Confirm')
        assert '6/6 entries · 155 balance' in str(choose(running, 'Allow once'))


def test_ledger_restores_suffix_only(ui, monkeypatch):
    calls = []
    balance = fixture._balance

    def track(entries, start, end, value):
        calls.append((start, end, value))
        return balance(entries, start, end, value)

    monkeypatch.setattr(fixture, '_balance', track)
    (ui.bridge.owner_root / 'ledger.txt').write_text('-7\n+2\n5\n-8\n1\n')
    path = pause(ui)
    saved = json.loads(path.read_text())['checkpoint']
    assert saved['task'] == 'ledger' and saved['balance'] == -5
    sid = ui.session
    ui = ui.reopen(restart=True)
    ui.open(sid)
    review = ui.open('resume')
    assert 'ledger.txt' in str(review) and 'fresh read consent' in str(review) and 'input' not in review
    running = ui.open(key(review, 'confirm:'))
    assert 'read · ledger.txt' in str(running) and 'checkpoint:' not in str(running)
    assert ui.open('allow:' + saved['turn']) == running and calls == [(0, 2, 0)]
    ui.open(key(running, 'allow:'))
    assert calls == [(0, 2, 0), (2, 5, -5)]
    record = json.loads(path.read_text())
    assert record['ledger_result'] == dict(source=saved['turn'], cursor=5, balance=-7)
    assert 'checkpoint' not in record and 'grammar_result' not in record
    assert 'Restore checkpoint' not in str(ui.reopen(restart=True).open(sid))


def test_deny_after_restart_never_reads(ui, monkeypatch):
    path = pause(ui)
    sid = ui.session
    ui = ui.reopen(restart=True)
    reads = []
    monkeypatch.setattr(ui.bridge.server.service, '_read_input', reads.append)
    ui.open(sid)
    page = ui.open(key(resume(ui), 'deny:'))
    assert 'ledger.txt was not read' in str(page) and not reads
    record = json.loads(path.read_text())
    assert 'checkpoint' not in record and 'ledger_result' not in record


@pytest.mark.parametrize('change', ['task', 'version', 'cursor', 'balance'])
def test_changed_checkpoint_rejected(ui, change):
    path = pause(ui)
    handle = key(ui.open('resume'), 'confirm:')
    record = json.loads(path.read_text())
    record['checkpoint'][change] = {'task': '../../outside', 'version': 2, 'cursor': -1, 'balance': 999}[change]
    path.write_text(json.dumps(record))
    assert 'unavailable' in ui.open(handle)['title']
    assert 'Restore checkpoint' not in str(ui.view())
    assert json.loads(path.read_text()) == record


def test_replaced_after_confirmation(ui):
    path = pause(ui)
    page = resume(ui)
    (path.parent / 'ledger.txt').write_text('1\n2\n')
    assert 'Sandbox read unavailable' in str(ui.open(key(page, 'allow:')))
    assert 'ledger_result' not in json.loads(path.read_text())


@pytest.mark.parametrize('text', ['2+3\n1\n', '0\n' * 201, '7\n', '1\n\n2\n3\n'])
def test_invalid_input_cannot_pause(ui, text):
    (ui.bridge.owner_root / 'ledger.txt').write_text(text)
    path = pause(ui)
    record = json.loads(path.read_text())
    assert record['state'] == 'failed' and 'checkpoint' not in record


def test_invalid_suffix_fails_only_when_processed(ui):
    (ui.bridge.owner_root / 'ledger.txt').write_text('1\n2+3\n')
    path = pause(ui)
    assert json.loads(path.read_text())['checkpoint']['balance'] == 1
    ui.open(key(resume(ui), 'allow:'))
    record = json.loads(path.read_text())
    assert record['state'] == 'failed' and 'ledger_result' not in record and 'checkpoint' not in record


def test_request_does_not_supply_a_path(ui):
    running = start(ui, 'Total ledger ../../outside')
    assert 'read · grammar.txt' in str(running)
