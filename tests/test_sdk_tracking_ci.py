import json
import pytest

from ozagia.core import bootstrap_review, review_portfolio, sdk_tracking_ci as ci


@pytest.mark.parametrize("fault", ["none", "absent", "drift", "different", "pause"])
def test_joined_checkout_and_hosted(tmp_path, monkeypatch, fault):
    from ozagia.core import migration_delivery
    from ozagia.integrations.ozma import sdk_integration

    rev = "a" * 40
    calls = []
    local = dict(revision=rev, status="passed", readback=dict(candidate_tree_match=True))

    def rehearse(root, **kwargs):
        assert kwargs["review"] is None
        kwargs["check_owner"](rev)
        calls.append("local")
        return local

    def hosted(state, check_local, **kw):
        nonlocal rev
        calls.append("hosted")
        if fault == "absent":
            raise FileNotFoundError()
        if fault == "drift":
            rev = "b" * 40
        check_local(local["revision"])
        return dict(revision="b" * 40 if fault == "different" else rev, verified=True)

    monkeypatch.setattr(migration_delivery, "original", lambda *_: rev.encode())
    monkeypatch.setattr(sdk_integration, "rehearse", rehearse)
    monkeypatch.setattr(ci, "hosted", hosted)
    if fault == "pause":
        (tmp_path / "PAUSE").touch()
        with pytest.raises(PermissionError):
            ci.joined(tmp_path, tmp_path / "state")
        assert not calls
        return
    report = ci.joined(tmp_path, tmp_path / "state")
    assert calls == ["local", "hosted"] and report["local"] == local
    assert report["status"] == ("passed" if fault == "none" else "held")
    assert (report["hosted"] is None) == (fault != "none")
    assert not report["live_handover"] and report["acceptance"] is None


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "pause",
        "attempt",
        "moved",
        "pending",
        "failed",
        "missing",
        "duplicate",
        "workflow",
        "branch",
    ],
)
def test_sdk_discovery_is_metadata_only(tmp_path, monkeypatch, fault):
    import subprocess

    rev = "b" * 40
    monkeypatch.setattr(ci.sdk_tip, "tracking", lambda _: tmp_path / "ref")
    monkeypatch.setattr(ci.sdk_tip, "observe", lambda _: rev)
    rows = [
        dict(
            name=name,
            workflowDatabaseId=ci.WORKFLOWS[name][0],
            databaseId=n,
            headSha=rev,
            headBranch="main",
            event="push",
            attempt=1,
            url=f"https://github.com/ozmalabs/ozma-sdk/actions/runs/{n}",
            status="completed",
            conclusion="success",
        )
        for name, n in ci.ROLE_RUNS.items()
    ]

    def read(cmd, **kwargs):
        nonlocal rev
        assert cmd[:3] == ["gh", "run", "list"] and cmd[cmd.index("--commit") + 1] == rev
        if fault == "pause":
            (tmp_path / "STOP").touch()
        if fault == "moved":
            rev = "c" * 40
        if fault == "attempt":
            rows[0]["attempt"] = 2
        if fault == "pending":
            rows[0]["status"] = "queued"
        if fault == "failed":
            rows[0]["conclusion"] = "failure"
        if fault == "missing":
            rows.pop()
        if fault == "duplicate":
            rows.append(rows[0])
        if fault == "workflow":
            rows[0]["workflowDatabaseId"] = 1
        if fault == "branch":
            rows[0]["headBranch"] = "other"
        return json.dumps(rows).encode()

    monkeypatch.setattr(subprocess, "check_output", read)
    if fault in ("none", "pending", "failed", "missing"):
        result = ci.discover(tmp_path)
        assert result["status"] == ("review_required" if fault == "none" else "held")
        assert (
            not result["verified"]
            and not result["dispatch_authorized"]
            and result["approval"] is None
        )
        if fault != "none":
            assert len(result[fault]) == 1
    else:
        with pytest.raises((PermissionError, ValueError, ci.consumer_intake.InputChanged)):
            ci.discover(tmp_path)


@pytest.mark.parametrize("fault", ["none", "pause", "attempt", "moved", "pin"])
def test_hosted_read_uses_only_pinned_attempts(tmp_path, monkeypatch, fault):
    import subprocess

    calls = []
    monkeypatch.setattr(ci.sdk_tip, "tracking", lambda state: state / "ref")
    monkeypatch.setattr(
        ci.sdk_tip, "observe", lambda _: ci.REVISION if not calls or fault != "moved" else "b" * 40
    )

    def read(cmd, **opts):
        assert cmd[:3] == ["gh", "run", "view"] and cmd[4:7] == [
            "-R",
            "github.com/ozmalabs/ozma-sdk",
            "--json",
        ]
        assert opts["timeout"] == 45 and opts["env"]["GH_HOST"] == "github.com"
        calls.append(int(cmd[3]))
        if fault == "pause":
            (tmp_path / "PAUSE").touch()
        return json.dumps(
            dict(databaseId=calls[-1], attempt=2 if fault == "attempt" else 1, headSha=ci.REVISION)
        ).encode()

    monkeypatch.setattr(subprocess, "check_output", read)

    def reconcile(state, capture, **opts):
        assert state == tmp_path and capture.parent != tmp_path
        assert [r["databaseId"] for r in json.loads(capture.read_text())] == sorted(
            r[1] for r in ci.WORKFLOWS.values()
        )
        return "checked"

    monkeypatch.setattr(ci, "reconcile", reconcile)
    if fault == "none":
        assert ci.hosted(tmp_path) == "checked"
    else:
        with pytest.raises((ValueError, PermissionError, ci.consumer_intake.InputChanged)):
            ci.hosted(tmp_path, pin="wrong" if fault == "pin" else None)
        assert len(calls) == (0 if fault == "pin" else 1)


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


@pytest.mark.parametrize(
    "fault", ["none", "skipped", "pending", "inconsistent", "changed", "passed"]
)
def test_failed_push_is_diagnostic_only(monkeypatch, fault):
    step = dict(status="completed", name="discover", number=3, conclusion="failure")
    job = dict(
        status="completed", name="python-minimum", databaseId=23, steps=[step], conclusion="failure"
    )
    rows = [
        dict(databaseId=i, status="completed", jobs=[], name=str(i), conclusion="success")
        for i in range(4)
    ]
    rows[0].update(jobs=[job], conclusion="failure")
    if fault == "skipped":
        step["conclusion"] = "skipped"
    if fault == "pending":
        job["status"] = "in_progress"
    if fault == "inconsistent":
        job["conclusion"] = "success"
    monkeypatch.setattr(ci, "CAPTURE", ci.digest(rows))
    if fault == "changed":
        step["name"] = "different"
    monkeypatch.setattr(
        ci.delivery_ci, "inspect_commit", lambda *_: dict(verified=fault == "passed")
    )
    if fault != "none":
        with pytest.raises(ValueError):
            ci.inspect(rows, tracking=ci.REVISION, diagnose=True)
        return
    with pytest.raises(ValueError):
        ci.inspect(rows, tracking=ci.REVISION)
    report = ci.inspect(rows, tracking=ci.REVISION, diagnose=True)
    assert report["failed_steps"] == [
        dict(workflow="0", run=0, job="python-minimum", job_id=23, step=3, name="discover")
    ]
    assert (
        not report["verified"]
        and not report["dispatch_authorized"]
        and not report["repair_authorized"]
    )


def test_successor_does_not_inherit_previous_capture(monkeypatch):
    rows = [dict(databaseId=n) for n in range(4)]
    monkeypatch.setattr(ci, "CAPTURE", ci.digest(rows))
    with pytest.raises(ValueError, match="changed"):
        ci.inspect(rows, tracking=ci.SUCCESSOR)

    def check(received, revision, workflows):
        assert revision == ci.SUCCESSOR and received == rows
        assert {name: item[1] for name, item in workflows.items()} == ci.SUCCESSOR_RUNS
        assert all(item[1] != ci.WORKFLOWS[name][1] for name, item in workflows.items())
        return dict(verified=True)

    monkeypatch.setattr(ci.delivery_ci, "inspect_commit", check)
    monkeypatch.setattr(ci, "SUCCESSOR_CAPTURE", ci.digest(rows))
    assert ci.inspect(rows, tracking=ci.SUCCESSOR)["revision"] == ci.SUCCESSOR


def test_role_lease_has_distinct_reviewed_workflow_set(monkeypatch):
    rows = [dict(databaseId=n) for n in sorted(ci.ROLE_RUNS.values())]
    monkeypatch.setattr(ci, "ROLE_CAPTURE", ci.digest(rows))

    def check(received, revision, workflows):
        assert received == rows and revision == ci.ROLE_LEASE
        assert set(workflows) == set(ci.WORKFLOWS) - {"Live projections"}
        assert sum(sum(jobs.values()) for _, _, jobs in workflows.values()) == 69
        return dict(verified=True)

    monkeypatch.setattr(ci.delivery_ci, "inspect_commit", check)
    assert ci.inspect(rows, tracking=ci.ROLE_LEASE)["revision"] == ci.ROLE_LEASE
    for changed in (rows[:-1], rows + [dict(databaseId=51190338120)]):
        with pytest.raises(ValueError, match="scope"):
            ci.inspect(changed, tracking=ci.ROLE_LEASE)


def test_renewal_requires_distinct_capture_even_for_same_job_inventory(monkeypatch):
    original, previous = ci.reviewed(ci.ROLE_LEASE)
    current, renewal = ci.reviewed(ci.RENEWAL)
    assert original != current
    assert set(previous) == set(renewal)
    for name, (workflow, run, jobs) in renewal.items():
        assert (workflow, jobs) == (previous[name][0], previous[name][2])
        assert run == ci.RENEWAL_RUNS[name] != previous[name][1]
    rows = [dict(databaseId=n) for n in sorted(ci.ROLE_RUNS.values())]
    monkeypatch.setattr(ci, "ROLE_CAPTURE", ci.digest(rows))
    with pytest.raises(ValueError, match="changed"):
        ci.inspect(rows, tracking=ci.RENEWAL)


def external_plan(revision):
    return dict(
        schema="org.ozagia.sdk-ci-review/1",
        revision=revision,
        capture="b" * 64,
        runs=dict(ci.ROLE_RUNS),
    )


@pytest.mark.parametrize(
    "fault",
    [
        "pin",
        "revision",
        "capture",
        "duplicate",
        "boolean",
        "partial",
        "extra",
        "override",
        "schema",
    ],
)
def test_review_pin_and_profile(fault):
    revision = "a" * 40
    plan = external_plan(revision)
    if fault == "override":
        revision = plan["revision"] = ci.RENEWAL
    if fault == "capture":
        plan["capture"] = "invalid"
    if fault == "duplicate":
        plan["runs"]["Core draft conformance"] = plan["runs"]["Controller HTTP snapshot"]
    if fault == "boolean":
        plan["runs"]["Core draft conformance"] = True
    if fault == "partial":
        plan["runs"].pop("Protocol compatibility")
    if fault == "extra":
        plan["acceptance"] = True
    if fault == "schema":
        plan["schema"] = "unsupported"
    if fault == "revision":
        revision = "f" * 40
    with pytest.raises(ValueError):
        ci.reviewed_input(plan, "0" * 64 if fault == "pin" else ci.digest(plan), revision)


@pytest.mark.parametrize("fault", ["none", "changed", "deleted"])
def test_external_review_reread(tmp_path, monkeypatch, fault):
    revision = "a" * 40
    plan = external_plan(revision)
    pin = ci.digest(plan)
    path = tmp_path / "plan"
    path.write_text(json.dumps(plan))
    capture = tmp_path / "capture"
    capture.write_text("[]")
    monkeypatch.setattr(review_portfolio, "current_portfolio", lambda root: root / "portfolio-v79")
    queue = dict(
        snapshot=review_portfolio.connected_fixture.V79,
        sdk_tip=dict(ci.sdk_tracking.report(revision), record="k"),
    )
    monkeypatch.setattr(bootstrap_review, "read_pair", lambda _: (queue, {}))
    monkeypatch.setattr(ci.sdk_tracking, "audit", lambda *_: None)
    monkeypatch.setattr(ci.sdk_tip, "observe", lambda _: revision)

    def inspect(rows, **kwargs):
        assert kwargs == dict(tracking=revision, plan=plan, pin=pin)
        if fault == "changed":
            path.write_text(json.dumps(plan) + " ")
        if fault == "deleted":
            path.unlink()
        return dict(verified=True)

    monkeypatch.setattr(ci, "inspect", inspect)

    def run():
        return ci.reconcile(tmp_path, capture, plan_path=path, pin=pin)

    if fault == "none":
        assert run()["review_digest"] == pin
    else:
        with pytest.raises((ValueError, ci.consumer_intake.InputChanged)):
            run()


@pytest.mark.parametrize("revision", [ci.REVISION, ci.SUCCESSOR, ci.ROLE_LEASE, ci.RENEWAL])
@pytest.mark.parametrize(
    "fault", ["none", "stale", "packet", "capture", "ref", "comparison", "rotation"]
)
def test_reconcile_reopens_host_evidence(monkeypatch, tmp_path, fault, revision):
    state = tmp_path / "rounds"
    state.mkdir()
    capture = tmp_path / "capture"
    capture.write_text("[]")
    monkeypatch.setattr(review_portfolio, "current_portfolio", lambda root: root / "portfolio-v79")
    tip = dict(ci.sdk_tracking.report(revision), record="k")
    queue = dict(snapshot=review_portfolio.connected_fixture.V79, sdk_tip=tip)
    if fault == "stale":
        queue["snapshot"] = "other"
    if fault == "comparison":
        tip["status"] = "compared"
    monkeypatch.setattr(bootstrap_review, "read_pair", lambda _: (queue, {}))
    monkeypatch.setattr(ci.sdk_tracking, "audit", lambda *_: None)
    monkeypatch.setattr(ci.sdk_tip, "observe", lambda _: "other" if fault == "ref" else revision)

    def verify(rows, tracking):
        assert rows == [] and tracking == revision
        if fault == "rotation":
            other = ci.SUCCESSOR if revision == ci.REVISION else ci.REVISION
            queue["sdk_tip"] = dict(ci.sdk_tracking.report(other), record="new")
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
