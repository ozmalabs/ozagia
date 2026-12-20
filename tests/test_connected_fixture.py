import pytest

from ozagia.core import connected_fixture as fixture
from ozagia.core.work_generation import Worklist


@pytest.mark.parametrize("snapshot", list(fixture.BINDINGS))
def test_scheduler_requires_successful_producer_and_does_not_replay(
    tmp_path, monkeypatch, snapshot
):
    monkeypatch.setattr(fixture, "historical_input", lambda p, s: p)
    work = Worklist(
        tmp_path,
        snapshot,
        lambda items, done: dict(
            selected=[i["id"] for i in items[:1]],
            dispatch_authorized=False,
            next_ms=None,
            deferred={},
        ),
    )
    checks = {name: name for name in ("journal", "admission", "recovery", "coordination")}
    row = dict(
        check="check", proposal="proposal", verification="verification", stage="review_required"
    )
    impl = dict(requirements={fixture.TASK: row})
    calls = []

    def register():
        return fixture.register(work, impl, checks, {}, None, None, None)

    def produce(*args):
        calls.append("producer")
        return {"done": True}

    def consume(work, key, *args):
        assert work.results[key] == {"done": True}
        calls.append("consumer")
        return {"verified": True}

    monkeypatch.setattr(fixture, "produce", produce)
    monkeypatch.setattr(fixture, "consume", consume)

    def rollback(work, key, check, *args):
        assert work.results[key]["done"] and work.results[check]["verified"]
        calls.append("rollback")
        return dict(verified=True)

    monkeypatch.setattr(fixture, "rollback", rollback)
    monkeypatch.setattr(
        fixture, "controls", lambda *_: calls.append("controls") or dict(verified=True)
    )
    assert register() is None and not work.pending
    work.results.update({name: dict(verified=True) for name in checks})
    work.results.update(
        check=dict(task=fixture.TASK), proposal={}, verification=dict(verified=True)
    )
    assert register() is None and not work.pending
    impl["candidate_review"] = dict(verification="edges")
    work.results["edges"] = dict(
        verified=True,
        snapshot=snapshot,
        candidates={
            fixture.TASK: dict(
                prerequisites=["ozma-sdk:meta:G03"], revision=fixture.SDK, mode="review_only"
            )
        },
        dependents={
            "ozma-sdk:meta:G09": dict(
                candidates=[fixture.TASK],
                other_blockers=[],
                verified_at_import=["ozma-sdk:meta:G06"],
            )
        },
    )
    for step in ("producer", "consumer", "rollback", "controls"):
        assert register() is None and len(work.pending) == (2 if step == "rollback" else 1)
        job = next(iter(work.pending.values()))[0]
        assert job["demand"]["heavy"] == 1 and job["pools"] == ["offline"]
        assert work.execute() and calls[-1] == step
    link = register()
    assert link["producer"] != link["consumer"] and not work.execute()
    assert calls == ["producer", "consumer", "rollback", "controls"]


@pytest.mark.parametrize("fault", ["missing", "duplicate", "symlink", "changed"])
def test_rollback_requires_one_exact_local_backup(tmp_path, fault):
    folder = tmp_path / ".ozagia/edits/backups"
    folder.mkdir(parents=True)
    path = folder / "first_consumer.json"
    path.write_bytes(b"{}\n")
    assert fixture.only_backup(tmp_path, fixture.ORIGINAL) == path
    if fault == "missing":
        path.unlink()
    elif fault == "duplicate":
        (folder / "second_consumer.json").write_bytes(b"{}\n")
    elif fault == "changed":
        path.write_bytes(b"other")
    else:
        target = tmp_path / "other"
        path.rename(target)
        path.symlink_to(target)
    with pytest.raises(ValueError):
        fixture.only_backup(tmp_path, fixture.ORIGINAL)


def test_missing_or_stale_links_fail_closed(tmp_path):
    with pytest.raises(ValueError):
        fixture.audit_link(tmp_path, fixture.SNAP, {}, {}, None)
    with pytest.raises(ValueError):
        fixture.audit_link(tmp_path, "new", {}, dict(connected_fixture={}), None)
    fixture.audit_link(tmp_path, "new", {}, {}, None)


def test_reject_changed_portfolio_before_creating_storage(tmp_path):
    (tmp_path / "graph.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        fixture.produce(tmp_path / "unused", None, None, tmp_path)
    assert not (tmp_path / "unused").exists()


def test_receipt_refresh_only_selects_historical_input(tmp_path, monkeypatch):
    folder = tmp_path / "portfolio-v75"
    folder.mkdir()
    for name in ("graph.json", "queue.json"):
        (folder / name).write_bytes(b"{}")
    with pytest.raises(ValueError):
        fixture.historical_input(folder, fixture.REFRESH)
    monkeypatch.setitem(
        fixture.BINDINGS, fixture.REFRESH, (fixture.file_hash(folder / "graph.json"),) * 2
    )
    assert fixture.historical_input(folder, fixture.REFRESH) == tmp_path / "portfolio-v74"
    with pytest.raises(ValueError):
        fixture.historical_input(folder, "unknown")
