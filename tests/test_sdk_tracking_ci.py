import pytest

from ozagia.core import bootstrap_review, review_portfolio, sdk_tracking_ci as ci


def test_capture_requires_exact_revision_and_complete_reviewed_results(monkeypatch):
    rows = [dict(databaseId=n) for n in range(4)]

    def inspect():
        return ci.inspect(rows, tracking=ci.REVISION)

    with pytest.raises(ValueError, match="changed"):
        inspect()
    monkeypatch.setattr(ci, "CAPTURE", ci.digest(rows))
    monkeypatch.setattr(ci.delivery_ci, "inspect_commit", lambda *_: dict(verified=True))
    result = inspect()
    assert result["approval"] is None and not result["dispatch_authorized"]
    with pytest.raises(ValueError, match="scope"):
        ci.inspect(rows, tracking="b" * 40)
    monkeypatch.setattr(ci.delivery_ci, "inspect_commit", lambda *_: dict(verified=False))
    with pytest.raises(ValueError, match="unverified"):
        inspect()
    rows[0]["conclusion"] = "success"
    with pytest.raises(ValueError, match="changed"):
        inspect()
    rows.pop()
    with pytest.raises(ValueError, match="scope"):
        inspect()


@pytest.mark.parametrize("fault", ["none", "stale", "packet", "capture", "ref", "comparison"])
def test_reconcile_reopens_host_evidence(monkeypatch, tmp_path, fault):
    state = tmp_path / "rounds"
    state.mkdir()
    capture = tmp_path / "capture"
    capture.write_text("[]")
    monkeypatch.setattr(review_portfolio, "current_portfolio", lambda root: root / "portfolio-v79")
    tip = dict(ci.sdk_tracking.report(ci.REVISION), record="k")
    queue = dict(snapshot=ci.V79, sdk_tip=tip)
    if fault == "stale":
        queue["snapshot"] = "other"
    if fault == "comparison":
        tip["status"] = "compared"
    monkeypatch.setattr(bootstrap_review, "read_pair", lambda _: (queue, {}))
    monkeypatch.setattr(ci.sdk_tracking, "audit", lambda *_: None)
    monkeypatch.setattr(ci.sdk_tip, "observe", lambda _: "other" if fault == "ref" else ci.REVISION)

    def verify(rows, tracking):
        assert rows == [] and tracking == ci.REVISION
        if fault == "packet":
            queue["changed"] = True
        if fault == "capture":
            capture.write_text("[1]")
        return dict(verified=True)

    monkeypatch.setattr(ci, "inspect", verify)
    if fault == "none":
        assert ci.reconcile(state, capture)["record"] == "k"
    else:
        with pytest.raises((ValueError, ci.consumer_intake.InputChanged)):
            ci.reconcile(state, capture)
