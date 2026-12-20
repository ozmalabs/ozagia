import json
import pytest
from ozagia.core import followup_history as m


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "lost",
        "duplicate",
        "parent",
        "grant",
        "scope",
        "evidence",
        "no_log",
        "blocked",
        "interrupt",
        "summary",
        "wrong_pool",
    ],
)
def test_followup_history(tmp_path, monkeypatch, fault):
    snap = "a" * 64
    task = m.PREFIX + "C0"
    parent = "b" * 64 + ".json"
    common = dict(task=task, snapshot=snap, status="suite_passed", dispatch_authorized=False)
    suite = dict(
        common,
        approval=None,
        revision=m.BASE,
        executed=True,
        result=dict(count=4, errors=[], failures=0),
    )
    (tmp_path / parent).write_text(json.dumps(dict(common, evidence=suite)))
    latest = dict(
        snapshot=snap,
        candidates={task: dict(disposition="suite_passed", revision=m.BASE, record=parent)},
    )
    (tmp_path / "latest.json").write_text(json.dumps(latest))
    summary = dict(
        snapshot=snap, approval=None, dispatch_authorized=False, followup={"C0": "review_required"}
    )
    (tmp_path / "review.json").write_text(json.dumps(summary))
    folder = tmp_path / ("shared-" + snap)
    folder.mkdir()
    path = folder / "followup-C0.json"
    log = tmp_path / "stream-events.jsonl"
    log.touch()
    calls = []

    def callback(*args):
        calls.append("called")
        if fault == "interrupt":
            raise SystemExit(1)
        if fault == "blocked":
            raise ValueError("private message")
        return {"check": 1}

    monkeypatch.setitem(m.EVIDENCE, "C0", m.digest({"check": 1}))

    def allocate(jobs, done):
        assert not calls and len(jobs) == 1 and done == {task}
        event = dict(
            snapshot=snap,
            selected=["C0"],
            dispatch_authorized=False,
            remaining={
                "stream/ozma-sdk-coherence/suite": dict(slots=int(fault == "wrong_pool"), heavy=0)
            },
        )
        if fault != "no_log":
            log.write_text(json.dumps(event) + "\n")
        return event

    def run():
        return m.advance(
            tmp_path,
            dict(snapshot_digest=snap),
            latest,
            allocate,
            None,
            None,
            dict.fromkeys(m.COUNTS, callback),
        )

    if fault in ("no_log", "wrong_pool"):
        with pytest.raises(ValueError):
            run()
        assert not calls and not path.exists()
        return
    if fault == "interrupt":
        with pytest.raises(SystemExit):
            run()
    else:
        assert run()[0]
    if fault in ("blocked", "interrupt"):
        assert not run()[0] and len(calls) == 1
        assert m.attention(tmp_path, snap) == {
            "followup:C0": "blocked" if fault == "blocked" else "interrupted"
        }
        assert "private message" not in path.read_text()
        return
    assert m.audit(tmp_path, snap, latest)
    if fault == "valid":
        assert not run()[0] and len(calls) == 1
        return
    if fault == "summary":
        (tmp_path / "review.json").write_text(json.dumps(dict(summary, followup={})))
        with pytest.raises(ValueError):
            m.audit(tmp_path, snap, latest)
        return
    if fault == "lost":
        path.unlink()
    elif fault == "duplicate":
        log.write_text(log.read_text() * 2)
    elif fault == "parent":
        suite["executed"] = False
        (tmp_path / parent).write_text(json.dumps(dict(common, evidence=suite)))
    else:
        row = json.loads(path.read_bytes())
        if fault == "grant":
            row["dispatch_authorized"] = 0
        if fault == "scope":
            row["task"] = m.PREFIX + "C3"
        if fault == "evidence":
            row["evidence"]["check"] = True
        path.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        run()
    assert len(calls) == 1
