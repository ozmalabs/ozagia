import json
from contextlib import ExitStack

import pytest

from ozagia.native_changes import Package, demo_controller, local_controller
from ozagia.native_changes_lab import disposable


def rows(view):
    assert view["title"] and view["rows"]
    assert all(set(row) == {"id", "label", "detail"} for row in view["rows"])
    result = {row["id"]: row["detail"] for row in view["rows"]}
    assert len(result) == len(view["rows"])
    return result


def test_disposable_review_replay():
    with ExitStack() as stack:
        c = demo_controller(stack)
        source = c.lab.source
        original = source.read_bytes()
        assert "generations" in rows(c.view())
        c.open("inbox")
        assert "approve:bea" not in rows(c.open("change-1"))
        assert "Which fruit" in rows(c.open("thread"))["message:0"]
        assert "orchard team" in rows(c.open("reply"))["message:1"]
        assert "fruit.json" in rows(c.open("reply:cy"))["message:2"]
        assert "reopen" in rows(c.open("resolve"))
        assert "resolve" in rows(c.open("reopen"))
        assert c.back()["focus"] == "thread"
        assert "approve:bea" not in rows(c.open("fail"))
        assert "failed" in rows(c.open("approve:bea"))["compare"]
        c.open("check")
        assert "1/2 approvals" in rows(c.open("approve:bea"))["compare"]
        assert "resubmit" in rows(c.open("request"))
        second = rows(c.open("resubmit"))
        assert "0/2 approvals" in second["compare"] and "pending" in second["compare"]
        assert "approve:cy" not in second
        assert "apples" in json.dumps(c.open("compare"))
        c.back()
        assert "Check the harvest date" in rows(c.open("comment"))["message:0"]
        c.open("resolve")
        c.back()
        c.open("check")
        c.open("approve:cy")
        assert c.back()["focus"] == "change-2"
        c.back()
        ledger = c.lab._delta
        inbox = rows(c.open("reopen"))
        assert c.lab._delta is not ledger
        assert "rejected" in inbox["change-1"] and "1/2 approvals" in inbox["change-2"]
        assert "resubmit" not in rows(c.open("change-1"))
        old = c.open("thread")
        assert "outdated" in old["title"] and "orchard team" in rows(old)["message:1"]
        assert "reply" not in rows(old)
        c.back()
        c.back()
        current = rows(c.open("change-2"))
        assert "approve:bea" in current and "approve:cy" not in current
        assert "reopen" in rows(c.open("thread"))
        c.back()
        assert "accepted" in rows(c.open("approve:bea"))["compare"]
        c.back()
        c.back()
        assert "2/2 approvals" in rows(c.open("reopen"))["change-2"]
        assert source.read_bytes() == original
        c.back()
        assert c.back() is None
    assert not source.exists()


def test_lab_reopen_rechecks_candidate():
    with disposable() as lab:
        p = lab.propose({"file:README.md": b"test"}, title="test", issue="i", session="s")
        lab.check(p, passed=True)
        lab.check(p, passed=False)
        lab.check(p, passed=True)
        lab.reopen()
        assert lab.check_status("bea", "change-1") is True
        with pytest.raises(PermissionError):
            lab.check_status("viewer", "change-1")
        with Package.open(lab.candidate, writable=True) as pack:
            with pack.workspace(expected=pack.head) as batch:
                batch.put("file:README.md", b"changed")
        with pytest.raises(ValueError, match="unexpected head"):
            lab.reopen()


def test_local_pinned_navigation(tmp_path):
    path = tmp_path / "fixture.ozma"
    with Package.create(path) as pack:
        with pack.workspace(expected=pack.head, evidence={"author": "Ada"}) as batch:
            batch.put("a", b"old")
            batch.put("b", b"deleted")
        base = pack.head
        with pack.workspace(expected=base) as batch:
            batch.put("a", b"new")
            batch.retire("b")
            batch.put("a", b"\0", rep="raw")
            for n in range(32):
                batch.put(f"f{n:02}", b"{}")
        head = pack.head
        with pack.workspace(expected=head) as batch:
            batch.put("a", b"future")
        future = pack.head
    original = path.read_bytes()
    a = json.dumps(["a", "native"])
    b = json.dumps(["b", "native"])
    with ExitStack() as stack:
        c = local_controller(stack, path, at=head)
        assert "new" in rows(c.view())[a]
        assert "prev" in rows(c.open("next"))
        c.back()
        assert c.open(a)["layout"] == "code"
        history = c.open("history")
        assert "Ada" in json.dumps(history) and future not in rows(history)
        assert rows(c.open(base))["content"] == "old"
        c.back()
        c.back()
        c.back()
        assert future not in rows(c.open("generations"))
        c.open(base)
        assert "deleted" in rows(c.open("tree"))[b]
        c.back()
        diff = c.open("compare")
        assert diff["layout"] == "diff" and "-old\n+new" in rows(diff)[a]
        assert "binary" in rows(diff)[json.dumps(["a", "raw"])]
        assert "deleted" in rows(c.open(b))["content"]
        d = local_controller(stack, path, at=head, base=base)
        assert rows(d.view()) == rows(diff)
        assert d.back() is None
        assert "prev" in rows(local_controller(stack, path, at=head, offset=31).view())
        for options in ({"offset": -1}, {"at": "unknown"}, {"base": "unknown"}):
            with pytest.raises(ValueError):
                local_controller(stack, path, **options)
    assert path.read_bytes() == original
