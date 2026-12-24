from contextlib import ExitStack

import pytest

from ozagia import project_work_owner as owner
from ozagia.core.outcomes import OutcomeStore
from ozagia.native_projects import demo_controller, local_controller
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def board():
    with ExitStack() as stack:
        yield demo_controller(stack)


def rows(page):
    return {r['id']: r for r in page['rows']}


def preview(board):
    for action in ('/views', 'bulk', 'toggle:review', 'toggle:release'):
        board.open(action)
    return board.open('priority:low')


def test_workspace_visible_handles():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        for key in ('projects', '/views', 'bulk', 'toggle:review', 'toggle:release',
                    'priority:urgent', 'confirm'):
            handle, = [h for h, pair in shell.actions.items() if pair == ('open', key)]
            result = shell.open(handle)
        assert str(result).count('Priority: urgent') == 2


def test_review_cancel_confirm_and_readback(board):
    store = OutcomeStore(board._root / 'project')
    cursor = store.materialize().cursor
    page = rows(preview(board))
    assert list(page) == ['cancel', 'change:review', 'change:release', 'confirm']
    assert page['change:review']['label'] == 'review: high → low'
    assert page['change:release']['label'] == 'release: unset → low'
    assert list(rows(board.open('cancel')))[-3:] == ['/group', '/create', '/views']
    preview(board)
    assert store.materialize().cursor == cursor
    result = rows(board.open('confirm'))
    for task in ('review', 'release'):
        assert result[f'result:{task}']['detail'] == 'Priority: low'
    with pytest.raises(ValueError):
        board.open('confirm')
    assert store.materialize().cursor == cursor + 2
    current = rows(board.back())
    assert all('priority: low' in current[t]['detail'] for t in ('review', 'release'))


def test_local_filtered_and_unavailable_actions(board):
    local = local_controller(board._root, 'launch')
    with pytest.raises(ValueError):
        local.open('bulk')
    board.open('/views')
    board.open('query')
    board.submit('installation')
    board.open('/views')
    board.open('bulk')
    board.open('toggle:review')
    for action in ('toggle:release', 'priority:low', 'confirm'):
        with pytest.raises(ValueError):
            board.open(action)
    assert 'release' not in rows(board.back())


def test_selection_limit_and_deselection(board):
    for i in range(4):
        board.open('/create')
        board.submit(f'Extra {i}')
        board.open('confirm')
    board.open('/views')
    keys = [k for k in rows(board.open('bulk')) if k.startswith('toggle:')]
    assert len(keys) == 6
    for key in keys[:5]:
        board.open(key)
    with pytest.raises(ValueError):
        board.open(keys[5])
    board.open(keys[0])
    assert '5/5' in board.open(keys[5])['title']


def test_stale_confirmation_rejected(board):
    preview(board)
    store = OutcomeStore(board._root / 'project')
    store.submit_intent('Unrelated update', intent_id='other')
    cursor = store.materialize().cursor
    result = board.open('confirm')
    assert '0/2 confirmed' in result['title'] and 'stale' in result['title']
    assert store.materialize().cursor == cursor


@pytest.mark.parametrize('failure', ['interleave', 'denied', 'lost_receipt'])
def test_partial_or_uncertain_write_is_visible(board, monkeypatch, failure):
    preview(board)
    store = OutcomeStore(board._root / 'project')
    approve = owner.approve_project_work_change

    def interrupt(*args, **kwargs):
        if kwargs['preview']['work_id'] == 'release':
            raise PermissionError('revoked')
        receipt = approve(*args, **kwargs)
        if failure == 'interleave':
            store.submit_intent('Concurrent update', intent_id='other')
        if failure == 'lost_receipt':
            raise OSError('receipt unavailable')
        return receipt

    monkeypatch.setattr(owner, 'approve_project_work_change', interrupt)
    result = board.open('confirm')
    assert 'Stopped' in result['title']
    first, second = result['rows'][1:]
    assert first['detail'] == 'Priority: low'
    assert second['detail'] == 'Priority: unset'
    assert ('Write unconfirmed' if failure == 'lost_receipt' else 'Recorded') in first['label']
    assert ('Write unconfirmed' if failure == 'denied' else 'Not attempted') in second['label']
    assert 'confirm' not in rows(board.view())
