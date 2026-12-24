import pytest

from ozagia.core import delta_portfolio as delta


def test_v80_delta_history_requires_the_same_parent_and_inputs(monkeypatch):
    key = '3a4df2e4431535b23814d8306685c756d2aa65a1d1bc45865eb952e3fdcfa94b'
    parent = '6552e2e918076becfeb6c6c7bd92f14ebb6b3709e775f0f92ba242c77081b46f'
    proof = 'b64059ed58d8e8f4729c337c0d1af54407c67bdf6a2ea667be33b40ce0abcb2f'
    data = 'c1b25f6b3585b3fd63091b9bbbbce21a41223c5b9cbeeb388db75cd33e70bdbb'
    monkeypatch.setattr(delta,'scope',lambda value:[delta.REV,delta.ARCHIVE,value,
        '672002bcd421d3383a95eeacea388e659b51be0c391725e2635d718499feb583','new reader'])
    binding = dict(project='ozagia',kind=delta.KIND,snapshot=delta.V80,parents={parent:proof},
                   inputs=delta.digest(delta.scope(data)))
    assert delta.audit_key(binding,key,data)==key
    assert delta.audit_key(binding,key,'changed')!=key
    assert delta.audit_key(dict(binding,parents={}),key,data)!=key
    assert delta.audit_key(dict(binding,snapshot=delta.V79),key,data)!=key
    assert delta.audit_key(binding,None,data)==delta.digest(binding)!=key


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
