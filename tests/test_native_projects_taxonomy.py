from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.native_projects import _EDITOR, demo_controller, local_controller


@pytest.fixture
def demo():
    with ExitStack() as stack:
        board = demo_controller(stack)
        board.open('review')
        yield board, OutcomeStore(board._root / 'project')


def edit(board, field, text):
    board.open(field + ':custom')
    rows = board.submit(text)['rows']
    assert [r['id'] for r in rows] == ['cancel', 'approve']
    assert text in rows[1]['label'] and 'Current:' in rows[1]['detail']
    return board.open('approve')


def test_labels_review_clear_and_history(demo):
    board, store = demo
    before = store.journal.read_bytes()
    assert [r['id'] for r in board.view()['rows']][-4:] == [
        'iteration:custom', 'estimate:custom', 'labels:custom', 'parent:custom']
    board.open('labels:custom')
    for bad in ('a,,b', 'A, a', 'x' * 49, ','.join(map(str, range(13))), 'a\nb'):
        with pytest.raises(ValueError):
            board.submit(bad)
    board.submit('A, B')
    board.open('cancel')
    assert store.journal.read_bytes() == before
    card = edit(board, 'labels', 'Access, Docs')
    assert 'labels: Access, Docs' in card['rows'][0]['detail']
    assert board.open('labels:custom')['input']['value'] == 'Access, Docs'
    board.submit('Docs')
    board.open('approve')
    board.open('labels:clear')
    assert 'labels:clear' not in str(board.open('approve'))
    board.open('reopen')
    board.back()
    rows = board.open('history')['rows']
    assert 'UTC' in rows[0]['detail'] and 'editor' in rows[0]['detail']
    assert rows[0]['detail'].endswith('Docs → No labels')
    assert rows[1]['detail'].endswith('Access, Docs → Docs')
    assert not store.materialize().attempts


def test_hierarchy_navigation_cycles_and_detach(demo):
    board, store = demo
    state = store.materialize()
    store.add_work('publish', 'Third', work_id='third', project_ref='launch',
                   project_link_id=state.work['review'].project_link_id)
    edit(board, 'parent', 'release')
    assert 'children: review' in board.open('inspect:release')['rows'][0]['detail']
    edit(board, 'parent', 'third')
    board.open('inspect:third')
    before = store.journal.read_bytes()
    board.open('parent:custom')
    for parent in ('third', 'review', 'release', 'missing'):
        with pytest.raises(ValueError):
            board.submit(parent)
    board.back()
    assert store.journal.read_bytes() == before
    board.open('inspect:release')
    board.open('inspect:review')
    edit(board, 'parent', 'third')
    board.open('parent:clear')
    assert 'inspect:third' not in str(board.open('approve'))
    rows = board.open('history')['rows']
    assert rows[0]['detail'].endswith('third → No parent')
    assert rows[1]['detail'].endswith('release → third')
    assert store.materialize().work['release'].depends_on == state.work['release'].depends_on


def test_scope_replay_and_local_read_only(demo):
    board, store = demo
    store.link_project('publish', 'other', link_id='foreign')
    store.add_work('publish', 'Secret', work_id='secret', project_ref='other', project_link_id='foreign')
    store.submit_intent('Another goal', intent_id='other')
    store.link_project('other', 'launch', link_id='another')
    store.add_work('other', 'Another', work_id='another', project_ref='launch', project_link_id='another')
    board.open('parent:custom')
    for key in ('secret', 'another'):
        with pytest.raises(ValueError, match='unavailable'):
            board.submit(key)
    board.back()
    edit(board, 'labels', 'Docs')
    labels = store.materialize().records[-1].payload['data']
    for bad in ({'project_id': 'other'}, {'project_link_id': 'foreign'}, {'extra': 1},
                {'labels': ['hidden', 'Hidden']}, {'labels': [[]]}, {'schema': 'bad'}):
        store.append_event('publish', 'project_work.labels_set', {**labels, 'labels': ['hidden'], **bad})
    edit(board, 'parent', 'release')
    data = store.materialize().records[-1].payload['data']
    store.append_event('publish', 'project_work.parent_set', {**data, 'parent': 'future'})
    store.add_work('publish', 'Later', work_id='future', project_ref='launch',
                   project_link_id=data['project_link_id'])
    for bad in ({'parent': 'secret'}, {'parent': 'another'}, {'parent': []},
                {'work_id': 'release', 'parent': 'review'}):
        store.append_event('publish', 'project_work.parent_set', {**data, **bad})
    before = store.journal.read_bytes()
    local = local_controller(board._root, 'launch')
    card = local.open('review')
    assert 'labels: Docs' in str(card) and 'parent: release' in str(card)
    for action in ('parent:custom', 'parent:clear', 'labels:custom', 'labels:clear', 'approve'):
        with pytest.raises(ValueError):
            local.open(action)
    history = str(local.open('history'))
    assert all(text not in history for text in ('secret', 'another', 'hidden', 'future'))
    local.back()
    assert 'parent: review' not in str(local.open('inspect:release'))
    assert 'Parent' not in str(local.open('history'))
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize('race', ['append', 'regrant', 'tamper'])
def test_approval_guard(demo, monkeypatch, race):
    board, store = demo
    board.open('parent:custom')
    board.submit('release')
    original = OutcomeStore.append_event

    def change(self, *args, **kwargs):
        if race == 'append':
            original(store, 'publish', 'demo.changed')
        elif race == 'regrant':
            access.revoke(board._root, *_EDITOR, 'launch', actor='operator')
            access.grant(board._root, *_EDITOR, 'launch', 'contributor', actor='operator')
        else:
            args[2]['parent'] = 'review'
        return original(self, *args, **kwargs)

    monkeypatch.setattr(OutcomeStore, 'append_event', change)
    with pytest.raises(OutcomeStaleError if race == 'append' else PermissionError):
        board.open('approve')
    assert b'project_work.parent_set' not in store.journal.read_bytes()
