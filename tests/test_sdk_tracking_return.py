import pytest

from ozagia.core import media_delivery, sdk_tracking_ci
from ozagia.integrations.ozma import merge_dependents, sdk_events


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "pending",
        "changed",
        "wrong_base",
        "wrong_pin",
        "foreign",
        "paused",
        "missing",
        "unverified",
    ],
)
def test_tracking_return_is_scoped(tmp_path, monkeypatch, fault):
    root = tmp_path / "sdk"
    root.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    plan = tmp_path / "plan"
    plan.write_text("{}")
    base = "a" * 40
    tip = "b" * 40
    calls = []
    if fault == "paused":
        (state / "PAUSE").touch()

    def tracking(root):
        if fault == "missing":
            raise FileNotFoundError()
        return base if fault == "pending" or (fault == "changed" and calls) else tip

    def git(root, command, *args):
        if command == "rev-parse":
            return base.encode()
        return b"other" if fault == "foreign" else b"https://github.com/ozmalabs/ozma-sdk.git"

    def reviewed(data, pin, revision):
        assert pin == "pin" and revision == tip
        if fault == "wrong_pin":
            raise ValueError()

    def compare(root, candidate, revision, guard):
        assert revision == tip
        calls.append("local")
        guard()
        return dict(status="matched", revision=tip)

    def hosted(match, coordinates, guard):
        guard()
        calls.append("hosted")
        return dict(verified=True, revision=tip)

    monkeypatch.setattr(sdk_events, "_tracking", tracking)
    monkeypatch.setattr(sdk_events, "git_inputs", lambda root: [])
    monkeypatch.setattr(media_delivery, "git", git)
    monkeypatch.setattr(sdk_tracking_ci, "reviewed_input", reviewed)
    monkeypatch.setattr(merge_dependents, "compare_integration", compare)
    monkeypatch.setattr(merge_dependents, "hosted_comparison", hosted)
    event = dict(
        revision=base,
        prepared=dict(
            base=tip if fault == "wrong_base" else base,
            assessment=dict(verified=fault != "unverified"),
        ),
    )
    result = sdk_events._compare_tracking(root, event, (state, plan, "pin"))
    assert result["revision"] == base and "tracking_comparison" not in event
    assert result["tracking_comparison"]["verified"] == (fault == "none")
    assert calls == (
        ["local", "hosted"] if fault == "none" else ["local"] if fault == "changed" else []
    )
