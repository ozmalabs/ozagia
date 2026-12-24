import os
from contextlib import ExitStack

import pytest

from ozagia.native_changes import Package, forge_controller
from ozagia.native_forge import Client, initialize
from ozagia.native_workspace import demo_workspace


@pytest.mark.parametrize("qt", [False, pytest.param(True, marks=pytest.mark.skipif(
    os.getenv("OZAGIA_NATIVE_TEST") != "1", reason="requires Qt"))])
def test_inline_native_intents(qt):
    with ExitStack() as stack:
        shell = demo_workspace(stack)

        def activate(key):
            handle, = [h for h, (_, target) in shell.actions.items() if target == key]
            return shell.open(handle)

        for key in ("changes", "clients", "bea"):
            activate(key)
        shell.open(shell.current["rows"][0]["id"])
        activate("lines:file:README.md")
        assert "input" not in activate("line:2")
        preview = activate("line:2")
        detail = preview["rows"][0]["detail"]
        assert "Revision:" in detail and detail.endswith("Collect apples.")
        assert "Harvest" not in detail
        if qt:
            from ozagia.native_workspace import run_native

            result = run_native(shell, keys=iter(["submit:Which orchard?", "render"]))
            assert result["surface"] == "qt"
            posted = shell.current
        else:
            event = shell.frame.interaction("draft", "Which orchard?")
            posted = shell.interact(event)
            with pytest.raises(ValueError):
                shell.interact(event)
        assert "Which orchard?" in str(posted)
        assert posted["rows"][0]["detail"].startswith("Collect apples.\n")


@pytest.fixture
def review(tmp_path):
    source = tmp_path / "source.ozma"
    with Package.create(source) as pack:
        with pack.workspace(expected=pack.head) as batch:
            for name in ("a", "binary", "long"):
                batch.put(name, b"old")
        base = pack.head
    root = tmp_path / "forge"
    initialize(root, source, expected=base, reviewers=["bea", "cy"])
    grants = {"read", "comment", "review"}
    client = Client(root, "bea", authorize=lambda actor, op: op in grants)
    author = Client(root, "ada", authorize=lambda actor, op: op in {"read", "propose"})
    text = "🍏\r\n" * 30 + "café\r\npear\r\n"
    point = author.propose({"a": text.encode(), "binary": b"\xff", "long": b"x" * 100000},
                           base=base, title="Fruit", issue="i", session="s")
    with ExitStack() as stack:
        controller = forge_controller(stack, client)
        controller.open(client.view()["items"][0]["id"])
        yield controller, client, point, grants


def test_cross_page_range_and_cancel(review):
    c, client, point, _ = review
    assert "lines:binary" not in str(c.view()) and "lines:long" not in str(c.view())
    c.open("lines:a")
    c.open("next")
    c.open("line:31")
    assert "input" not in c.open("line:30")
    with pytest.raises(ValueError, match="no active"):
        c.submit("forged")
    preview = c.open("line:32")
    revision = next(d["after"]["revision"] for d in client.diff(point) if d["resource_id"] == "a")
    assert revision in preview["rows"][0]["detail"]
    assert preview["rows"][0]["detail"].endswith("café\r\npear")
    c.back()
    assert not client.view()["threads"]
    c.open("line:32")
    with pytest.raises(ValueError):
        c.submit(" ")
    c.submit("Check both")
    thread, = client.view()["threads"]
    assert (thread["start"], thread["end"], thread["quote"]) == (90, 100, "café\r\npear")
    assert (thread["point"], thread["revision"]) == (point, revision)


@pytest.mark.parametrize("revoke", [False, True])
def test_stale_or_revoked_selection(review, revoke):
    c, client, point, grants = review
    c.open("lines:a")
    c.open("line:1")
    c.open("line:2")
    if revoke:
        grants.remove("comment")
    else:
        client.review(point, approve=False)
    with pytest.raises(PermissionError if revoke else ValueError):
        c.submit("too late")
    assert "input" not in c.view()
    assert not client.view()["threads"]
