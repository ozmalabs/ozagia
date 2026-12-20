import json

import pytest

from ozagia.core.candidate_history import CandidateHistory, identity, candidate_attention
from ozagia.core.round_loop import tick, save


def run(state, calls, version="v", fail=False):
    packet = dict(
        snapshot="s",
        revision="r",
        ok=True,
        dispatch_authorized=False,
        task=dict(id="x", summary="test", needs=[]),
        blockers=[],
        unknown_dependencies=[],
        prerequisites=[],
    )
    queue = dict(
        snapshot_digest="s", candidates=[dict(id="x", blockers=[], source_revision_state="current")]
    )
    audit = dict(
        snapshot="s", dispatch_authorized=False, queue={"candidates": 1}, qwen_review_profile={}
    )

    def job(_):
        calls.append(version)
        if fail:
            raise RuntimeError("failed")
        return dict(
            snapshot="s",
            revision="r",
            task="x",
            status="review_required",
            approval=None,
            dispatch_authorized=False,
        )

    return tick(state, audit, queue, {"x": packet}, {"x": (version, job)}, lambda _: {"x": 1})


@pytest.mark.parametrize("fault", ["record", "history", "tamper", "pointer"])
def test_lost_or_altered_history_refuses_replay(tmp_path, fault):
    calls = []
    report = run(tmp_path, calls)
    path = tmp_path / report["candidates"]["x"]["record"]
    if fault == "record":
        path.unlink()
    elif fault == "history":
        next(tmp_path.glob("candidate-starts-*.json")).unlink()
    elif fault == "tamper":
        path.write_bytes(path.read_bytes() + b" ")
    else:
        report["candidates"]["x"]["record"] = "0" * 64 + ".json"
        save(tmp_path / "latest.json", report)
    with pytest.raises(ValueError):
        run(tmp_path, calls)
    assert calls == ["v"]


def test_crash_before_record_never_invokes_job(tmp_path):
    calls = []
    CandidateHistory(tmp_path, "s", save).reserve("x", "v", "r")
    with pytest.raises(ValueError):
        run(tmp_path, calls)
    assert not calls


def test_running_interruption_escalates_without_retry(tmp_path):
    calls = []
    CandidateHistory(tmp_path, "s", save).reserve("x", "v", "r")
    save(
        tmp_path / (identity("s", "x", "v") + ".json"),
        dict(task="x", snapshot="s", status="running", dispatch_authorized=False),
    )
    for _ in range(2):
        assert run(tmp_path, calls)["selected"] is None
        assert candidate_attention(tmp_path, "s") == {
            "candidate:x": "interrupted: review before retry"
        }
    assert calls == []


def test_failed_callback_held_across_restart(tmp_path):
    calls = []
    run(tmp_path, calls, fail=True)
    run(tmp_path, calls)
    assert calls == ["v"] and candidate_attention(tmp_path, "s") == {"candidate:x": "blocked"}


def test_new_fixture_version_has_distinct_identity(tmp_path):
    calls = []
    for version in ("v", "v", "v2", "v2"):
        run(tmp_path, calls, version)
    assert calls == ["v", "v2"] and not candidate_attention(tmp_path, "s")
    assert len(json.loads(next(tmp_path.glob("candidate-starts-*.json")).read_bytes())["jobs"]) == 2


def test_new_version_cannot_bypass_uncertain_or_failed_callback(tmp_path):
    calls = []
    run(tmp_path, calls, fail=True)
    with pytest.raises(ValueError):
        run(tmp_path, calls, "v2")
    assert calls == ["v"]


def test_missing_initialization_requires_reconciliation(tmp_path):
    calls = []
    run(tmp_path, calls)
    next(tmp_path.glob("candidate-starts-*.initialized")).unlink()
    with pytest.raises(ValueError):
        run(tmp_path, calls)
    assert calls == ["v"]


@pytest.mark.parametrize(
    "fault",
    [
        "prepared",
        "published",
        "blocked",
        "unconfirmed",
        "changed",
        "grant",
        "hardlink",
        "replacement",
        "next_version",
    ],
)
def test_candidate_preparation(tmp_path, monkeypatch, fault):
    from ozagia.core import round_loop

    key = identity("s", "x", "v")
    path = tmp_path / (key + ".json")
    calls = []

    def interrupt(target, data):
        save(target, data)
        if target == path and data.get("status") != "running" and fault == "published":
            raise SystemExit(2)
        if fault != "published" and "prepared" in data.get("jobs", {}).get(key, {}):
            raise SystemExit(2)

    with monkeypatch.context() as patch:
        patch.setattr(round_loop, "save", interrupt)
        with pytest.raises(SystemExit):
            run(tmp_path, calls, fail=fault == "blocked")
    history = next(tmp_path.glob("candidate-starts-*.json"))
    before = history.read_bytes(), path.read_bytes()
    CandidateHistory(tmp_path, "s", None)
    assert before == (history.read_bytes(), path.read_bytes())
    doc = json.loads(before[0])
    item = doc["jobs"][key]
    if fault == "unconfirmed":
        save(path, item.pop("prepared"))
        item.pop("product")
        item.pop("running_sha256")
        save(history, doc)
    elif fault == "changed":
        item["prepared"]["evidence"]["extra"] = True
        save(history, doc)
    elif fault == "grant":
        item["prepared"]["dispatch_authorized"] = 0
        save(history, doc)
    elif fault == "hardlink":
        (tmp_path / "alias").hardlink_to(path)
    elif fault == "replacement":
        path.write_bytes(before[1] + b" ")
    elif fault == "next_version":
        run(tmp_path, calls, "v2")
        assert (
            calls == ["v", "v2"] and "prepared" not in json.loads(history.read_bytes())["jobs"][key]
        )
        return
    else:
        for _ in range(2):
            assert run(tmp_path, calls)["selected"] is None
        final = json.loads(history.read_bytes())["jobs"][key]
        assert final["status"] == ("blocked" if fault == "blocked" else "review_required")
        assert "prepared" not in final and calls == ["v"]
        return
    with pytest.raises(ValueError):
        run(tmp_path, calls)
    assert calls == ["v"]
