from contextlib import ExitStack

import pytest

from ozagia.native_web import Preview


@pytest.fixture
def web():
    with ExitStack() as stack:
        yield Preview(stack)


def test_examples_and_revision(web):
    p = web.current['presentation']
    assert len(p['tools']) == 9 and not web.frame.searchable
    old = web.frame.interaction('selection', p['tools']['performance'])
    view = web.interact(old)
    assert view['presentation']['kind'] == 'investigation'
    with pytest.raises(ValueError):
        web.interact(old)
    view = web.open(view['presentation']['inspect'])
    assert view['presentation']['current_ns'] == 440000000
    assert web.back()['presentation']['kind'] == 'investigation'
    assert web.back()['presentation']['kind'] == 'examples'


def test_decision_return(web):
    def choose(label):
        action, = [a for a in web.current['presentation']['actions'] if a['label'].startswith(label)]
        return web.open(action['target'])['presentation']
    web.browse('decisions')
    choose('Review source')
    choose('Review rejection')
    assert choose('Cancel')['kind'] == 'decision'
    choose('Review rejection')
    assert choose('Record demo rejection')['kind'] == 'receipt'
    assert choose('Return')['summary'] == '1 pending decision'


def test_task_and_sessions(web):
    web.browse('projects')
    board = web.search('publish')['presentation']
    assert len(board['commands']) == 5
    key, = board['values']
    task = web.open(key)['presentation']
    assert task['summary']['waiting'] == ['review']
    assert len(task['choices']['Priority']) == 4
    web.browse('sessions')
    assert len(web.search('unmatched')['presentation']['commands']) == 2


def test_scope_replay(web):
    with ExitStack() as stack:
        other = Preview(stack)
        with pytest.raises(ValueError):
            other.interact(web.frame.interaction('selection', web.current['presentation']['tools']['delivery']))
