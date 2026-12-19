import json
from pathlib import Path

import pytest

from ozagia.core import bootstrap_evidence as evidence
from ozagia.core.work_generation import Worklist


def test_producer_predicate_repair_is_review_only(tmp_path):
    from ozagia.core.identity_review import FILE, OLD, repair

    target = tmp_path / FILE
    target.parent.mkdir()
    raw = f'def test_native_order():\n    producer = "producer"\n    return lambda: {OLD}\n'
    target.write_text(raw)
    report, candidate = repair(tmp_path, "revision", "snapshot")
    assert report["status"] == "review_required" and len(report["baseline"]) == 2
    assert len(report["attempts"]) == 1 and not report["attempts"][0]["failed"]
    assert target.read_text() == raw and candidate != raw and report["approval"] is None


def test_reimport_rejects_hidden_approval_or_missing_edges():
    tasks = [dict(id="a:p:" + key, status="open", needs=[]) for key in ["I1", "I2", "G"]]
    before = ([*tasks[:2], dict(tasks[2], needs=["I1–I2"])], [])
    after = ([*tasks[:2], dict(tasks[2], needs=["I1", "I2"])], [])
    edges = [["a:p:G", t["id"]] for t in tasks[:2]]
    assert evidence.compare_rows(before, after, edges)["removed_ranges"] == [["a:p:G", "I1–I2"]]
    with pytest.raises(ValueError):
        evidence.compare_rows(before, after, edges[:1])
    after[0][2]["status"] = "done"
    with pytest.raises(ValueError):
        evidence.compare_rows(before, after, edges)


def test_bootstrap_restart_never_replays_or_confers_handover(tmp_path, monkeypatch):
    snap = "a" * 64
    (tmp_path / "implementation.json").write_text(json.dumps(dict(snapshot=snap)))

    def allocate(items, done):
        return dict(
            selected=[item["id"] for item in items[:1]],
            deferred={},
            next_ms=None,
            dispatch_authorized=False,
        )

    calls = []

    def check(name, *args):
        calls.append(name)
        return dict(verified=name != "recovery")

    monkeypatch.setattr(evidence, "inventory", lambda *args: dict(commands=["a"]))
    monkeypatch.setattr(evidence, "parity", lambda *args: dict(verified=True))
    monkeypatch.setattr(evidence, "offline_check", check)
    for _ in range(10):
        work = Worklist(tmp_path, snap, allocate)
        evidence.bootstrap(
            work,
            dict(snapshot_digest=snap),
            dict(snapshot_digest=snap),
            lambda *_: b"pin",
            tmp_path,
            Path("src"),
            None,
            None,
            "hash",
            tmp_path,
        )
        work.execute()
    result = json.loads((tmp_path / "bootstrap.json").read_bytes())
    assert sorted(calls) == sorted(evidence.SUITES)
    assert result["review_required"] == ["recovery"]
    assert (
        result["approval"] is None
        and not result["live_handover"]
        and not result["dispatch_authorized"]
    )
