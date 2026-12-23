from types import SimpleNamespace

import pytest

from ozagia.core import sdk_tracking as tracking


@pytest.mark.parametrize("tip", [None, "invalid", "c" * 40, tracking.sdk_tip.REV])
@pytest.mark.parametrize("snapshot", [tracking.V78, tracking.V79, tracking.V80])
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


def test_old_tracking_observation_only_for_original_snapshot():
    tip = "b9ab5883ab8a86caa43f25588731cd3451219f9f"
    expected = "af4f943146268ce7d4107978e053fa3ff48efb50db1a242cd862fbcda8c4222b"
    value = tracking.report(tip)
    queue = dict(sdk_tip=dict(record=expected, **value))

    def read(key, kind):
        if key != expected:
            raise ValueError("different scope")
        inputs = [
            tip,
            "e36bee38774e3427afb2a6f62f21e941f66d34c0da873675789d3a1d7c0259f5",
            "8536844c74994bc2488cf84980363311a06174c6e2424e037278b019f5cd1088",
        ]
        return dict(
            scope=dict(
                project="ozma-sdk",
                kind=kind,
                snapshot=tracking.V79,
                inputs=tracking.digest(inputs),
                parents={},
            ),
            result=value,
            digest=tracking.digest(value),
        )

    tracking.audit(dict(snapshot_digest=tracking.V79), queue, queue, read)
    with pytest.raises(ValueError):
        tracking.audit(dict(snapshot_digest=tracking.V80), queue, queue, read)
