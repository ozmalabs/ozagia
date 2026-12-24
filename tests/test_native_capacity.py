from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.native_projects import _EDITOR, local_controller
from ozagia.native_workspace import ProjectWorkspace, demo_workspace


def click(ws, name):
    key, = [k for k, (_, action) in ws.actions.items() if action == name]
    return ws.open(key)


@pytest.fixture
def planning():
    with ExitStack() as stack:
        ws = demo_workspace(stack)
        ws.browse('projects')
        click(ws, 'review')
        for field, value in [('iteration:custom', 'April'), ('estimate:custom', '5')]:
            click(ws, field)
            ws.submit(value)
            click(ws, 'approve')
        ws.back()
        click(ws, '/capacity')
        ws.open(ws.current['rows'][0]['id'])
        yield ws, ws.controllers['projects'].board


def test_review_capacity_and_readback(planning):
    ws, board = planning
    store = board._acceptance.store
    before = store.read_snapshot().cursor
    click(ws, 'edit')
    for invalid in ('01', '-5', '1.0', '100000', '１２', ''):
        assert 'input' in ws.submit(invalid)
    assert 'Over capacity by at least 2' in str(ws.submit('3'))
    click(ws, 'cancel')
    assert store.read_snapshot().cursor == before
    click(ws, 'edit')
    ws.submit('7')
    assert '2 points remaining' in str(click(ws, 'confirm'))
    assert store.read_snapshot().cursor == before + 1
    local = ProjectWorkspace(local_controller(board._root, 'launch'))
    row, = local.open('/capacity')['rows']
    assert '2 points remaining' in row['detail']
    assert 'Set capacity' not in str(local.open(row['id']))
    click(ws, 'clear')
    assert 'No capacity set' in str(click(ws, 'confirm'))
    assert store.read_snapshot().cursor == before + 2


def test_hidden_unestimated_task_prevents_false_headroom(planning):
    ws, board = planning
    click(ws, 'edit')
    ws.submit('8')
    click(ws, 'confirm')
    ws.back()
    ws.back()
    click(ws, 'release')
    click(ws, 'iteration:custom')
    ws.submit('April')
    click(ws, 'approve')
    ws.back()
    click(ws, '/views')
    click(ws, 'query')
    ws.submit('installation')
    assert 'Publish approved instructions' not in str(ws.current)
    page = click(ws, '/capacity')
    assert 'Remaining capacity unknown' in str(page) and '1 unestimated' in str(page)
    local = ProjectWorkspace(local_controller(board._root, 'launch', query='installation'))
    page = local.open('/capacity')
    assert 'Partial snapshot' in page['title'] and 'Remaining capacity unknown' in str(page)
    assert 'Publish approved instructions' not in str(local.open(page['rows'][0]['id']))


def test_large_label_preview_preserves_complete_text_and_inbox_redacts_it():
    from ozagia.native_host import _rows
    with ExitStack() as stack:
        ws = demo_workspace(stack)
        ws.browse('projects')
        click(ws, 'review')
        click(ws, 'labels:custom')
        text = ', '.join(str(i) + '&' * 46 for i in range(12))
        preview = ws.submit(text)
        _rows(preview)
        assert text in preview['rows'][-1]['detail']
        click(ws, 'approve')
        ws.back()
        inbox = click(ws, '/notifications')
        assert 'Labels changed' in str(inbox) and text not in str(inbox)


@pytest.mark.parametrize('race', ['revoke', 'append'])
def test_changed_capacity_preview_refused(planning, race):
    ws, board = planning
    store = board._acceptance.store
    click(ws, 'edit')
    ws.submit('0')
    if race == 'revoke':
        access.revoke(board._root, *_EDITOR, 'launch', actor='operator')
    else:
        store.append_event('publish', 'note.added', {'text': 'changed'})
    before = store.journal.read_bytes()
    assert 'unavailable' in click(ws, 'confirm')['title']
    assert store.journal.read_bytes() == before
