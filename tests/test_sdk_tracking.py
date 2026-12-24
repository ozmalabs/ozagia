from types import SimpleNamespace

import pytest

from ozagia.core import sdk_tracking as tracking


@pytest.mark.parametrize("tip", [None, "invalid", "c" * 40, tracking.sdk_tip.REV])
@pytest.mark.parametrize("snapshot", sorted(tracking.TRACKING_SNAPSHOTS))
def test_successor_never_inherits_comparison(tmp_path, monkeypatch, tip, snapshot):
    monkeypatch.setattr(tracking.sdk_tip, "tracking", lambda state: state / "main")
    if tip:
        (tmp_path / "main").write_text(tip + "\n")
    records = {}
    results = {}

    def add(project, kind, inputs, callback):
        scope = dict(
            project=project,
            kind=kind,
            inputs=tracking.digest(inputs),
            snapshot=snapshot,
            parents={},
        )
        key = tracking.digest(scope)
        results[key] = callback()
        records[key] = dict(scope=scope, result=results[key], digest=tracking.digest(results[key]))
        return key

    work = SimpleNamespace(snapshot=snapshot, state=tmp_path, add=add, results=results)
    stages = {}
    tracking.register(work, stages)
    packet = stages["sdk_tip"]
    assert (
        packet["tracking"] == tip
        and packet["status"] != "compared"
        and packet["acceptance"] is None
    )

    def audit(queue):
        tracking.audit(
            dict(snapshot_digest=work.snapshot),
            stages,
            queue,
            lambda key, kind: records[key],
            tmp_path,
        )

    audit(stages)
    with pytest.raises(ValueError):
        audit(dict(sdk_tip=dict(packet, status="compared")))
    (tmp_path / "main").write_text("d" * 40 + "\n")
    with pytest.raises(tracking.consumer_intake.InputChanged):
        audit(stages)


@pytest.mark.parametrize('snapshot,tip,expected,reader', [
    (tracking.V79, 'b9ab5883ab8a86caa43f25588731cd3451219f9f',
     'af4f943146268ce7d4107978e053fa3ff48efb50db1a242cd862fbcda8c4222b',
     'e36bee38774e3427afb2a6f62f21e941f66d34c0da873675789d3a1d7c0259f5'),
    (tracking.V80, 'c7576bc8ea9d684ee45583746ee525d930793839',
     '0b9da51f51fd5d2c4134530d66f668b23347ba4a9cea6996f92cf3c0d05a62e6',
     'abe8f489bbda528ba0762e894f2cd3577c1a27a7ad4ea3032ebe930e1ea684b0'),
])
def test_old_tracking_observation_only_for_original_snapshot(snapshot,tip,expected,reader):
    value = tracking.report(tip)
    queue = dict(sdk_tip=dict(record=expected, **value))

    def read(key, kind):
        if key != expected:
            raise ValueError("different scope")
        inputs = [
            tip,
            reader,
            "8536844c74994bc2488cf84980363311a06174c6e2424e037278b019f5cd1088",
        ]
        return dict(
            scope=dict(
                project="ozma-sdk",
                kind=kind,
                snapshot=snapshot,
                inputs=tracking.digest(inputs),
                parents={},
            ),
            result=value,
            digest=tracking.digest(value),
        )

    tracking.audit(dict(snapshot_digest=snapshot), queue, queue, read)
    for other in tracking.TRACKING_SNAPSHOTS - {snapshot}:
        with pytest.raises(ValueError):
            tracking.audit(dict(snapshot_digest=other), queue, queue, read)
