from contextlib import ExitStack
import os

import pytest

from ozagia.core.journeys import Journey
from ozagia.native_journeys import example
from ozagia.native_workspace import demo_workspace, run_native


def test_machine_only_graph_and_loops():
    data = example().document()
    for actor in data['actors']:
        if actor['kind'] == 'human':
            actor['kind'] = 'device'
    graph = Journey(data)
    assert graph.revision != example().revision
    data['edges'].reverse()
    assert Journey(data).revision == graph.revision
    paths = [['submit', 'revise', 'submit', 'approve', 'index_ok'], ['submit', 'withdraw'],
             ['submit', 'approve', 'index_error']]
    result = graph.coverage(graph.revision, paths)
    assert result['missing_edges'] == result['missing_nodes'] == []
    assert result['outcomes'] == ['published', 'withdrawn', 'failed']
    assert 'withdraw' in graph.coverage(graph.revision, paths[:1])['missing_edges']
    with pytest.raises(ValueError):
        graph.coverage(example().revision, paths)
    for route in [['withdraw'], ['submit'], ['submit', 'withdraw', 'submit'], ['bad']]:
        with pytest.raises(ValueError):
            graph.coverage(graph.revision, [route])


@pytest.mark.parametrize('bad', ['role', 'duplicate', 'orphan', 'trap', 'terminal', 'endpoint'])
def test_invalid_requirements(bad):
    graph = example().document()
    edges = graph['edges']
    if bad == 'role':
        edges[0]['actor'] = 'unknown'
    elif bad == 'duplicate':
        edges.append(edges[0])
    elif bad == 'orphan':
        graph['nodes'].append(dict(id='x', label='Orphan', outcome='cancel'))
    elif bad == 'trap':
        graph['nodes'].append(dict(id='x', label='Trap', outcome='step'))
        edges.extend([dict(edges[0], id='enter', target='x'), dict(edges[0], id='spin', source='x', target='x')])
    elif bad == 'terminal':
        edges[0]['source'] = 'withdrawn'
    else:
        edges[0]['target'] = 'missing'
    with pytest.raises(ValueError):
        Journey(graph)


def open_graph(stack):
    ws = demo_workspace(stack)
    ws.browse('projects')
    def select(label):
        return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))
    select('Publish approved instructions')
    select('User journey · Publish searchable instructions')
    return ws, select


def test_graph_navigation():
    with ExitStack() as stack:
        ws, select = open_graph(stack)
        assert ws.current['layout'] == 'graph'
        assert 'agent' in str(select('Draft ready'))
        assert 'human' in str(select('Submit draft'))
        select('Request changes')
        select('Submit draft')
        assert 'service' in str(select('Approve'))
        assert 'failure' in str(select('Report failure'))
        assert ws.back()['layout'] == 'graph'
        assert 'User journey' in str(ws.back())


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_graph_qt():
    with ExitStack() as stack:
        ws, _ = open_graph(stack)
        run_native(ws, keys=iter(['space', 'render']))
        assert 'Handbook author (agent)' in str(ws.current)
