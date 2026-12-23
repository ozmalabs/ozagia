from ozagia.core import connected_fixture as fixture, enrollment, media_delivery


def test_fresh_receipt_successor(monkeypatch):
    snapshot = "9f30a795f897aaf2bc84e188ef7670b4bd70bff00c2b7cf95f7784c393a8fd12"
    pair = (
        "2aec040f04f7b5a1adfcba80b7f71eef5eb650f5e7df6951e9d0d58c7441d496",
        "5b6b3d46105bb777acf8ff5d0923a98dfaca9219e1898a7570af05e63cecf874",
    )
    assert enrollment.compatible(snapshot, pair)
    assert not enrollment.compatible(snapshot, fixture.BINDINGS[fixture.V79])
    assert not enrollment.compatible(fixture.V79, pair)
    monkeypatch.setattr(
        enrollment, "FOLLOWUP_SNAPSHOTS", enrollment.FOLLOWUP_SNAPSHOTS - {snapshot}
    )
    assert not enrollment.compatible(snapshot, pair)


def test_exact_rehearsal_binding(monkeypatch):
    snapshot = "d532a84c07245413c5defe5184cf205081e5b4f0f6be6b6a1b58108f66e0c31a"
    pair = (
        "fe3a3ff682b83785feafe454dc21fdd8ca8166b04c44a5606298d0fd375a30fd",
        "b80842071db15157c27e7d50b69025f1f1eeb0d42831ef30a19141e5b5337220",
    )
    assert enrollment.compatible(snapshot, pair)
    assert not enrollment.compatible(snapshot, fixture.BINDINGS[fixture.V78])
    assert not enrollment.compatible(fixture.V78, pair)
    assert not enrollment.compatible(snapshot, pair[::-1])
    monkeypatch.setattr(
        media_delivery, "REVIEWED_SNAPSHOTS", media_delivery.REVIEWED_SNAPSHOTS - {snapshot}
    )
    assert not enrollment.compatible(snapshot, pair)
