import json
import os
import signal
from contextlib import ExitStack
from hashlib import sha256

import pytest

from ozagia.native_session_process import process_controller


def test_reviewed_process_replacement_in_workspace():
    from ozagia.native_workspace import demo_workspace
    with ExitStack() as stack:
        ws = demo_workspace(stack, process_worker=True)
        ws.browse('sessions')

        def click(label):
            return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))

        click('Start session')
        ws.submit('Total ledger')
        click('Confirm reviewed text')
        click('Allow once and checkpoint')
        server = ws.controllers['sessions'].controller.bridge.server
        original = server.process
        click('Restart sandbox worker')
        click('Cancel')
        assert original.is_alive()
        click('Restart sandbox worker')
        result = click('Confirm · Restart sandbox worker')
        assert 'Sandbox worker restarted' in result['title'] and original.exitcode == -signal.SIGKILL
        click('Restore checkpoint and continue')
        click('Confirm')
        assert not server.call('events')
        assert '155' in str(click('Allow once'))


@pytest.fixture
def ui():
    with ExitStack() as stack:
        controller = process_controller(stack)
        server = controller.bridge.server
        yield controller
    assert server.closed and not server.process.is_alive()
    assert not server.service.root.exists()


def key(page, prefix):
    match, = [row['id'] for row in page['rows'] if row['id'].startswith(prefix + ':')]
    return match


def pause(ui, task='ledger'):
    ui.open('start')
    review = ui.submit('Total ledger' if task == 'ledger' else 'Check grammar')
    running = ui.open(key(review, 'confirm'))
    ui.open(key(running, 'checkpoint'))
    return ui.bridge.owner_root / f'{ui.session}.json'


def legacy(path):
    record = json.loads(path.read_text())
    saved = record['checkpoint']
    source = saved.pop('input')
    del saved['revision'], saved['migrated_from'], record['seal']
    saved.update(version=1, file=source['identity'], content=source['sha256'])
    record['seal'] = sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    path.write_text(json.dumps(record))


def restore(ui):
    review = ui.open('resume')
    assert 'fresh read consent' in str(review)
    return ui.open(key(review, 'confirm'))


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('task,metric', [('ledger', 'balance'), ('grammar', 'letters')])
def test_worker_death_migration_and_exact_ranges(ui, task, metric, version):
    server = ui.bridge.server
    original = server.process
    assert original.pid != os.getpid() and original.is_alive()
    path = pause(ui, task)
    sid = ui.session
    checkpoint = json.loads(path.read_text())['checkpoint']
    turn = checkpoint['turn']
    cursor, total = checkpoint['cursor'], checkpoint['total']
    assert server.call('events') == [['read', turn, task], ['advance', turn, task, 0, cursor, 0]]
    server.kill()
    assert original.exitcode == -signal.SIGKILL
    if version == 1:
        legacy(path)  # represent an older release on disk while the worker is dead
    before = path.read_bytes()
    ui = ui.reopen(restart=True)
    assert server.process.pid != original.pid and server.process.is_alive()
    page = ui.open(sid)
    if version == 1:
        assert 'Migrated v1 → v2' in str(page)
        assert json.loads(path.read_text())['checkpoint'] == checkpoint | {'migrated_from': 1}
    else:
        assert 'Checkpoint v2' in str(page) and path.read_bytes() == before
    running = restore(ui)
    allow = key(running, 'allow')
    fresh = allow.split(':')[1]
    assert fresh != turn and 'checkpoint:' not in str(running)
    assert ui.open('allow:' + turn) == running
    with pytest.raises(ValueError, match='Consent expired'):
        server.service.decide(sid, turn, True)
    assert server.call('events') == []
    ui.open(allow)
    result = json.loads(path.read_text())
    expected = 155 if task == 'ledger' else sum(c.isalpha() for c in (path.parent / 'grammar.txt').read_text())
    assert result[task + '_result'] == {'source': turn, 'cursor': total, metric: expected}
    assert result['turn_count'] == 2 and 'checkpoint' not in result
    ui.open(allow)
    assert server.call('events') == [['read', fresh, task],
                                     ['advance', fresh, task, cursor, total, checkpoint[metric]]]
    ui = ui.reopen(restart=True)
    assert 'Restore checkpoint' not in str(ui.open(sid))
    for duplicate in (turn, fresh):
        assert ui.bridge._rpc('submit', session=sid, turn_id=duplicate, request='Total ledger')['duplicate']
    assert server.call('events') == [] and json.loads(path.read_text()) == result


@pytest.mark.parametrize('when', ['before_restart', 'after_confirm', 'deny', 'die_waiting'])
def test_no_work_without_valid_input_and_new_consent(ui, when):
    path = pause(ui)
    server = ui.bridge.server
    sid = ui.session
    source = path.parent / 'ledger.txt'
    server.kill()
    if when == 'before_restart':
        legacy(path)
        before = path.read_bytes()
        source.write_text('1\n2\n')
    ui = ui.reopen(restart=True)
    page = ui.open(sid)
    if when == 'before_restart':
        assert 'Restore checkpoint' not in str(page) and path.read_bytes() == before
        assert server.call('events') == []
        return
    running = restore(ui)
    allow = key(running, 'allow')
    assert not server.call('events')
    if when == 'after_confirm':
        source.write_text(source.read_text().replace('125', '126'))
        assert 'Sandbox read unavailable' in str(ui.open(allow))
        assert server.call('events') == [['read', allow.split(':')[1], 'ledger']]
    elif when == 'deny':
        assert 'ledger.txt was not read' in str(ui.open(key(running, 'deny')))
        assert not server.call('events')
    else:
        waiting = server.process
        ui = ui.reopen(restart=True)
        assert waiting.exitcode == -signal.SIGKILL
        assert 'Restore checkpoint' not in str(ui.open(sid))
        ui.open(allow)
        assert not server.call('events')
    record = json.loads(path.read_text())
    assert 'checkpoint' not in record and 'ledger_result' not in record
    assert record['turn_count'] == 2
