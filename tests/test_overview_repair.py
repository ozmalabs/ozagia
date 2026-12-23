import pytest
from ozagia.integrations.ozma import overview_repair as repair


@pytest.mark.parametrize(
    "mode", ["drift", "same", "paused", "dirty", "changed", "budget", "missing", "unstable"]
)
def test_preview_only_stable_drift(tmp_path, monkeypatch, mode):
    root = tmp_path / "ozagia"
    root.mkdir()
    pin = "a" * 40
    target = root / repair.TARGET

    def text(letter):
        return (
            "# ozagia — repository shape\nsha256:" + letter * 64 + "\n" + repair.ENVIRONMENT + "\n"
        )

    before = text("b")
    target.write_text(before)
    if mode == "paused":
        (root / "PAUSE").touch()
    if mode == "missing":
        target.unlink()

    def git(root, cmd, *args):
        return {
            "status": b"dirty" if mode == "dirty" else b"",
            "show": before.encode(),
            "rev-parse": pin.encode(),
        }[cmd]

    calls = []

    def build(*a, **kw):
        calls.append(kw)
        assert kw["exclude"] == [repair.TARGET]
        if mode == "changed":
            target.write_text("existing edits")
        letter = "b" if mode == "same" or (mode == "unstable" and len(calls) > 1) else "c"
        return dict(
            content_hash="sha256:" + letter * 64,
            identity=dict(package="ozagia"),
            environment=dict(budget_exceeded=mode == "budget"),
        )

    monkeypatch.setattr(repair, "original", git)
    monkeypatch.setattr(repair.repo_shape, "build_shape", build)
    monkeypatch.setattr(repair.repo_shape, "render_markdown", lambda s: text(s["content_hash"][-1]))
    if mode in ("same", "drift"):
        report = repair.proposal(root, pin)
        assert report["status"] == ("current" if mode == "same" else "review_required")
        assert ("diff" in report) == (mode == "drift") and report["approval"] is None
        assert len(calls) == (1 if mode == "same" else 2)
    else:
        with pytest.raises(PermissionError):
            repair.proposal(root, pin)
    if mode != "missing":
        assert target.read_text() == ("existing edits" if mode == "changed" else before)
