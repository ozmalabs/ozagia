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
