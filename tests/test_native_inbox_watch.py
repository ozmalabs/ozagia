from contextlib import ExitStack
import os
from types import SimpleNamespace

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, archive_project
from ozagia.native_workspace import local_workspace, main, run_native


def select(shell, label):
    return shell.open(next(r['id'] for r in shell.current['rows'] if r['label'] == label))


@pytest.fixture
def registry(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    add_project(tmp_path, 'atlas', 'Atlas', root)
    store = OutcomeStore(root)
    store.submit_intent('Goal', intent_id='goal')
    store.link_project('goal', 'atlas', link_id='link')
    store.add_work('goal', 'Task', work_id='task', project_ref='atlas', project_link_id='link')
    return store


def workspace(stack, root, preferences=None):
    args = SimpleNamespace(root=root, project='atlas', agent_service=None, source=None, pack=None,
                           query=None, group_by=None, blocked=False, notification_preferences=preferences)
    shell = local_workspace(stack, args)
    shell.browse('projects')
    select(shell, 'Project notifications')
    return shell


def test_inbox_watch_change_and_revocation(tmp_path, registry):
    with ExitStack() as stack:
        shell = workspace(stack, tmp_path)
        select(shell, 'Watch notifications')
        stale = shell.frame
        assert shell.tick() is None and shell.tick() is None and shell.frame is stale
        registry.record_gate('goal', 'test-gate', target='sensitive')
        page = shell.tick()
        assert 'Gate created' in str(page) and 'sensitive' not in str(page)
        with pytest.raises(ValueError):
            shell.open(stale.handles[0])
        select(shell, 'Unread · Gate created')
        assert shell.tick() is None
        shell.back()
        archive_project(tmp_path, 'atlas')
        assert 'unavailable' in shell.tick()['title']
        assert 'Gate created' not in str(shell.current)


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_inbox_qt_update(tmp_path, registry):
    with ExitStack() as stack:
        shell = workspace(stack, tmp_path)
        select(shell, 'Watch notifications')
        registry.record_gate('goal', 'gate', target='hidden')
        before = registry.journal.read_bytes()
        run_native(shell, keys=iter(['wait-refresh', 'render']))
        assert 'Gate created' in str(shell.current)
        assert registry.journal.read_bytes() == before
        select(shell, 'Stop watching')
        assert shell.tick() is None


def test_private_inbox_preferences(tmp_path, registry):
    prefs = tmp_path / 'prefs'
    prefs.mkdir(mode=0o700)
    registry.record_gate('goal', 'gate', target='hidden')
    before = registry.journal.read_bytes()
    with ExitStack() as stack:
        shell = workspace(stack, tmp_path, prefs)
        select(shell, 'Unread · Gate created')
        select(shell, 'Mark read')
    with ExitStack() as stack:
        assert 'Read · Gate created' in str(workspace(stack, tmp_path, prefs).current)
        assert 'Unread · Gate created' in str(workspace(stack, tmp_path).current)
    assert registry.journal.read_bytes() == before
    registry.root.chmod(0o700)
    with pytest.raises(SystemExit) as error:
        main(['--root', str(tmp_path), '--project', 'atlas', '--notification-preferences', str(registry.root), '--json'])
    assert error.value.code == 2
