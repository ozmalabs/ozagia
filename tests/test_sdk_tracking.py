from types import SimpleNamespace

import pytest

from ozagia.core import sdk_tracking as tracking


@pytest.mark.parametrize('tip', [None, 'invalid', 'c' * 40, tracking.sdk_tip.REV])
@pytest.mark.parametrize('snapshot', [tracking.V78, tracking.V79])
def test_successor_never_inherits_comparison(tmp_path, monkeypatch, tip, snapshot):
    monkeypatch.setattr(tracking.sdk_tip, 'tracking', lambda state: state / 'main')
    if tip:
        (tmp_path / 'main').write_text(tip + '\n')
    records = {}
    results = {}

    def add(project, kind, inputs, callback):
        scope = dict(project=project, kind=kind, inputs=tracking.digest(inputs), snapshot=snapshot, parents={})
        key = tracking.digest(scope)
        results[key] = callback()
        records[key] = dict(scope=scope, result=results[key], digest=tracking.digest(results[key]))
        return key

    work = SimpleNamespace(snapshot=snapshot, state=tmp_path, add=add, results=results)
    stages = {}
    tracking.register(work, stages)
    packet = stages['sdk_tip']
    assert packet['tracking'] == tip and packet['status'] != 'compared' and packet['acceptance'] is None

    def audit(queue):
        tracking.audit(dict(snapshot_digest=work.snapshot), stages, queue, lambda key, kind: records[key], tmp_path)

    audit(stages)
    with pytest.raises(ValueError):
        audit(dict(sdk_tip=dict(packet, status='compared')))
    (tmp_path / 'main').write_text('d' * 40 + '\n')
    with pytest.raises(tracking.consumer_intake.InputChanged):
        audit(stages)
