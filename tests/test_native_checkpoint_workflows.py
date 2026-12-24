import json
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256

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
    record['checkpoint'][change] = {'task': '../../outside', 'version': 3, 'cursor': -1, 'balance': 999}[change]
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


def seal(record):
    record.pop('seal', None)
    record['seal'] = sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    return json.dumps(record)


def old_checkpoint(ui, task='ledger'):
    running = start(ui, 'Total ledger' if task == 'ledger' else 'Check grammar')
    ui.open(key(running, 'checkpoint:'))
    path = ui.bridge.owner_root / f'{ui.session}.json'
    record = json.loads(path.read_text())
    assert record['checkpoint']['version'] == 2 and record['checkpoint']['migrated_from'] is None
    # Reconstruct the original wire format from the input and source turn, independently of v2.
    source = path.parent / f'{task}.txt'
    info = source.stat()
    text = source.read_text()
    progress = (dict(cursor=3, total=6, balance=100) if task == 'ledger' else
                dict(cursor=len(text) // 2, total=len(text), letters=sum(c.isalpha() for c in text[:len(text) // 2])))
    record['checkpoint'] = dict(version=1, task=task, turn=record['turns'][-1]['turn_id'],
                                file=[info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns],
                                content=sha256(text.encode()).hexdigest(), **progress)
    path.write_text(seal(record))
    return path, record


@pytest.mark.parametrize('task,metric', [('grammar', 'letters'), ('ledger', 'balance')])
def test_worker_upgrades_once_and_requires_fresh_consent(ui, monkeypatch, task, metric):
    path, old = old_checkpoint(ui, task)
    sid = ui.session
    saved = old['checkpoint']
    calls = []
    read = fixture._Service._read_input

    def track(service, workflow):
        calls.append(workflow.key)
        return read(service, workflow)

    monkeypatch.setattr(fixture._Service, '_read_input', track)
    ui = ui.reopen(restart=True)
    assert 'Migrated v1 → v2' in str(ui.open(sid))
    upgraded = path.read_bytes()
    record = json.loads(upgraded)
    new = record['checkpoint']
    assert new['version'] == 2 and new['migrated_from'] == 1 and new['revision']
    assert new['input'] == dict(identity=saved['file'], sha256=saved['content'])
    assert all(new[k] == saved[k] for k in ('task', 'turn', 'cursor', 'total', metric))
    assert record == dict(old, checkpoint=new, seal=record['seal']) and record['seal'] != old['seal']
    assert 'fresh read consent' in str(ui.open('resume'))
    ui.back()
    ui = ui.reopen(restart=True)
    ui.open(sid)
    assert path.read_bytes() == upgraded
    review = ui.open('resume')
    assert 'Migrated v1 → v2' in str(review)
    handle = key(review, 'confirm:')
    running = ui.open(handle)
    assert ui.open('allow:' + saved['turn']) == running == ui.open(handle) and not calls
    allow = key(running, 'allow:')
    done = ui.open(allow)
    assert ui.open(allow) == done and calls == [task]
    result = json.loads(path.read_text())[task + '_result']
    expected = 155 if task == 'ledger' else sum(c.isalpha() for c in (path.parent / 'grammar.txt').read_text())
    assert result == dict(source=saved['turn'], cursor=saved['total'], **{metric: expected})
    for replay in (json.dumps(old).encode(), upgraded):
        path.write_bytes(replay)
        ui = ui.reopen(restart=True)
        assert 'Restore checkpoint' not in str(ui.open(sid))
        assert path.read_bytes() == replay and calls == [task]


@pytest.mark.parametrize('change', ['seal', 'version', 'task', 'extra', 'integer', 'digest', 'identity',
                                    'source', 'session', 'accumulator', 'revision', 'origin'])
def test_incompatible_records_remain_untouched(ui, change):
    path, record = old_checkpoint(ui)
    saved = record['checkpoint']
    if change in ('revision', 'origin'):
        ui = ui.reopen(restart=True)
        record = json.loads(path.read_text())
        record['checkpoint'].update({'revision': 'signed-decimal-v9'} if change == 'revision' else {'migrated_from': True})
    elif change == 'session':
        record['session'] = '0' * 32
    elif change == 'identity':
        saved['file'][1] += 1
    elif change != 'seal':
        saved.update({'version': dict(version=99), 'task': dict(task='unknown'), 'extra': dict(path='other'),
                      'integer': dict(version=True), 'digest': dict(content='bad'), 'source': dict(turn='0' * 32),
                      'accumulator': dict(balance=101)}[change])
    path.write_text(seal(record) if change != 'seal' else json.dumps(dict(record, seal='0' * 64)))
    before = path.read_bytes()
    ui = ui.reopen(restart=True)
    assert 'Restore checkpoint' not in str(ui.open(path.stem))
    assert path.read_bytes() == before and not ui.bridge.server.service.active


def test_new_worker_cannot_relabel_old_arithmetic(ui, monkeypatch):
    path, _ = old_checkpoint(ui)
    before = path.read_bytes()
    monkeypatch.setitem(fixture._TASKS, 'ledger', replace(fixture._LEDGER, revision='signed-decimal-v2'))
    ui = ui.reopen(restart=True)
    assert 'Restore checkpoint' not in str(ui.open(path.stem))
    assert path.read_bytes() == before


def test_migrated_digest_checked_after_consent(ui):
    path, record = old_checkpoint(ui)
    record['checkpoint']['content'] = '0' * 64
    path.write_text(seal(record))
    ui = ui.reopen(restart=True)
    assert 'Migrated v1 → v2' in str(ui.open(path.stem))
    assert 'Sandbox read unavailable' in str(ui.open(key(resume(ui), 'allow:')))
    result = json.loads(path.read_text())
    assert 'checkpoint' not in result and 'ledger_result' not in result
