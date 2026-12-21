from copy import deepcopy

import pytest

from ozagia.core import integration_results as ir, schedule_delivery as schedule
from ozagia.core.work_generation import Worklist, digest


@pytest.mark.parametrize('fault', ['valid', 'result', 'parent', 'claim', 'revision', 'missing'])
def test_dependent_reconciliation_after_restart(tmp_path, monkeypatch, fault):
    folder = tmp_path / 'sdk-integration-results'
    folder.mkdir()
    capture = folder / (schedule.FIX + '.json')
    capture.write_text('[]')
    member = dict(id='ozma-sdk', root=str(tmp_path))
    graph = dict(snapshot_digest=ir.V78, members=[member])
    calls = []
    monkeypatch.setattr(ir, 'reconcile', lambda *_: dict(deliveries={}))
    monkeypatch.setattr(schedule, 'capture', lambda *_: dict(verified=True))

    def replay(*args):
        calls.append('replayed')
        return schedule.expected()

    monkeypatch.setattr(schedule, 'replay', replay)

    def allocate(items, done):
        return dict(selected=[i['id'] for i in items], dispatch_authorized=False, deferred={}, next_ms=None)

    for step in range(5):
        work = Worklist(tmp_path, ir.V78, allocate)
        stages = {}
        ir.register(work, stages, member)
        assert ('integration_results' in stages) == (step >= 3)
        assert bool(work.execute()) == (step < 3)
    assert calls == ['replayed']
    queue = deepcopy(stages)
    claim = queue['integration_results']['schedule']
    if fault == 'claim':
        claim['verified'] = False
    elif fault == 'revision':
        claim['revision'] = schedule.BASE
    elif fault == 'missing':
        capture.unlink()

    def read(key, kind):
        import json
        row = json.loads((tmp_path / ('generated-' + ir.V78) / (key + '.json')).read_bytes())
        if fault == 'result' and kind == schedule.KIND:
            row['result']['baseline']['errors'] = {}
            row['digest'] = digest(row['result'])
        if fault == 'parent' and kind == schedule.CI:
            row['scope']['parents'].pop(claim['check'])
        return row

    if fault == 'valid':
        ir.audit(tmp_path, graph, stages, queue, read)
    else:
        with pytest.raises(ValueError):
            ir.audit(tmp_path, graph, stages, queue, read)
