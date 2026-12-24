"""Compare disposable Projects and Gitea Issues. See docs/results/native-tracker-reference.md."""

import platform
import sys
from contextlib import ExitStack
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from native_forge_reference import server

from ozagia.native_projects import demo_controller

TITLE = "Check delivery after review"
MILESTONE = "Launch"
FIRST, LAST = "2027-01-08", "2027-01-15"
EDITOR = "oidc:editor@https://example.invalid"
REVIEWER = "oidc:reviewer@https://example.invalid"


def row(view, key):
    (match,) = [item for item in view["rows"] if item["id"] == key]
    return match


def native():
    with ExitStack() as stack:
        board = demo_controller(stack)
        board.open("review")
        assert TITLE in row(board.open("followup"), "create")["label"]
        created = board.open("create")
        task = created["focus"]
        item = row(created, task)
        print("Projects", item)
        assert item["label"] == TITLE and item["group"] == "queued"
        assert "waiting for: review" in item["detail"] and "assignee:" not in item["detail"]
        board.open(task)
        assert row(board.open("history"), "empty")["label"] == "No human changes"
        board.back()
        for action, field, value in [
            ("assign:reviewer", "assignee", REVIEWER),
            (f"milestone:{MILESTONE}", "milestone", MILESTONE),
            (f"due:{FIRST}", "due_date", FIRST),
            (f"due:{LAST}", "due_date", LAST),
        ]:
            assert value in row(board.open(action), "approve")["label"]
            detail = row(board.open("approve"), "history")["detail"]
            assert f"{field}: {value}" in detail
        history = board.open("history")["rows"]
        print("Projects history", history)
        assert all(r['detail'].startswith(EDITOR + ' · ') and ' UTC · ' in r['detail'] for r in history)
        assert [(r["label"].split(" · ")[1], r["detail"].split(' UTC · ')[1]) for r in history] == [
            ("due_date_set", f"{FIRST} → {LAST}"),
            ("due_date_set", f"Unscheduled → {FIRST}"),
            ("milestone_set", MILESTONE),
            ("person_assigned", REVIEWER),
        ]
        board.back()
        board.back()
        board.open("/group")
        scheduled = row(board.open("timeline"), task)
        print("Projects timeline", scheduled)
        assert scheduled["label"] == f"{LAST} · {MILESTONE} · {TITLE}"
        assert "assignee: oidc:reviewer" in scheduled["detail"]


def tracker(api):
    repo = "/repos/ada/launch"
    api("ada", "/user/repos", "POST", name="launch", private=True)
    api("ada", repo + "/collaborators/bea", "PUT", permission="write")
    issue = api("ada", repo + "/issues", "POST", title=TITLE)
    assert issue["state"] == "open" and not issue["assignees"]
    path = repo + f"/issues/{issue['number']}"
    api("ada", path, "PATCH", assignees=["bea"])
    milestone = api("ada", repo + "/milestones", "POST", title=MILESTONE)
    mid = milestone["id"]
    api("ada", path, "PATCH", milestone=mid)
    for day in (FIRST, LAST):
        # The server uses the host zone and normalizes deadlines to end of day.
        noon = datetime.fromisoformat(day + "T12:00:00").astimezone().isoformat()
        result = api("ada", path + "/deadline", "POST", due_date=noon)
        print("deadline", result)
        assert result["due_date"].startswith(day + "T")

    current = api("bea", path)
    assert current["title"] == TITLE and current["state"] == "open"
    assert current["user"]["login"] == "ada" and current["created_at"]
    assert [u["login"] for u in current["assignees"]] == ["bea"]
    assert current["milestone"]["id"] == mid and current["due_date"] == result["due_date"]
    summary = api("bea", repo + f"/milestones/{mid}")
    print("Gitea milestone", summary)
    assert summary["title"] == MILESTONE and summary["open_issues"] == 1
    history = api("bea", path + "/timeline")
    print("Gitea history", [(e["type"], e["created_at"], e.get("body")) for e in history])
    assert all(e["user"]["login"] == "ada" and e["created_at"] for e in history)
    assert [e["type"] for e in history] == [
        "assignees",
        "milestone",
        "added_deadline",
        "modified_deadline",
    ]
    assert history[0]["assignee"]["login"] == "bea" and history[1]["milestone"]["id"] == mid
    assert history[2]["body"] == FIRST and history[3]["body"] == f"{LAST}|{FIRST}"


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Run without -O: python scripts/native_tracker_reference.py PATH_TO_GITEA")
    print("Python", platform.python_version(), "ozagia", version("ozagia"))
    native()
    with TemporaryDirectory(prefix="tracker-reference-") as directory:
        with server(Path(sys.argv[1]).resolve(), Path(directory)) as request:
            tracker(request)
