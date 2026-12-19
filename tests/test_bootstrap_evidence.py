import json
from pathlib import Path

import pytest

from ozagia.core import bootstrap_evidence as evidence
from ozagia.core.work_generation import Worklist


def test_writer_boundary_requires_append_under_lock():
    from ozagia.core.writer_review import inspect_boundary

    raw = b"class OutcomeStore:\n def _execute(self):\n  with _locked(self):\n   replay()\n   append()\n"
    spec = {"OutcomeStore._execute": ("_locked", "replay", "append")}
    assert inspect_boundary(raw, spec)["anchors"]["OutcomeStore._execute"][-1]["line"] == 5
    with pytest.raises(ValueError):
        inspect_boundary(raw.replace(b"   append()", b"  append()"), spec)


def test_triage_reserves_operator_decisions_for_conflicts(tmp_path):
    from ozagia.core.bootstrap_review import triage

    w = Worklist(tmp_path, "a" * 64, None)
    stages = dict(requirements={"t": dict(stage="adapter_required")}, combined_ranges="batch")
    report = triage(stages, None, w)
    assert not report["operator_decisions"] and report["engineering"]["adapter_required"] == ["t"]
    assert not report["dispatch_authorized"] and report["approval"] is None
    w.results["batch"] = dict(verified=False, cycle=["x", "y", "x"])
    assert triage(stages, None, w)["operator_decisions"][0]["tasks"] == ["x", "y", "x"]


def test_gate_packet_never_promotes_a_blocked_task():
    from ozagia.core.bootstrap_review import GATES, gate_packet

    tasks = [
        dict(
            id="ozagia-bootstrap:ozma-bootstrap-01:" + name,
            local_id=name,
            project="ozagia-bootstrap",
            plan="ozma-bootstrap-01",
            source="plan.md",
            line=i,
            owner="unknown",
            summary=name,
            needs=["B0"],
            blockers=["B0"],
            readiness="blocked",
        )
        for i, name in enumerate(GATES, 1)
    ]
    graph = dict(snapshot_digest="s", tasks=tasks)
    labels = {label for names, _ in GATES.values() for label in names}
    report = dict(snapshot="s", pins={}, checks={k: dict(record=k) for k in labels})
    review = dict(consistent=True, observations={k: "digest" for k in labels})
    packet = gate_packet(graph, report, review)
    assert not packet["live_handover"] and not packet["dispatch_authorized"]
    assert all(
        g["readiness"] == "blocked" and g["acceptance"] is None for g in packet["gates"].values()
    )
    assert not packet["gates"][tasks[-1]["id"]]["evidence"]
    with pytest.raises(ValueError):
        gate_packet(graph, report, dict(review, consistent=False))


def test_review_refuses_changed_observation_and_handover_claim(tmp_path):
    from ozagia.core.bootstrap_review import read_record, reconcile
    from ozagia.core.work_generation import digest

    scope = dict(snapshot="s")
    key = digest(scope)
    path = tmp_path / (key + ".json")
    row = dict(
        scope=scope,
        result={"ok": True},
        digest=digest({"ok": True}),
        approval=None,
        dispatch_authorized=False,
        status="observed",
    )
    path.write_text(json.dumps(row))
    assert read_record(tmp_path, key, "s") == row
    path.write_text(json.dumps(dict(row, result={"ok": False})))
    with pytest.raises(ValueError):
        read_record(tmp_path, key, "s")
    with pytest.raises(ValueError):
        reconcile(tmp_path, dict(snapshot="s", live_handover=True), dict(snapshot_digest="s"))


def test_nested_rust_test_does_not_inflate_parent_totals():
    text = """test helper ... ok
test parent ...{space}
running 1 test
test helper ... ok
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out;
ok
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;
"""
    text = text.format(space=" ")
    assert evidence.rust_inventory(text) == ["helper", "parent"]
    assert not evidence.rust_inventory(text.replace("2 passed", "3 passed"))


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
    from ozagia.core import bootstrap_review

    monkeypatch.setattr(
        bootstrap_review, "reconcile", lambda *_: dict(consistent=False, failures=["recovery"])
    )
    snap = "a" * 64
    (tmp_path / "implementation.json").write_text(json.dumps(dict(snapshot=snap, requirements={})))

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
    assert json.loads((tmp_path / "handover-review.json").read_bytes())["consistent"] is False
    assert result["review_required"] == ["recovery"]
    assert (
        result["approval"] is None
        and not result["live_handover"]
        and not result["dispatch_authorized"]
    )
