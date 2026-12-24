import pytest

from ozagia.core import delta_portfolio as delta



@pytest.mark.parametrize('fault', ['valid', 'duplicate', 'cycle', 'missing', 'advisory', 'studio', 'hold', 'rejected'])
def test_projection(fault):
    task = dict(id='ozmastudio:p:design', project='ozmastudio', source='plan', line=1, summary='Design',
                readiness='blocked', blockers=['review'], unknown_dependencies=['review'])
    graph = dict(snapshot_digest='a' * 64, ok=True, members=[dict(id='ozmastudio', revision='b' * 40)],
                 tasks=[task], edges=[], cycles=[], rejected_rows=[], rejected_links=[], counts=dict(ambiguous_task_ids=0))
    if fault == 'duplicate':
        graph['tasks'].append(task)
    elif fault == 'cycle':
        graph['cycles'].append([task['id']])
    elif fault in ('missing', 'advisory'):
        graph['edges'].append({'kind': 'depends_on' if fault == 'missing' else 'impacts',
                               'from': task['id'], 'to': 'absent'})
    elif fault == 'rejected':
        graph['rejected_rows'].append('unknown')
    if fault in ('duplicate', 'cycle', 'missing', 'rejected'):
        with pytest.raises(ValueError):
            delta.inputs(graph)
        return
    data = delta.inputs(graph)
    assert data['edges'] == [] and data['amendment'] is None
    assert data['tasks'][task['id']]['capability'] == 'design-only'
    assert data['tasks'][task['id']]['unresolved'] == ['review']
