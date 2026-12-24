import json
import stat
import subprocess
import sys

import pytest

from ozagia import native_notify
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, archive_project, update_project
from ozagia.native_notifications import controller


@pytest.fixture
def stream(tmp_path):
    repo = tmp_path / 'private-repo'
    repo.mkdir()
    prefs = tmp_path / 'settings'
    prefs.mkdir(mode=0o700)
    state = tmp_path / 'external'
    add_project(tmp_path, 'launch', 'Private project', repo, state_dir=state)
    store = OutcomeStore(repo, state_dir=state)
    store.submit_intent('Private goal', intent_id='goal')
    store.link_project('goal', 'launch', link_id='link')
    store.add_work('goal', 'Private task', work_id='secret', project_ref='launch', project_link_id='link')
    args = ['--root', str(tmp_path), '--project', 'launch', '--notification-preferences', str(prefs)]
    return store, prefs, args


def change(store, reason='Private reason'):
    work = store.read_snapshot().work['secret']
    store.append_event('goal', 'project_work.blocker_recorded', dict(
        work_id='secret', revision_hash=work.revision_hash, reason=reason), actor='Private actor')


def test_delivery_across_independent_cli_processes(stream):
    store, _, args = stream
    command = [sys.executable, '-m', 'ozagia.native_notify', *args]

    def poll():
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        assert result.stderr == ''
        return [json.loads(line) for line in result.stdout.splitlines()]

    change(store)
    assert poll() == [dict(category='blockers', label='Blockers', sequence=4)]
    assert poll() == []
    store.record_gate('goal', 'Private-gate')
    assert poll() == [dict(category='gates', label='Gates and decisions', sequence=5)]


def test_restart_paging_redaction_and_scope(stream, capsys):
    store, prefs, args = stream
    change(store)
    store.record_gate('goal', 'Private-gate')
    store.submit_intent('Other', intent_id='other')
    store.link_project('other', 'foreign', link_id='elsewhere')
    store.record_gate('other', 'Foreign')
    before = store.journal.read_bytes()
    for seq, category in [(4, 'blockers'), (5, 'gates')]:
        assert native_notify.main(args + ['--limit', '1']) == 0
        out, err = capsys.readouterr()
        assert not err
        assert json.loads(out) == {'category': category, 'sequence': seq,
                                   'label': native_notify.CATEGORIES[category]}
    assert native_notify.main(args) == 0
    assert capsys.readouterr() == ('', '')
    cursor, = prefs.iterdir()
    assert stat.S_IMODE(cursor.stat().st_mode) == 0o600
    assert 'private' not in cursor.read_text().lower()
    assert store.journal.read_bytes() == before


def test_subscription_reload_and_muted_progress(stream, tmp_path, monkeypatch, capsys):
    store, prefs, args = stream
    inbox = controller(tmp_path, 'launch', preferences=prefs)
    inbox.open('subscriptions')
    inbox.open('category:blockers')
    change(store)
    waits = []

    def between(seconds):
        waits.append(seconds)
        inbox.open('category:blockers')
        change(store, 'After unmute')

    monkeypatch.setattr(native_notify.time, 'sleep', between)
    assert native_notify.main(args + ['--polls', '2', '--interval', '5']) == 0
    assert waits == [5]
    assert json.loads(capsys.readouterr().out)['sequence'] == 5
    assert '2 unread' in inbox.back()['title']


@pytest.mark.parametrize('fault', ['rollback', 'replacement', 'torn', 'archive', 'remap',
                                   'cursor', 'permissions', 'symlink', 'subscriptions'])
def test_refuse_changed_sources(stream, tmp_path, capsys, fault):
    store, prefs, args = stream
    change(store)
    base = store.journal.read_bytes()
    change(store, 'Pending item')
    if fault == 'subscriptions':
        inbox = controller(tmp_path, 'launch', preferences=prefs)
        inbox.open('subscriptions')
        inbox.open('category:gates')
    assert native_notify.main(args + ['--limit', '1']) == 0
    capsys.readouterr()
    cursor, = prefs.glob('delivery-*')
    if fault in ('rollback', 'replacement'):
        store.journal.write_bytes(base)
        if fault == 'replacement':
            change(store, 'New private reason')
    elif fault == 'torn':
        store.journal.write_bytes(store.journal.read_bytes() + b'{')
    elif fault == 'archive':
        archive_project(tmp_path, 'launch')
    elif fault == 'remap':
        update_project(tmp_path, 'launch', state_dir=tmp_path / 'new')
    elif fault == 'cursor':
        cursor.write_text('{}')
    elif fault == 'permissions':
        cursor.chmod(0o644)
    elif fault == 'subscriptions':
        next(prefs.glob('notifications-*')).unlink()
    else:
        cursor.rename(prefs / 'copy')
        cursor.symlink_to(prefs / 'copy')
    before = cursor.read_bytes()
    assert native_notify.main(args) == 1
    assert capsys.readouterr() == ('', '')
    assert cursor.read_bytes() == before


@pytest.mark.parametrize('extra', [['--polls', '1441'], ['--interval', '0'], ['--limit', '51'],
                                   ['--private-unknown']])
def test_usage_errors_silent(stream, capsys, extra):
    _, prefs, args = stream
    assert native_notify.main(args + extra) == 2
    assert capsys.readouterr() == ('', '')
    assert not list(prefs.iterdir())


def test_failed_flush_retries(stream, monkeypatch, capsys):
    store, prefs, args = stream
    change(store)

    def fail():
        raise BrokenPipeError

    with monkeypatch.context() as patch:
        patch.setattr(native_notify.sys.stdout, 'flush', fail)
        assert native_notify.main(args) == 1
    assert not list(prefs.iterdir())
    first = capsys.readouterr()
    assert first.out
    assert native_notify.main(args) == 0
    assert capsys.readouterr() == first


def test_cursor_removed_while_waiting(stream, monkeypatch, capsys):
    store, prefs, args = stream

    def remove(seconds):
        next(prefs.glob('delivery-*')).unlink()
        change(store)

    monkeypatch.setattr(native_notify.time, 'sleep', remove)
    assert native_notify.main(args + ['--polls', '2']) == 1
    assert capsys.readouterr() == ('', '')


def test_refuse_settings_in_state(stream, capsys):
    store, _, args = stream
    unsafe = store.journal.parent / 'settings'
    unsafe.mkdir(mode=0o700)
    assert native_notify.main(args[:-1] + [str(unsafe)]) == 1
    assert not list(unsafe.iterdir())
    assert capsys.readouterr() == ('', '')
