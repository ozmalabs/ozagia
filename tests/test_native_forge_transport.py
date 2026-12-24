import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import pytest

from ozagia.native_changes import forge_controller
from ozagia.native_forge_transport import connect
from ozagia.native_review_workspace import ReviewWorkspace


@pytest.fixture
def rehearsal():
    with ExitStack() as stack:
        workspace = ReviewWorkspace(stack)
        workspace.open("clients")
        yield workspace


def test_identity_and_role_boundaries(rehearsal):
    stack = rehearsal.stack
    for actor in ("ada", "ci"):
        with pytest.raises(PermissionError):
            connect(stack, rehearsal._client(actor))
    local = rehearsal._client("bea")
    local._authorize = lambda *_: True
    bea = connect(stack, local)
    item = bea.view()["items"][0]
    with pytest.raises(PermissionError):
        bea.integrate(item["point"])
    bea.actor = "cy"
    with pytest.raises(PermissionError):
        bea.review(item["point"], approve=False)
    bea.actor = "bea"
    host = connect(stack, rehearsal._client("host"))
    with pytest.raises(PermissionError):
        host.review(item["point"], approve=False)
    for args in [
        ("_session",),
        ("check",),
        ("view", "../other"),
        ("review", item["point"], 1, None),
    ]:
        with pytest.raises(ValueError):
            bea._call(*args)
    with pytest.raises(ValueError, match="size limit"):
        bea.comment(item["point"], "file:README.md", 0, 1, "x" * 20000)
    assert host.view()["items"] == [item]
    assert not host.view()["threads"]
    local._authorize = lambda *_: False
    with pytest.raises(PermissionError):
        bea.view()


def test_bad_frames_and_disconnect(rehearsal):
    with ExitStack() as stack:
        bea = connect(stack, rehearsal._client("bea"))
        for frame in [b"\xff" * 4, (2).to_bytes(4) + bytes(32) + b"[]"]:
            with socket.create_connection(("127.0.0.1", bea._port), timeout=3) as sock:
                assert len(sock.recv(32, socket.MSG_WAITALL)) == 32
                sock.sendall(frame)
                assert sock.recv(1) == b""
        item = bea.view()["items"][0]
        key = bea._key
        bea._key = bytes(32)
        with pytest.raises(ConnectionError):
            bea.review(item["point"], approve=False)
        bea._key = key
        assert bea.view()["items"] == [item]
    with pytest.raises(OSError):
        bea.view()


def test_diff_rejects_path_from_response(rehearsal, monkeypatch):
    bea = connect(rehearsal.stack, rehearsal._client("bea"))
    monkeypatch.setattr(bea, "_call", lambda op: {"items": [{"id": "../source"}]})
    with pytest.raises(ValueError, match="proposal id"):
        bea.view()


def test_controller_discussion_and_reconnect(rehearsal):
    with ExitStack() as stack:
        bea = connect(stack, rehearsal._client("bea"))
        assert bea.root == rehearsal.root
        controller = forge_controller(stack, bea)
        item = bea.view()["items"][0]
        controller.open(item["id"])
        controller.open("comment:file:README.md")
        controller.submit("Which apples?")
    cy = connect(rehearsal.stack, rehearsal._client("cy"))
    args = item["point"], "file:README.md", 1
    cy.reply(*args, "Ripe ones")
    cy.resolve(*args, True)
    again = connect(rehearsal.stack, rehearsal._client("bea"))
    thread = again.view()["threads"][0]
    assert [m["author"] for m in thread["messages"]] == ["bea", "cy"]
    assert thread["resolved_by"] == "cy"
    again.review(item["point"], approve=False)
    assert cy.view()["items"][0]["status"] == "rejected"


def test_concurrent_votes_and_integration(rehearsal):
    bea, cy, host = [connect(rehearsal.stack, rehearsal._client(a)) for a in ("bea", "cy", "host")]
    state = host.view()
    item = state["items"][0]
    check = state["checks"][item["id"]]["point"]
    barrier = Barrier(2)

    def vote(client):
        barrier.wait(timeout=5)
        try:
            return client.review(item["point"], approve=True, check=check)
        except ValueError as exc:
            assert str(exc) == "stale decision"
            return None

    with ThreadPoolExecutor(2) as pool:
        votes = list(pool.map(vote, [bea, cy]))
    assert votes.count(None) == 1
    latest = host.view()["items"][0]
    loser = [bea, cy][votes.index(None)]
    assert latest["votes"] == ["cy" if loser is bea else "bea"]
    decision = loser.review(latest["point"], approve=True, check=check)
    receipt = host.integrate(decision)
    assert host.view()["receipts"][item["id"]] == receipt
    assert host.integrate(decision) == receipt
