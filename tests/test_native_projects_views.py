from contextlib import ExitStack

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.native_projects import demo_controller, local_controller
from ozagia.native_projects_views import SavedViews
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def board():
    with ExitStack() as stack:
        yield demo_controller(stack)


def ids(page):
    return [row['id'] for row in page['rows']]


def choose(board, action, value=None):
    board.open('/views')
    page = board.open(action)
    return page if value is None else board.submit(value)


def test_restore_group_text_and_blocker_filter_reprojects_live_tasks(board):
    store = OutcomeStore(board._root / 'project')
    cursor = store.materialize().cursor
    controls = ['/group', '/create', '/views']
    assert ids(board.view())[-3:] == controls
    board.open('/group')
    board.open('priority')
    choose(board, 'query', 'INSTALL')
    assert ids(choose(board, 'blocked')) == ['review', *controls]
    choose(board, 'save', 'Installation blockers')
    choose(board, 'clear')
    board.open('/group')
    board.open('assignee')
    restored = choose(board, 'restore:1')
    assert ids(restored) == ['review', *controls]
    assert restored['rows'][0]['group'] == 'high'
    assert store.materialize().cursor == cursor

    board.open('review')
    board.open('clear_blocker')
    assert ids(board.open('approve')) == controls
    assert ids(choose(board, 'unblocked')) == ['review', *controls]
    choose(board, 'clear')
    assert ids(choose(board, 'restore:1')) == controls
    assert ids(choose(board, 'all')) == ['review', *controls]
    assert 'release' in ids(choose(board, 'query', ''))


def test_delete_confirmation_cancellation_and_stale_actions(board):
    choose(board, 'save', 'First')
    choose(board, 'save', 'Second')
    assert ids(choose(board, 'delete:1')) == ['cancel', 'confirm']
    assert 'restore:1' in ids(board.back())
    board.open('delete:1')
    assert 'restore:1' in ids(board.open('cancel'))
    board.open('delete:1')
    assert 'restore:1' not in ids(board.open('confirm'))
    board.back()
    choose(board, 'save', 'First')
    menu = board.open('/views')
    assert {'restore:2', 'restore:3'} <= set(ids(menu))
    for key in ('delete:1', 'restore:1', 'confirm'):
        with pytest.raises(ValueError, match='unavailable'):
            board.open(key)


def test_filtered_creation_reports_success_and_preserves_filters(board):
    choose(board, 'query', 'installation')
    board.open('/create')
    board.submit('Inspect logs')
    result = board.open('confirm')
    assert 'Task created outside this view' in result['title']
    assert 'Inspect logs' not in str(result)
    unfiltered = choose(board, 'clear')
    assert 'Task created outside' not in unfiltered['title']
    assert sum(row['label'] == 'Inspect logs' for row in unfiltered['rows']) == 1


def test_invalid_input_keeps_menu_and_existing_views(board, monkeypatch):
    monkeypatch.setattr(SavedViews, 'limit', 1)
    choose(board, 'query')
    for text in ('x' * 257, 'a\nb', ' leading'):
        assert 'input' in board.submit(text)
    board.back()
    board.open('save')
    for name in ('', 'x' * 65, '\x1b', ' trailing '):
        assert 'input' in board.submit(name)
    board.submit('Current')
    assert 'already exists' in choose(board, 'save', 'CURRENT')['title']
    assert 'full' in board.submit('Another')['title']
    assert 'Restore Current' in str(board.open('cancel'))


def test_session_isolation_and_local_inspection(board):
    choose(board, 'save', 'Private')
    with ExitStack() as stack:
        other = demo_controller(stack)
        assert 'Private' not in str(other.open('/views'))
        with pytest.raises(ValueError, match='unavailable'):
            other.open('restore:1')
    local = local_controller(board._root, 'launch', query='installation', blocked=True)
    assert ids(local.view()) == ['review', '/group']
    with pytest.raises(ValueError, match='unavailable'):
        local.open('/views')
    with pytest.raises(ValueError, match='No editable input'):
        local.submit('Private')
    board._views = SavedViews('another-project')
    with pytest.raises(ValueError, match='this project'):
        board.open('/views')


def test_workspace_saved_view_via_visible_handles():
    with ExitStack() as stack:
        shell = demo_workspace(stack)

        def activate(key):
            handle, = [h for h, pair in shell.actions.items() if pair == ('open', key)]
            return shell.open(handle)

        activate('projects')
        activate('/views')
        activate('query')
        shell.submit('installation')
        activate('/views')
        activate('save')
        shell.submit('Installation')
        activate('/views')
        assert 'Publish approved' in str(activate('clear'))
        activate('/views')
        restored = activate('restore:1')
        assert 'Review installation' in str(restored)
        assert 'Publish approved' not in str(restored)
