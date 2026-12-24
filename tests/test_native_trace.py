from contextlib import ExitStack
from dataclasses import replace
import os

import pytest

from ozagia.core.traceability import Entity, Relation, Trace, BEHAVIOR
from ozagia.native_delivery import Delivery
from ozagia.native_trace import atlas
from ozagia.native_workspace import demo_workspace, run_native
from ozagia.studio_feed import trace_projection


def test_case_specific_coverage_and_provenance():
    with ExitStack() as stack:
        delivery = Delivery(stack)
        graph = atlas(delivery)
        assert graph.gaps() == (['invalid'], [])
        assert set(graph.impacted('delta')) == {'journey', 'story'}
        assert 'story' in graph.paths('symbol', reverse=True, kinds=BEHAVIOR)
        assert 'symbol' in graph.paths('journey', kinds=BEHAVIOR)
        assert set(graph.paths('symbol', reverse=True, bases={'observed'})) == {'proof', 'test'}
        assert not graph.paths('story', bases={'observed'})
        assert graph.requalification([graph.nodes['symbol']]) == {
            'journey': dict(previously_tested=['valid'], missing=['invalid'])}
        with pytest.raises(ValueError):
            graph.requalification([replace(graph.nodes['symbol'], revision='other')])
        assert 'story' not in graph.paths('test', reverse=True, bases={'inferred'})
        projection = trace_projection('atlas', graph)
        assert 'identifier' not in str(projection) and delivery.head not in str(projection)
        assert {e['basis'] for e in projection['edges']} == {'declared', 'inferred', 'observed'}
        assert projection != trace_projection('other', graph)


def test_crash_and_cyclic_dependency_impact():
    nodes = [Entity(k, kind, 'pinned', k) for k, kind in [('s', 'story'), ('j', 'journey'),
             ('t', 'transition'), ('a', 'symbol'), ('b', 'symbol'), ('x', 'symbol'), ('c', 'crash')]]
    s, j, t, a, b, _, c = nodes
    links = [Relation(s, 'requires', j, 'declared', 'spec'), Relation(j, 'includes', t, 'declared', 'spec'),
             Relation(t, 'realized_by', a, 'declared', 'spec'), Relation(a, 'depends_on', b, 'inferred', 'AST'),
             Relation(b, 'depends_on', a, 'inferred', 'AST'), Relation(c, 'crashed_at', b, 'observed', 'frame')]
    graph = Trace(nodes, links)
    assert [e.basis for e in graph.impacted('c')['j']] == ['observed', 'inferred', 'declared', 'declared']
    assert graph.gaps() == (['t'], ['x'])
    for bad in (replace(links[-1], basis='inferred'), replace(links[-1], target=replace(b, revision='old'))):
        with pytest.raises(ValueError):
            Trace(nodes, [bad])


def test_delivery_trace_drilldown():
    with ExitStack() as stack:
        d = Delivery(stack)
        assert 'synthetic example' in d.open('why')['title']
        assert 'Visit 1' in d.open('path:lock')['title']
        d.back()
        d.back()
        d.back()
        d.open('trace')
        assert 'verification' in str(d.open('span'))
        assert 'atlas-check' in str(d.open('visit:0'))
        d.back()
        assert d.back()['focus'] == 'span'
        d.open('go:journey')
        d.open('go:valid')
        page = d.open('go:symbol')
        assert all(basis in str(page) for basis in ['observed', 'inferred', 'declared'])
        assert 'No passing test linked' in str(d.open('gaps'))
        assert 'Symbol' in d.back()['title']
        assert 'Possible impact' in str(d.open('impact'))


def test_behavior_from_diff():
    with ExitStack() as stack:
        d = Delivery(stack)
        d.open('diff')
        d.open('behavior')
        assert d.open('graph')['layout'] == 'graph'
        d.back()
        assert d.back()['focus'] == 'behavior'


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
def test_qt_trace():
    with ExitStack() as stack:
        ws = demo_workspace(stack)
        ws.browse('delivery')
        ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == 'Trace behavior and evidence'))
        run_native(ws, keys=iter(['space', 'render']))
        assert 'Journey' in ws.current['title']
