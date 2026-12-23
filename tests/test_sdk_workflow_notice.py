import json
import pytest
from ozagia.integrations.ozma.sdk_events import _workflow_notice


def test_notice_changed_during_read(tmp_path, monkeypatch):
    from ozagia.core import consumer_intake as inputs

    path = tmp_path / "event"
    path.write_bytes(b"{}")

    def replace(target):
        replacement = tmp_path / "new"
        replacement.write_bytes(b"{}")
        replacement.replace(target)
        return b"{}"

    monkeypatch.setattr(inputs, "load", replace)
    monkeypatch.setattr(inputs, "parse", lambda _: pytest.fail("changed notice parsed"))
    assert _workflow_notice(path, "a" * 40) is None


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "attempt",
        "branch",
        "sha",
        "workflow",
        "url",
        "action",
        "status",
        "repo",
        "event",
        "boolean",
        "duplicate",
        "link",
        "public",
        "missing",
    ],
)
def test_workflow_notice(tmp_path, fault):
    path = tmp_path / "notice"
    rev = "a" * 40
    run = dict(
        name="Core draft conformance",
        id=123,
        status="completed",
        event="push",
        head_branch="main",
        head_sha=rev,
        workflow_id=440446556,
        run_attempt=1,
        html_url="https://github.com/ozmalabs/ozma-sdk/actions/runs/123",
    )
    data = dict(
        action="completed", repository=dict(full_name="ozmalabs/ozma-sdk"), workflow_run=run
    )
    changes = dict(
        attempt=("run_attempt", 2),
        branch=("head_branch", "dev"),
        sha=("head_sha", "b" * 40),
        workflow=("workflow_id", 1),
        url=("html_url", "other"),
        status=("status", "queued"),
        event=("event", "pull_request"),
        boolean=("run_attempt", True),
    )
    if fault in changes:
        key, value = changes[fault]
        run[key] = value
    if fault == "repo":
        data["repository"]["full_name"] = "elsewhere/ozma-sdk"
    if fault == "action":
        data["action"] = "requested"
    raw = json.dumps(data)
    if fault == "duplicate":
        raw = '{"action":"completed",' + raw[1:]
    if fault == "public":
        tmp_path.chmod(0o755)
    if fault == "link":
        other = tmp_path / "other"
        other.write_text(raw)
        path.symlink_to(other)
    elif fault != "missing":
        path.write_text(raw)
    assert _workflow_notice(path, rev) == (
        ("Core draft conformance", 123) if fault == "ok" else None
    )
