import os
import socket
import ssl
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import pytest

from ozagia import native_forge_process, native_forge_tls
from ozagia.native_changes import forge_controller
from ozagia.native_forge_process import connect_fixture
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
        ("diff", item["point"], True),
        ("diff", item["point"], "../source"),
        ("diff", item["point"], 0, "file:README.md"),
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
    with pytest.raises(PermissionError):
        bea.diff(item["point"])


def test_bad_frames_and_disconnect(rehearsal):
    with ExitStack() as stack:
        bea = connect(stack, rehearsal._client("bea"))
        for frame in [b"\xff" * 4, (2).to_bytes(4) + bytes(32) + b"[]"]:
            with bea._tls.wrap_socket(socket.socket(), server_hostname="127.0.0.1") as sock:
                sock.settimeout(3)
                sock.connect(("127.0.0.1", bea._port))
                assert len(sock.recv(32)) == 32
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


@pytest.mark.parametrize('process', [False, True])
def test_mutual_tls(rehearsal, process):
    def open_bea():
        if process:
            return connect_fixture(rehearsal.stack, rehearsal.root, 'bea')
        return connect(rehearsal.stack, rehearsal._client("bea"))

    bea = open_bea()
    again = open_bea()
    address = ("127.0.0.1", bea._port)
    with socket.create_connection(address, timeout=3) as plain:
        plain.sendall(b"plain")
        assert plain.recv(32) == b""

    # Even another listener for the same actor has a distinct server identity.
    with pytest.raises(ssl.SSLCertVerificationError):
        with socket.create_connection(address, timeout=3) as raw:
            again._tls.wrap_socket(raw, server_hostname=address[0])

    # Isolate server-side authentication: allow the server, present either
    # no certificate or the other listener's client certificate.
    for context in (ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), again._tls):
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with pytest.raises(ssl.SSLError):
            with socket.create_connection(address, timeout=3) as raw:
                with context.wrap_socket(raw) as sock:
                    sock.recv(32)  # TLS 1.3 may deliver the alert on first read.
    assert bea.view()["items"]


def test_fixture_cleanup_and_generation_failure(rehearsal, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    connect(rehearsal.stack, rehearsal._client("bea"))
    assert not list(tmp_path.iterdir())

    original = native_forge_tls._identity

    def fail_second(directory, purpose, context, peer):
        if purpose == "clientAuth":
            raise OSError("client certificate unavailable")
        original(directory, purpose, context, peer)

    monkeypatch.setattr(native_forge_tls, "_identity", fail_second)
    with pytest.raises(OSError, match="client certificate unavailable"):
        connect(rehearsal.stack, rehearsal._client("cy"))
    assert not list(tmp_path.iterdir())


def test_diff_rejects_path_from_response(rehearsal, monkeypatch):
    bea = connect(rehearsal.stack, rehearsal._client("bea"))
    monkeypatch.setattr(bea, "_call", lambda op: {"items": [{"id": "../source"}]})
    with pytest.raises(ValueError, match="proposal id"):
        bea.view()


def test_controller_rejects_wrong_revision(rehearsal, monkeypatch):
    bea = connect(rehearsal.stack, rehearsal._client("bea"))
    item = bea.view()["items"][0]
    changes = bea.diff(item["point"])
    changes[0]["after"]["revision"] = changes[0]["before"]["revision"]
    monkeypatch.setattr(bea, "diff", lambda *args: changes)
    with pytest.raises(ValueError, match="revision mismatch"):
        forge_controller(rehearsal.stack, bea).open(item["id"])


def test_controller_discussion_and_reconnect(rehearsal):
    with ExitStack() as stack:
        bea = connect(stack, rehearsal._client("bea"))
        assert not hasattr(bea, "root")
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


def test_remote_only_review_and_integration(rehearsal, monkeypatch):
    remotes = [connect_fixture(rehearsal.stack, rehearsal.root, actor)
               for actor in ("bea", "cy", "host")]
    item = remotes[0].view()["items"][0]
    point = item["point"]

    def forbidden(*args, **kwargs):
        pytest.fail("review controller attempted local ledger or Pack access")

    monkeypatch.setattr("ozagia.native_forge.Client._session", forbidden)
    monkeypatch.setattr("ozagia.native_forge.Package.open", forbidden)
    for remote in remotes:
        assert not hasattr(remote, "root")
        controller = forge_controller(rehearsal.stack, remote)
        review = controller.open(item["id"])
        if remote.actor == "bea":
            assert "Collect apples." in controller.open("comment:file:README.md")["rows"][0]["detail"]
            controller.submit("Which apples?")
            controller.back()
        else:
            with pytest.raises(ValueError, match="stale decision"):
                remote.diff(point)
        row, = controller.open("compare")["rows"]
        assert "+Collect apples." in row["detail"]
        before, after = controller.open(row["id"])["rows"]
        assert before["detail"] == "Harvest\n"
        assert after["detail"] == "Harvest\nCollect apples.\n"
        controller.back()
        controller.back()
        if remote.actor == "host":
            assert "comment:file:README.md" not in str(review)
            assert "Verified local Pack" in str(controller.open("integrate"))
        else:
            controller.open("approve")


def test_diff_is_bounded_to_recorded_changes(tmp_path):
    from ozagia.native_forge import Client, Package, initialize

    source, root = tmp_path / "source.ozma", tmp_path / "forge"
    with Package.create(source) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put("private", b"unrelated")
            for i in range(6):
                batch.put(str(i), b"old")
        base = pack.head
    initialize(root, source, expected=base, reviewers=["bea", "cy"])
    ada = Client(root, "ada", authorize=lambda *_: True)
    point = ada.propose({str(i): b"x" * 9000 if i == 0 else b"new" for i in range(6)},
                        base=base, title="many", issue="i", session="s")
    with ExitStack() as stack:
        bea = connect_fixture(stack, root, "bea")
        for offset in (-1, 6, 10**50):
            with pytest.raises(ValueError, match="offset"):
                bea.diff(point, offset)
        with pytest.raises(ValueError, match="stale"):
            bea.diff("../source")
        with pytest.raises(ValueError, match="changed text"):
            bea.comment(point, "private", 0, 1, "unrelated")
        first = bea.diff(point)
        assert first == ada.diff(point)
        assert len(first) == 4 and len(bea.diff(point, 4)) == 2
        assert first[0]["after"]["truncated"] and len(first[0]["after"]["text"]) == 8192
        assert "unrelated" not in str(first + bea.diff(point, 4))
        controller = forge_controller(stack, bea)
        item = bea.view()["items"][0]
        assert "comment:0" not in str(controller.open(item["id"]))
        assert "comment:5" in str(controller.open("next"))
        assert "modified · 5" in str(controller.open("compare"))
        assert "modified · 0" in str(controller.open("prev"))
        (root / (item["id"] + ".ozma")).write_bytes(source.read_bytes())
        with pytest.raises(ValueError):
            bea.diff(point)


@pytest.mark.parametrize('process', [False, True])
def test_concurrent_votes_and_integration(rehearsal, process):
    actors = ('bea', 'cy', 'host')
    if process:
        bea, cy, host = [connect_fixture(rehearsal.stack, rehearsal.root, a) for a in actors]
        assert len({c._owner.pid for c in (bea, cy, host)}) == 3
    else:
        bea, cy, host = [connect(rehearsal.stack, rehearsal._client(a)) for a in actors]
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


def test_process_roles_and_cleanup(rehearsal, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    with ExitStack() as stack:
        for actor in ('ada', 'ci', 'unknown'):
            with pytest.raises(PermissionError):
                connect_fixture(stack, rehearsal.root, actor)
        bea = connect_fixture(stack, rehearsal.root, 'bea')
        host = connect_fixture(stack, rehearsal.root, 'host')
        assert not list(tmp_path.iterdir())
        assert bea._owner.pid != os.getpid()
        point = bea.view()['items'][0]['point']
        with pytest.raises(PermissionError):
            bea.integrate(point)
        with pytest.raises(PermissionError):
            host.review(point, approve=False)
        bea.actor = 'cy'
        with pytest.raises(PermissionError):
            bea.review(point, approve=False)
    for remote in (bea, host):
        assert remote._owner.returncode == 0
        with pytest.raises(OSError):
            socket.create_connection(('127.0.0.1', remote._port), timeout=1)


def test_process_loss_and_explicit_reopen(rehearsal):
    rehearsal.open('bea')
    remote = rehearsal.client_view.client
    item = remote.view()['items'][0]
    rehearsal.open(item['id'])
    remote._owner.kill()
    remote._owner.wait(timeout=5)
    with pytest.raises(ConnectionError):
        remote.review(item['point'], approve=False)
    assert 'Connection lost' in rehearsal.view()['title']
    assert rehearsal.client_view is None
    rehearsal.open('bea')
    again = rehearsal.client_view.client
    assert again._key != remote._key
    assert again.view()['items'] == [item]
    rehearsal.back()
    assert again._owner.returncode == 0


def test_process_startup_failure(rehearsal, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    monkeypatch.setattr('ozagia.native_forge_process.sys.executable', '/missing/ozagia-python')
    assert 'unavailable' in rehearsal.open('bea')['title']
    assert rehearsal.client_view is None
    assert not list(tmp_path.iterdir())


def test_child_tls_failure_reaps_before_return(rehearsal, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    owners = []

    def missing_key(directory):
        contexts = native_forge_tls._prepare(directory)
        (directory / 'serverAuth.key').unlink()
        return contexts

    def reap(owner):
        owners.append(owner)
        original(owner)

    original = native_forge_process._reap
    monkeypatch.setattr(native_forge_process, '_prepare', missing_key)
    monkeypatch.setattr(native_forge_process, '_reap', reap)
    assert 'unavailable' in rehearsal.open('cy')['title']
    assert rehearsal.client_view is None
    owner, = owners
    assert owner.returncode == 1
    assert not list(tmp_path.iterdir())
