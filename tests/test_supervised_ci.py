import pytest
from ozagia.integrations.ozma import supervised_ci as ci


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "base",
        "head",
        "fork",
        "draft",
        "closed",
        "attempt",
        "profile",
        "blocked",
        "failed",
        "pause",
    ],
)
def test_recheck_pr_before_and_after_capture(monkeypatch, fault):
    plan = dict(
        repository=ci.REPO,
        event="pull_request",
        base_branch="dev/supervised-execution",
        branch="dev/test",
        revision="a" * 40,
        base_revision="b" * 40,
        path=".github/workflows/ci.yml",
        workflow_id=418823229,
        pull_request=1,
        run_id=2,
        attempt=1,
        jobs={"test": "pin"},
    )
    if fault != "profile":
        monkeypatch.setattr(ci, "JOBS", ci.digest(plan["jobs"]))
    monkeypatch.setattr(
        ci,
        "reconcile",
        lambda *_: dict(passed=fault != "failed", approval=None, dispatch_authorized=False),
    )
    calls = []

    def guard():
        if fault == "pause" and len(calls) > 1:
            raise PermissionError()

    def fetch(route):
        calls.append(route)
        assert route.startswith("repos/ozmalabs/ozagia/")
        if route.endswith("pulls/1"):
            row = dict(
                number=1,
                state="open",
                draft=False,
                mergeable_state="blocked" if fault == "blocked" else "clean",
            )
            for side, prefix in [("head", ""), ("base", "base_")]:
                row[side] = dict(
                    repo=dict(full_name=ci.REPO),
                    ref=plan[prefix + "branch"],
                    sha=plan[prefix + "revision"],
                )
            if len(calls) > 1:
                if fault in ("head", "base"):
                    row[fault]["sha"] = "c" * 40
                if fault == "fork":
                    row["head"]["repo"]["full_name"] = "other/repo"
                if fault == "closed":
                    row["state"] = "closed"
                if fault == "draft":
                    row["draft"] = True
            return row
        return dict(
            id=2,
            head_sha=plan["revision"],
            workflow_id=418823229,
            run_attempt=2 if fault == "attempt" and len(calls) == 4 else 1,
            status="completed",
            conclusion="success",
            updated_at="same",
        )

    if fault in ("none", "blocked", "failed"):
        result = ci.verify(plan, guard, fetch)
        assert (
            result["ready_for_review"] == (fault == "none")
            and result["approval"] is None
            and len(calls) == 5
        )
    else:
        with pytest.raises(PermissionError):
            ci.verify(plan, guard, fetch)


def test_bad_pin_never_fetches(monkeypatch, tmp_path):
    plan = tmp_path / "plan"
    plan.write_text("{}")
    monkeypatch.setattr(
        ci.subprocess, "check_output", lambda *a, **kw: pytest.fail("unexpected network access")
    )
    with pytest.raises(PermissionError):
        ci.hosted(plan, "wrong")
