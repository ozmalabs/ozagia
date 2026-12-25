from contextlib import ExitStack

import pytest

from ozagia.native_navigation import MAX_FRAME_ROWS, Workspace
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def shell():
    with ExitStack() as stack:
        yield demo_workspace(stack)


def activate(shell, key):
    handle, = [handle for handle, value in shell.row_keys.items() if value == key]
    return shell.open(handle)


def assert_guarded(shell):
    frame = shell.frame
    assert 'filter' not in frame.application['state']
    with pytest.raises(ValueError):
        shell.search('other')
    with pytest.raises(ValueError):
        shell.home()
    with pytest.raises(ValueError):
        shell.browse('sessions')
    assert shell.frame is frame


def test_board_tools_survive_filter_and_cancel(shell):
    activate(shell, 'projects')
    original = set(shell.row_keys)
    board = shell.search('Publish')
    tools = {'/group', '/views', '/create', '/notifications', '/capacity'}
    assert set(shell.row_keys.values()) == tools | {'release'}
    assert not original.intersection(shell.row_keys)
    assert 'filter_ids' not in board and 'row_keys' not in board
    activate(shell, 'release')
    restored = shell.back()
    assert shell.row_keys[restored['focus']] == 'release'
    for review in (False, True):
        activate(shell, '/create')
        assert_guarded(shell)
        if review:
            shell.submit('Unsent proposal')
            assert_guarded(shell)
        stale = shell.frame.interaction('back', True)
        restored = activate(shell, 'cancel')
        assert restored['search'] == 'Publish'
        assert shell.row_keys[restored['focus']] == '/create'
        with pytest.raises(ValueError):
            shell.interact(stale)
    empty = shell.search('unmatched')
    assert set(shell.row_keys.values()) == tools
    clear, = [r for r in empty['rows'] if r['label'] == 'Clear filter']
    assert shell.open(clear['id'])['search'] == ''
    assert set(shell.row_keys.values()) == tools | {'release', 'review'}


def test_board_tools_stay_on_each_page():
    tasks = [dict(id=str(i), label='Task') for i in range(MAX_FRAME_ROWS)]
    data = dict(title='Plan', layout='board', filter_ids=[r['id'] for r in tasks],
                rows=[*tasks, dict(id='tool', label='Command')])
    shell = Workspace({'projects': lambda: data}, 'Test')
    shell.browse('projects')
    board = shell.search('Task')
    assert 'tool' in shell.row_keys.values()
    shell.open(next(r['id'] for r in board['rows'] if r['label'] == 'Next page'))
    assert set(shell.row_keys.values()) == {'tool', str(MAX_FRAME_ROWS - 1)}


@pytest.mark.parametrize('query', ['', 'review-source'])
@pytest.mark.parametrize('use_back', [False, True])
def test_receipt_returns_to_searchable_queue(shell, query, use_back):
    activate(shell, 'decisions')
    shell.search(query)
    activate(shell, 'review-source')
    activate(shell, 'review')
    assert_guarded(shell)
    receipt = activate(shell, 'confirm')
    assert 'search' not in receipt
    queue = shell.back() if use_back else activate(shell, 'return')
    assert queue['search'] == query
    assert queue['focus'] == queue['rows'][0]['id']
    if query:
        assert queue['rows'][0]['label'] == 'Clear filter'
        shell.open(queue['focus'])
    assert list(shell.row_keys.values()) == ['check-tests']
    shell.search('tests')
    activate(shell, 'check-tests')
    activate(shell, 'review')
    restored = activate(shell, 'cancel')
    assert restored['search'] == 'tests'
    assert shell.row_keys[restored['focus']] == 'check-tests'


def test_completed_queue_focus_and_stale_confirm(shell):
    activate(shell, 'decisions')
    for gate in ('review-source', 'check-tests'):
        activate(shell, gate)
        activate(shell, 'review')
        confirm, = [handle for handle, key in shell.row_keys.items() if key == 'confirm']
        shell.open(confirm)
        queue = activate(shell, 'return')
        with pytest.raises(ValueError):
            shell.open(confirm)
    assert queue['search'] == '' and not shell.row_keys
    assert queue['focus'] == queue['rows'][0]['id']
    shell.open(queue['focus'])
    assert shell.section is None


def test_workspace_review_keeps_original_key_and_blocks_navigation():
    source = dict(title='Actions', rows=[dict(id='action', label='Action', detail='Details')],
                  reviews={'action': 'Review details'})
    shell = Workspace({'changes': lambda: source}, 'Test', demo=True)
    shell.browse('changes')
    activate(shell, 'action')
    assert_guarded(shell)
    restored = activate(shell, 'cancel')
    assert shell.row_keys[restored['focus']] == 'action'
