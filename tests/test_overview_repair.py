import pytest
from ozagia.integrations.ozma import overview_repair as repair


@pytest.mark.parametrize("mode", ["current", "drift", "unavailable", "renamed", "failed_tests"])
def test_listener_overview_verdict(tmp_path, monkeypatch, mode):
    import json
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_self_check as own

    root = tmp_path / ("other" if mode == "renamed" else "ozagia")
    root.mkdir()
    pin = "a" * 40
    monkeypatch.setattr(
        own,
        "original",
        lambda root, cmd, *args: {
            "status": b"",
            "rev-parse": pin.encode(),
            "ls-tree": b"100644 blob example",
        }[cmd],
    )

    def preview(root, revision):
        if mode == "unavailable":
            raise PermissionError()
        if mode == "renamed":
            pytest.fail("wrong checkout name")
        return dict(status="review_required" if mode == "drift" else "current", approval=None)

    monkeypatch.setattr(repair, "proposal", preview)
    ok = mode != "failed_tests"
    output = dict(
        integration=dict(head=pin, base="b" * 40, ozagia_source="src/ozagia/__init__.py"),
        independent_review=False,
        tests=[dict(nodeid="test_one", outcome="passed" if ok else "failed")],
        counts=dict(passed=int(ok), skipped=0),
        ok=ok,
        selection=dict(selected_files=[], warnings=[]),
        reported_files=[],
        unreported_files=[],
    )
    monkeypatch.setattr(
        own.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=int(not ok), stdout=json.dumps(output)),
    )

    class Work:
        records = {"key": dict(status="observed")}

        def add(self, project, kind, inputs, run, **kw):
            self.results = {"key": run()}
            return "key"

        def execute(self):
            return True

    row = own.follow(Work(), "parent", "sdk", lambda: "sdk", (root, pin))
    assert row["status"] == ("passed" if mode in ("current", "renamed") else "held")
    assert row["overview"]["status"] == {
        "drift": "review_required",
        "renamed": "unassessed",
        "unavailable": "held",
    }.get(mode, "current")
    assert not row["dispatch_authorized"] and row["acceptance"] is None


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
