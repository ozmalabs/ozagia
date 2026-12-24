import json
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from multiprocessing import get_context

import pytest

from ozagia.native_changes import Package, demo_controller, forge_controller
from ozagia.native_forge import Client, initialize


def grants(actor, action):
    return action in {
        "ada": {"read", "comment", "propose"},
        "bea": {"read", "comment", "review"},
        "cy": {"read", "comment", "review"},
        "ci": {"read", "check"},
        "host": {"read", "integrate"},
        "viewer": {"read"},
    }.get(actor, set())


def client(root, actor):
    return Client(root, actor, authorize=grants)


def propose(root, replaces=None):
    ada = client(root, "ada")
    return ada.propose(
        {"a": b"apple" if replaces is None else b"pear"},
        base=ada.view()["base"],
        title="Fruit",
        issue="i",
        session="s",
        replaces=replaces,
    )


@pytest.fixture
def store(tmp_path):
    source = tmp_path / "authorized.ozma"
    with Package.create(source) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put("a", b"fruit")
        base = pack.head
    original = source.read_bytes()
    root = tmp_path / "private"
    initialize(root, source, expected=base, reviewers=["bea", "cy"])
    yield root, propose(root)
    assert source.read_bytes() == original


def green(root, point):
    return client(root, "ci").check(point, passed=True, evidence="suite:42")["point"]


def vote(root, actor, point):
    try:
        return actor, client(root, actor).review(point, approve=True)
    except ValueError as exc:
        assert "stale decision" in str(exc)
        return actor, None


def post(root, actor, point):
    return client(root, actor).comment(point, "a", 0, 2, actor)["id"]


def test_retry_reopens_exact_comment_and_check(store):
    root, point = store
    request = 'a' * 32
    def comment(body, actor='bea'):
        return client(root, actor).comment(point, 'a', 0, 2, body, request_id=request)

    def check(evidence):
        return client(root, 'ci').check(point, passed=True, evidence=evidence, request_id=request)

    first = comment('Why?')
    assert comment('Why?') == first
    assert comment('Why?', 'cy')['id'] != first['id']
    with pytest.raises(ValueError, match='reused'):
        comment('Changed')
    assert len(client(root, 'bea').view()['threads']) == 2
    original = check('one')
    assert check('one') == original
    with pytest.raises(ValueError, match='reused'):
        check('two')
    green(root, point)
    with pytest.raises(ValueError, match='superseded'):
        check('one')
    with pytest.raises(ValueError, match='invalid request'):
        client(root, 'bea').comment(point, 'a', 0, 2, 'Why?', request_id='invalid')


def test_process_restart_concurrent_discussion_and_ballots(store):
    root, point = store
    green(root, point)
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        args = [(root, actor, point) for actor in ("bea", "cy")]
        assert sorted(pool.map(post, *zip(*args))) == [1, 2]
        results = dict(pool.map(vote, *zip(*args)))
    assert sum(p is None for p in results.values()) == 1
    host = client(root, "host")
    state = host.view()
    assert {t["author"] for t in state["threads"]} == {"bea", "cy"}
    latest = state["items"][-1]["point"]
    decision = client(root, next(k for k, v in results.items() if not v)).review(
        latest, approve=True
    )
    assert not list(root.glob("integrated-*"))
    receipt = host.integrate(decision)
    assert client(root, "host").integrate(decision) == receipt
    assert len(list(root.glob("integrated-*"))) == 1
    with Package.open(root / receipt["output"]) as pack:
        pack.verify(expected=receipt["generation"])
        assert pack.resolve("a").read(0, 5) == b"apple"
    assert host.view()["base"] == receipt["generation"]
    next_point = client(root, "ada").propose(
        {"a": b"lemon"}, base=receipt["generation"], title="next", issue="i", session="s"
    )
    assert host.view()["items"][-1]["point"] == next_point
    with pytest.raises(ValueError, match="stale"):
        host.integrate(decision)


def test_invalidation_and_live_grants(store):
    root, p = store
    bea, cy = client(root, "bea"), client(root, "cy")
    bea.comment(p, "a", 0, 3, "which?")
    check = green(root, p)
    ballot = bea.review(p, approve=True)
    rejected = cy.review(ballot, approve=False)
    new = propose(root, rejected)
    assert bea.view()["threads"][0]["outdated"]
    assert bea.view()["items"][-1]["votes"] == []
    with pytest.raises(ValueError, match="stale"):
        green(root, p)
    with pytest.raises(ValueError, match="missing"):
        bea.review(new, approve=True)
    green(root, new)
    with pytest.raises(ValueError, match="stale check"):
        bea.review(new, approve=True, check=check)
    ballot = bea.review(new, approve=True)
    client(root, "ci").check(ballot, passed=False, evidence="regression")
    green(root, ballot)
    with pytest.raises(ValueError, match="missing"):
        cy.review(ballot, approve=True)
    fresh = propose(root, ballot)
    assert cy.view()["items"][-2]["status"] == "superseded"
    green(root, fresh)
    accepted = cy.review(bea.review(fresh, approve=True), approve=True)
    restricted = Client(root, "host", authorize=lambda a, op: a != "bea" and grants(a, op))
    with pytest.raises(PermissionError, match="revoked"):
        restricted.integrate(accepted)
    with pytest.raises(PermissionError):
        bea.integrate(accepted)
    assert not list(root.glob("integrated-*"))


def test_failed_receipt_recovery_and_corruption(store, monkeypatch):
    from ozagia.native_forge import Ledger

    root, p = store
    green(root, p)
    decision = client(root, "cy").review(client(root, "bea").review(p, approve=True), approve=True)
    host = client(root, "host")
    with monkeypatch.context() as m:

        def fail(*args, **kwargs):
            raise OSError("interrupted")

        m.setattr(Ledger, "append", fail)
        with pytest.raises(OSError, match="interrupted"):
            host.integrate(decision)
    (output,) = root.glob("integrated-*")
    inode = output.stat().st_ino
    assert not host.view()["receipts"]
    host.integrate(decision)
    assert output.stat().st_ino == inode
    with Package.open(output, writable=True) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put("a", b"bad")
    with pytest.raises(ValueError, match="unexpected head"):
        host.integrate(decision)


def test_source_divergence(store):
    root, p = store
    green(root, p)
    decision = client(root, "cy").review(client(root, "bea").review(p, approve=True), approve=True)
    with Package.open(root / "source.ozma", writable=True) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put("a", b"conflict")
    with pytest.raises(ValueError, match="base=.*current=.*proposed="):
        client(root, "host").integrate(decision)
    assert not list(root.glob("integrated-*"))


def test_typed_controller_and_denials(store):
    root, p = store
    with pytest.raises(PermissionError):
        client(root, "outsider")
    viewer = client(root, "viewer")
    with pytest.raises(PermissionError):
        viewer.comment(p, "a", 0, 2, "no")
    with ExitStack() as stack:
        c = forge_controller(stack, client(root, "bea"))
        key = c.view()["rows"][0]["id"]
        c.open(key)
        assert c.open("comment:a")["input"]["value"] == ""
        assert "ripe?" in json.dumps(c.submit("ripe?"))
        d = forge_controller(stack, client(root, "cy"))
        d.open(key)
        d.open("thread:1:a")
        assert "yes!" in json.dumps(d.submit("yes!"))
        assert "input" not in d.open("resolve")
        with pytest.raises(ValueError, match="thread resolved"):
            c.submit("stale reply")
        with pytest.raises(ValueError):
            d.submit("no")
        readonly = forge_controller(stack, viewer)
        assert "comment:a" not in json.dumps(readonly.open(key))
        assert "input" not in readonly.open("thread:1:a")
        green(root, p)
        c.back()
        assert "approve" in c.view()["reviews"]
        c.open("approve")
        d.back()
        assert "accepted" in json.dumps(d.open("approve"))
        h = forge_controller(stack, client(root, "host"))
        h.open(key)
        assert "Verified local Pack" in json.dumps(h.open("integrate"))
        demo = demo_controller(stack)
        demo.open("inbox")
        demo.open("change-1")
        assert demo.open("thread")["input"]["label"]
        assert "typed reply" in json.dumps(demo.submit("typed reply"))


def test_receipt_cannot_substitute_an_unrelated_pack(store):
    import shutil
    import sqlite3
    from contextlib import closing

    root, p = store
    green(root, p)
    decision = client(root, "cy").review(client(root, "bea").review(p, approve=True), approve=True)
    output = root / f"integrated-{decision}.ozma"
    shutil.copyfile(root / "source.ozma", output)
    original = output.read_bytes()
    host = client(root, "host")
    with pytest.raises(ValueError, match="unexpected head"):
        host.integrate(decision)
    assert output.read_bytes() == original and not host.view()["receipts"]
    output.unlink()
    receipt = host.integrate(decision)
    with closing(sqlite3.connect(root / "review.db")) as db, db:
        db.execute("UPDATE delta_ledger SET ref='{}' WHERE point=?", (receipt["point"],))
    with pytest.raises(ValueError, match="inconsistent ledger"):
        host.view()
