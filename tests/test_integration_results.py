from types import SimpleNamespace

import pytest

from ozagia.core import integration_results as ir


def test_reconcile_requires_pinned_capture(tmp_path):
    with pytest.raises(ValueError):
        ir.reconcile(tmp_path, tmp_path)
    (tmp_path / (next(iter(ir.DELIVERIES)) + '.json')).write_text('[]')
    with pytest.raises(ValueError):
        ir.reconcile(tmp_path, tmp_path)


@pytest.mark.parametrize('fault', ['valid', 'snapshot', 'result', 'scope', 'claim', 'missing'])
@pytest.mark.parametrize('snapshot', sorted(ir.TRACKING_SNAPSHOTS))
def test_partial_claim_reconstruction(tmp_path, monkeypatch, fault, snapshot):
    folder = tmp_path / 'sdk-integration-results'
    folder.mkdir()
    member = dict(id='ozma-sdk', root=str(tmp_path))
    graph = dict(snapshot_digest=snapshot, members=[member])
    rows = {}
    results = {}
    monkeypatch.setattr(ir, 'reconcile', lambda *_: dict(verified=True, acceptance=None))

    def add(project, kind, inputs, callback):
        scope = dict(project=project, kind=kind, inputs=ir.digest(inputs), snapshot=snapshot, parents={})
        key = ir.digest(scope)
        results[key] = callback()
        rows[key] = dict(scope=scope, result=results[key], digest=ir.digest(results[key]))
        return key

    stages = {}
    ir.register(SimpleNamespace(state=tmp_path, snapshot=snapshot, results=results, add=add), stages, member)
    row, = rows.values()
    if fault == 'snapshot':
        graph['snapshot_digest'] = ir.V78 if snapshot == ir.V79 else ir.V79
    elif fault == 'result':
        row['result']['acceptance'] = True
    elif fault == 'scope':
        row['scope']['parents'] = {'other': 'changed'}
    elif fault == 'claim':
        stages['integration_results']['acceptance'] = True
    elif fault == 'missing':
        folder.rmdir()

    def audit():
        ir.audit(tmp_path, graph, stages, stages, lambda key, kind: row)

    if fault == 'valid':
        audit()
    else:
        with pytest.raises(ValueError):
            audit()


def test_v80_integration_readback_is_bound_to_original_capture(tmp_path,monkeypatch):
    (tmp_path/'sdk-integration-results').mkdir()
    key = '6b8022028097da3c2cabf16d567c30eb4bf48fc41da8e39852aaa03cd76b01e0'
    graph = dict(snapshot_digest=ir.V80,members=[dict(id='ozma-sdk',root=str(tmp_path))])
    value = dict(verified=True,acceptance=None)
    monkeypatch.setattr(ir,'reconcile',lambda *_:value)
    scope = dict(project='ozma-sdk',kind=ir.KIND,snapshot=ir.V80,parents={},
                 inputs='cd7f6154aa9ccf942e67ccd3f2af8ff4030df46e4121ec266c6a5f6308c31edd')
    packet = dict(integration_results=dict(value,record=key))
    def read(record,kind):
        if record!=key or kind!=ir.KIND:
            raise ValueError('changed record')
        return dict(scope=scope,result=value,digest=ir.digest(value))
    ir.audit(tmp_path,graph,packet,packet,read)
    with pytest.raises(ValueError):
        ir.audit(tmp_path,dict(graph,snapshot_digest=ir.V79),packet,packet,read)
    monkeypatch.setattr(ir,'DELIVERIES',{})
    with pytest.raises(ValueError):
        ir.audit(tmp_path,graph,packet,packet,read)
