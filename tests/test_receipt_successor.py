from ozagia.core import connected_fixture as fixture, enrollment, media_delivery


def test_v82_requires_all_reviewed_bindings(monkeypatch):
    snapshot = '9de983880dca8c026d79a2f90de16150fd7394eaa428c2507f22f838b4a2ab6e'
    pair = ('c506a4ae5d2b4d03390085a7ce18157b42fd85d96102401ea226436ed7ee7a0b',
            '70fa1edc636a8689bf17da1a9620f6197a69389432adf3fa41be99d875318d19')
    assert fixture.TRACKING_VERSIONS[82] == snapshot
    assert snapshot in fixture.HANDOVER & fixture.DELIVERY_SNAPSHOTS
    assert enrollment.compatible(snapshot,pair)
    assert not enrollment.compatible(snapshot,fixture.BINDINGS[fixture.V81])
    assert not enrollment.compatible(fixture.V81,pair)
    for module,attr in ((fixture,'BINDINGS'),(enrollment,'SUCCESSORS')):
        with monkeypatch.context() as change:
            change.delitem(getattr(module,attr),snapshot)
            assert not enrollment.compatible(snapshot,pair)
    for module,attr in ((media_delivery,'REVIEWED_SNAPSHOTS'),(enrollment,'FOLLOWUP_SNAPSHOTS')):
        with monkeypatch.context() as change:
            change.setattr(module,attr,getattr(module,attr)-{snapshot})
            assert not enrollment.compatible(snapshot,pair)


def test_v81_requires_all_reviewed_bindings(monkeypatch):
    snapshot = '39a417f7abfd93b0a2f8706e87d33be733415bdc592aa9e55c59e728169ec642'
    pair = ('b265579d1b1abd5dece39a2a33b74af0d9b56d7d1afc058b2f684d10f18119cd',
            'f0b3d9e714d5a3ad02bd08df637b68a7f87fedfca3dd40c748d4f52bd2512aec')
    assert fixture.TRACKING_VERSIONS[81] == snapshot
    assert snapshot in fixture.HANDOVER & fixture.DELIVERY_SNAPSHOTS
    assert enrollment.compatible(snapshot,pair)
    assert not enrollment.compatible(snapshot,fixture.BINDINGS[fixture.V80])
    assert not enrollment.compatible(fixture.V80,pair)
    for module,attr in ((fixture,'BINDINGS'),(enrollment,'SUCCESSORS')):
        with monkeypatch.context() as change:
            change.delitem(getattr(module,attr),snapshot)
            assert not enrollment.compatible(snapshot,pair)
    for module,attr in ((media_delivery,'REVIEWED_SNAPSHOTS'),(enrollment,'FOLLOWUP_SNAPSHOTS')):
        with monkeypatch.context() as change:
            change.setattr(module,attr,getattr(module,attr)-{snapshot})
            assert not enrollment.compatible(snapshot,pair)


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
