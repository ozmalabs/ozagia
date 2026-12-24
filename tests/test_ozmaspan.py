import json
import os

import pytest

from scripts.ozmaspan_example import events
from ozagia.core.journey_slo import Objective
from ozagia.core.ozmaspan import Traversal, assess, identity, validate
from ozagia.native_journeys import example
from ozagia import native_ozmaspan as ui


@pytest.mark.parametrize('bad', [dict(actor=''), dict(predecessors=['demo/run1/e1']), dict(id='a/b'),
    dict(trace_id='a' * 32), dict(trace_id='0' * 32, span_id='b' * 16), dict(extra='x'), dict(time_ns='01'),
    dict(time_ns=str(2**64)), dict(time_ns=0), dict(observed_ns='0'), dict(coverage='ok'), dict(epoch='a\n'),
    dict(predecessors=['a/b/c'] * 2), dict(predecessors=['a/b/c'] * 129), dict(graph={})])
def test_validation(bad):
    with pytest.raises(ValueError):
        validate(events()[0] | bad)


def test_retry_preserves_occurrence_not_timestamp_order():
    rows = events()
    rows[2]['time_ns'] = '1'
    walk = Traversal([rows[0], *reversed(rows)], finalized=True)
    assert walk.route('launch', example()) == ['submit', 'revise', 'submit', 'approve', 'index_ok']
    assert len(walk.events) == 5 and not walk.concurrent
    rows[1]['phase'] = 'failed'
    assert walk.events[1]['phase'] == 'completed'
    with pytest.raises(ValueError, match='Conflicting'):
        Traversal([*rows, walk.events[1]])
    with pytest.raises(ValueError, match='Mixed'):
        Traversal([rows[0], rows[1] | dict(occurrence='other')])
    with pytest.raises(ValueError, match='limit'):
        Traversal([rows[0]] * 4097)


def test_fork_join_gaps_and_cycles():
    rows = events()
    rows[2]['predecessors'] = [identity(rows[0])]
    rows[3]['predecessors'] = [identity(rows[1]), identity(rows[2])]
    walk = Traversal(reversed(rows), finalized=True)
    assert walk.concurrent and walk.complete
    with pytest.raises(ValueError, match='unordered'):
        walk.route('launch', example())
    gap = Traversal(rows[1:], finalized=True)
    assert gap.missing == {'demo/run1/e1'} and not gap.complete
    rows[0]['predecessors'] = [identity(rows[-1])]
    with pytest.raises(ValueError, match='cycle'):
        Traversal(rows)


@pytest.mark.parametrize('change', [dict(direction='reverse'), dict(purpose='inspection'), dict(phase='started'),
                                   dict(basis='inferred'), dict(coverage='partial'), dict(actor='reviewer')])
def test_not_execution_evidence(change):
    rows = events()
    rows[0].update(change)
    with pytest.raises(ValueError):
        Traversal(rows, finalized=True).route('launch', example())


def test_objective_requires_owner_inputs():
    graph = example()
    goal = Objective(graph.revision, 0, 100, 10, 999000, frozenset({'published'}))
    rows = events()
    start = dict(attempt='publish1', at_ms=1, revision=graph.revision)
    finish = dict(start, at_ms=10, met_expectations=True, edges=[r['edge'] for r in rows])
    def check(walks):
        return assess(goal, 'launch', graph, [start], [finish], walks, complete=True)
    assert check([])['status'] == 'unknown'
    assert check([Traversal(rows)])['status'] == 'unknown'
    walk = Traversal(rows, finalized=True)
    assert check([walk])['status'] == 'met'
    finish['met_expectations'] = False
    assert check([walk])['status'] == 'missed'
    finish['edges'] = ['submit', 'withdraw']
    with pytest.raises(ValueError, match='contradicts'):
        check([walk])


def test_studio_projection_and_redaction():
    rows = events()
    args = dict(source='demo', aperture='test', scope='fixture', generation=1, revision=1)
    snapshot, overlay = ui.project(Traversal(rows, finalized=True), 'launch', example(), **args)
    assert overlay['complete'] and overlay['visits'][2]['predecessors'] == ['v2']
    assert all(set(e) == {'source', 'target', 'kind'} for e in snapshot['graph']['edges'])
    assert not any(x in str((snapshot, overlay)) for x in ('publish1', 'run1', 'reviewer', 'index_ok'))
    with pytest.raises(ValueError):
        ui.project(Traversal(rows), 'other', example(), **args)
    with pytest.raises(ValueError, match='finalized'):
        ui.project(Traversal(rows), 'launch', example(), **args)
    rows[-1]['graph']['revision'] = 'new'
    with pytest.raises(ValueError, match='revision'):
        ui.project(Traversal(rows, finalized=True), 'launch', example(), **args)


def test_cli(tmp_path, monkeypatch):
    path = tmp_path / 'capture.json'
    path.write_text(json.dumps(events()))
    views = []
    monkeypatch.setattr(ui, 'run_terminal', lambda ws: views.append(ws.current))
    ui.main([str(path), '--terminal'])
    assert 'unconfirmed' in views[0]['title']
    path.write_text('[{"id":1,"id":2}]')
    with pytest.raises(SystemExit):
        ui.main([str(path), '--terminal'])


def test_partial_v2():
    rows = events()[1:]
    _, overlay = ui.project(Traversal(rows, finalized=True), 'launch', example(), version=2,
                            source='demo', aperture='test', scope='fixture', generation=1, revision=2)
    assert not overlay['complete'] and overlay['visits'][0]['missingPredecessors']
    assert 'demo/run1' not in str(overlay)
    assert all(type(v['edgeIndex']) is int for v in overlay['visits'])


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
def test_qt():
    inspector = ui.Inspector(Traversal(events()))
    ws = ui.Workspace({}, 'Local observation', factories={'code': lambda: inspector})
    ws.browse('code')
    ws.open(ws.current['rows'][2]['id'])
    ui.run_native(ws, keys=iter(['render']))
    assert 'Predecessor 2' in str(ws.current)
    ws.open(ws.current['rows'][-1]['id'])
    assert 'Visit 2' in ws.current['title']
