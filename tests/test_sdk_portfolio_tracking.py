import pytest

from ozagia.core import media_delivery, sdk_tracking_ci, sdk_tip
from ozagia.integrations.ozma import merge_dependents, sdk_events


@pytest.mark.parametrize(
    "fault", ["none", "stale", "wrong_url", "paused", "moved", "wrong_plan", "indirect", "missing"]
)
def test_portfolio_successor(tmp_path, monkeypatch, fault):
    state = tmp_path / "workspace/recovery/rounds/state"
    state.mkdir(parents=True)
    plan = tmp_path / "plan"
    plan.write_text("{}")
    hosted = (state, plan, "pin")
    root = tmp_path / "worker"
    root.mkdir()
    ref = sdk_tip.tracking(state)
    ref.parent.mkdir(parents=True)
    source = ref.parents[4]
    base = "a" * 40
    tip = "b" * 40
    calls = []
    if fault == "indirect":
        ref.symlink_to(plan)
    elif fault != "missing":
        ref.write_text((base if fault == "stale" else tip) + "\n")
    if fault == "paused":
        (source / "PAUSE").touch()

    def git(repo, command, *args):
        if command == "rev-parse":
            return base.encode()
        return (
            b"wrong"
            if fault == "wrong_url" and repo == source
            else b"https://github.com/ozmalabs/ozma-sdk.git"
        )

    def reviewed(data, pin, revision):
        assert pin == "pin" and revision == tip
        if fault == "wrong_plan":
            raise ValueError()

    def compare(folder, candidate, revision, guard, **kw):
        assert folder == root and kw["source"] == source and revision == tip
        calls.append("local")
        if fault == "moved":
            ref.write_text(base + "\n")
        guard()
        return dict(status="matched", revision=tip)

    def readback(match, coordinates, guard):
        guard()
        calls.append("hosted")
        return dict(revision=tip, verified=True)

    monkeypatch.setattr(media_delivery, "git", git)
    monkeypatch.setattr(sdk_events, "git_inputs", lambda root: [])
    monkeypatch.setattr(sdk_events, "_tracking", lambda repo: tip if repo == source else base)
    monkeypatch.setattr(sdk_tracking_ci, "reviewed_input", reviewed)
    monkeypatch.setattr(merge_dependents, "compare_integration", compare)
    monkeypatch.setattr(merge_dependents, "hosted_comparison", readback)
    event = dict(revision=base, prepared=dict(base=base, assessment=dict(verified=True)))
    result = sdk_events._compare_tracking(root, event, hosted, portfolio=True)
    assert result["revision"] == base and result["tracking_comparison"]["verified"] == (
        fault == "none"
    )
    assert calls == (
        ["local", "hosted"] if fault == "none" else ["local"] if fault == "moved" else []
    )
