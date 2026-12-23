import pytest
import json
from ozagia.integrations.ozma import supervised_ci as ci


@pytest.mark.parametrize(
    "fault",
    ["none", "wrong_tree", "reversed", "closed", "changed", "foreign", "jobs", "late", "failed"],
)
def test_merged_requires_prior_capture_and_exact_git_objects(monkeypatch, fault):
    base, head, merge, tree = [x * 40 for x in "abcd"]
    plan = dict(
        repository=ci.REPO,
        event="pull_request",
        base_branch="dev/supervised-execution",
        branch="dev/test",
        revision=head,
        base_revision=base,
        path=".github/workflows/ci.yml",
        workflow_id=418823229,
        pull_request=1,
        run_id=2,
        attempt=1,
        jobs={},
    )
    monkeypatch.setattr(ci, "JOBS", ci.digest({}))
    saved = dict(
        id=2,
        head_sha=head,
        workflow_id=418823229,
        run_attempt=1,
        status="completed",
        conclusion="success",
        updated_at="before",
        pull_requests=[{"number": 1}],
    )
    monkeypatch.setattr(
        ci, "reconcile", lambda *_: dict(passed=fault != "failed", capture_digest="pin")
    )
    calls = []

    def fetch(route):
        calls.append(route)
        if route.endswith("/pulls/1"):
            repo = dict(full_name=ci.REPO)
            return dict(
                number=1,
                state="closed",
                draft=False,
                merged=fault != "closed",
                merge_commit_sha=base if fault == "late" and len(calls) > 1 else merge,
                base=dict(repo=repo, sha=base, ref=plan["base_branch"]),
                head=dict(repo=repo, sha=head, ref="dev/test"),
            )
        if route.endswith("/runs/2"):
            return dict(
                saved,
                pull_requests=[{"number": 2}] if fault == "foreign" else [],
                updated_at="after" if fault == "changed" else "before",
            )
        if "/jobs?" in route:
            return dict(jobs=[1] if fault == "jobs" else [])
        if route.endswith(head):
            return dict(sha=head, tree=dict(sha=tree))
        return dict(
            sha=merge,
            parents=[dict(sha=x) for x in ([head, base] if fault == "reversed" else [base, head])],
            tree=dict(sha=head if fault == "wrong_tree" else tree),
        )

    def check():
        return ci.verify(plan, lambda: None, fetch, prior=(saved, dict(jobs=[]), "pin"))

    if fault == "none":
        assert check()["integration"] == "matched"
    else:
        with pytest.raises(PermissionError):
            check()


@pytest.mark.parametrize("ready", [True, False])
def test_capture_preserves_existing_file(tmp_path, monkeypatch, ready):
    path = tmp_path / "plan"
    path.write_text("{}")

    def verify(plan, guard, fetch, **kwargs):
        for route in ("run", "jobs"):
            fetch("/actions/runs/" + route)
        return dict(ready_for_review=ready, capture_digest="a" * 64)

    monkeypatch.setattr(ci, "verify", verify)
    monkeypatch.setattr(
        ci.subprocess, "check_output", lambda *args, **kw: json.dumps(dict(ok=True)).encode()
    )

    def save():
        return ci.hosted(path, ci.digest({}), save=True)

    result = save()
    assert result["ready_for_review"] is ready
    assert all(result[k].startswith("held-") is not ready for k in ("run_file", "jobs_file"))
    assert save() == result
    file = tmp_path / result["jobs_file"]
    file.write_text("altered")
    with pytest.raises(PermissionError):
        save()
    assert file.read_text() == "altered"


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
