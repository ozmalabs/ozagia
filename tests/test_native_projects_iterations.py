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
    proposal = board.submit(text)
    assert [r['id'] for r in proposal['rows']] == ['cancel', 'approve']
    approve = proposal['rows'][1]
    assert text in approve['label'] and 'launch/publish/review' in approve['detail']
    return board.open('approve')


def totals(board):
    menu = board.open('/group')
    assert [r['id'] for r in menu['rows']][-4:] == ['timeline', 'summary', 'iteration', 'iterations']
    page = board.open('iterations')
    assert page['show_details'] and 'Visible work only' in page['title']
    return {row['label']: row['detail'] for row in page['rows']}


def test_planning_history_grouping_and_completion(demo):
    board, store = demo
    start = store.materialize().cursor
    edit(board, 'iteration', 'Sprint A')
    edit(board, 'estimate', '5')
    edit(board, 'estimate', '3')
    state = store.materialize()
    assert state.cursor == start + 3 and not state.attempts and not state.evidence
    assert state.records[-1].payload['data']['estimate'] == 3
    board.open('reopen')
    board.back()
    history = board.open('history')['rows']
    assert history[0]['detail'].endswith('3 points') and history[1]['detail'].endswith('5 points')
    assert history[2]['detail'].endswith('Sprint A')
    board.back()
    board.back()
    board.open('/group')
    view = board.open('iteration')
    assert view['focus'] == 'review'
    assert [(r['id'], r['group']) for r in view['rows'][:2]] == [
        ('review', 'Iteration: Sprint A'), ('release', 'No iteration')]
    assert '3 points' in view['rows'][0]['detail']
    assert 'Unestimated' in view['rows'][1]['detail']
    groups = totals(board)
    assert '0/3 estimated points completed · 1 unestimated' in groups['All visible tasks']
    assert '0 unestimated' in groups['Iteration: Sprint A']
    assert '1 unestimated' in groups['No iteration']
    board.back()
    board.open('review')
    for action in ('assign:editor', 'clear_blocker', 'human:start', 'human:verify', 'human:review', 'human:complete'):
        board.open(action)
        card = board.open('approve')
    assert 'estimate:custom' not in str(card) and 'iteration:clear' not in str(card)
    board.back()
    board.open('/views')
    board.open('query')
    board.submit('installation')
    groups = totals(board)
    assert 'No iteration' not in groups
    assert '1/1 tasks completed · 3/3 estimated points completed' in groups['All visible tasks']


def test_zero_clear_validation_and_cancel(demo):
    board, store = demo
    before = store.journal.read_bytes()
    for field, invalid in [('iteration', [' ', ' a', 'a\nb', 'a' * 65]),
                           ('estimate', ['-1', '01', '1.2', '٣', '1000', '0 ', '', 1, True])]:
        board.open(field + ':custom')
        for value in invalid:
            with pytest.raises(ValueError):
                board.submit(value)
        board.submit('1')
        board.open('cancel')
    assert store.journal.read_bytes() == before
    edit(board, 'iteration', 'No iteration')
    edit(board, 'estimate', '0')
    assert board.open('estimate:custom')['input']['value'] == '0'
    board.back()
    board.back()
    assert '0 unestimated' in totals(board)['Iteration: No iteration']
    board.back()
    board.open('review')
    for field in ('estimate', 'iteration'):
        board.open(field + ':clear')
        assert field + ':clear' not in str(board.open('approve'))
    board.back()
    assert '2 unestimated' in totals(board)['No iteration']


def test_local_read_only_and_scope(demo):
    board, store = demo
    edit(board, 'iteration', 'Start')
    data = store.materialize().records[-1].payload['data']
    with pytest.raises(OutcomeStaleError):
        store.append_event('publish', 'project_work.iteration_set', {**data, 'revision_hash': 'old'})
    for changes in ({'project_id': 'foreign'}, {'project_link_id': 'bad'},
                    {'work_id': 'foreign'}, {'extra': 1}, {'schema': None}):
        store.append_event('publish', 'project_work.iteration_set', {**data, 'iteration': 'Hidden', **changes})
    before = store.journal.read_bytes()
    local = local_controller(board._root, 'launch', group_by='iteration')
    assert 'Iteration: Start' in totals(local)
    local.back()
    local.open('review')
    for action in ('iteration:clear', 'iteration:custom', 'estimate:custom', 'approve'):
        with pytest.raises(ValueError):
            local.open(action)
    assert 'Hidden' not in str(local.open('history'))
    assert store.journal.read_bytes() == before


def test_edit_cursor_and_preview_authority(demo):
    board, store = demo
    board.open('iteration:custom')
    store.append_event('publish', 'demo.changed')
    with pytest.raises(ValueError, match='changed'):
        board.submit('Sprint')
    board.back()
    board.open('estimate:custom')
    access.revoke(board._root, *_EDITOR, 'launch', actor='operator')
    with pytest.raises(PermissionError):
        board.submit('5')


@pytest.mark.parametrize('race', ['append', 'revision', 'regrant', 'revoke', 'tamper', 'type'])
def test_locked_guard(demo, monkeypatch, race):
    board, store = demo
    board.open('estimate:custom')
    board.submit('1')
    original = OutcomeStore.append_event

    def change(self, *args, **kwargs):
        if race == 'append':
            original(store, 'publish', 'demo.changed')
        elif race == 'revision':
            store.revise_intent('publish', 'New', reason='scope', expected_revision=1)
        elif race in ('tamper', 'type'):
            args[2]['estimate'] = True if race == 'type' else 3
        else:
            access.revoke(board._root, *_EDITOR, 'launch', actor='operator')
            if race == 'regrant':
                access.grant(board._root, *_EDITOR, 'launch', 'contributor', actor='operator')
        return original(self, *args, **kwargs)

    monkeypatch.setattr(OutcomeStore, 'append_event', change)
    with pytest.raises(OutcomeStaleError if race in ('append', 'revision') else PermissionError):
        board.open('approve')
    assert b'project_work.estimate_set' not in store.journal.read_bytes()
