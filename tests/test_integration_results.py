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
@pytest.mark.parametrize('snapshot', [ir.V78, ir.V79])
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
