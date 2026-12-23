import os
import json
import pytest
from ozagia.integrations.ozma import role_vault as v, local_authority as a

pytestmark = pytest.mark.skipif(os.name != "posix", reason="private local directory")


def setup_vault(tmp_path):
    from ozagia.integrations.ozma.vault_witness import Witness

    pytest.importorskip("cryptography", minversion="43")
    tmp_path.chmod(0o700)
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    audit = tmp_path / "audit"
    audit.mkdir(mode=0o700)
    state = dict(actor="operator", stop=False, now=100, receipts={})

    def authenticate():
        name = state.get("agent")
        if name is not None:
            return dict(
                agent=name,
                controller=state.get("controller", "control." + name),
                lineage=[state.get("root", "root." + name)],
                session="session." + name,
                expiresAt=1000,
            )

    def open_vault(create=False):
        return v.Vault(
            store,
            witness=Witness(audit, "lab", create=create),
            scope="lab",
            principal=lambda: state["actor"],
            agent=authenticate,
            eligible=lambda actor, role, epoch: 900 if state.get("allowed", True) else 1,
            activation=state["receipts"].get,
            control=lambda: dict(
                graph=state["pin"], epoch=1, control="test", maxTtl=100, expiresAt=950
            ),
            clock=lambda: state["now"],
            stopped=lambda: state["stop"],
            create=create,
        )

    vault = open_vault(True)
    passwords = {role: os.urandom(32) for role in v.KINDS}
    for role in v.KINDS:
        state["actor"] = role
        vault.enroll(role, lambda: passwords[role])
    state["pin"] = a.digest(vault.public_graph())
    return open_vault, state, passwords


def assume(vault, state, role):
    receipt = vault.assume(
        role, graph_pin=lambda: state["pin"], ttl_ms=20, request_id=os.urandom(8).hex()
    )
    state["receipts"][role] = receipt
    return role


def release(vault, state, role):
    vault.release(state["receipts"][role], request_id=os.urandom(8).hex())


@pytest.mark.parametrize(
    "fault", ["restore", "history", "partial", "ledger", "request", "meta", "current"]
)
def test_witnessed_history_cannot_disappear(tmp_path, fault):
    from contextlib import closing
    import sqlite3

    reopen, state, _ = setup_vault(tmp_path)
    state.update(actor="writer", agent="one")
    path = tmp_path / "store/role-leases.sqlite"
    prior = path.read_bytes()
    vault = reopen()
    assume(vault, state, "writer")
    release(vault, state, "writer")
    if fault == "restore":
        path.write_bytes(prior)
    else:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                {
                    "history": "DELETE FROM role_history",
                    "partial": "DELETE FROM role_history WHERE identity='control.one'",
                    "ledger": "DELETE FROM delta_ledger",
                    "meta": "DELETE FROM role_meta",
                    "current": "DELETE FROM role_current",
                    "request": "DELETE FROM role_requests",
                }[fault]
            )
    state.update(actor="review", agent="two", controller="control.one")
    with pytest.raises(PermissionError):
        assume(reopen(), state, "review")
    state.update(agent="three", controller="control.three")
    with pytest.raises(PermissionError):
        assume(reopen(), state, "review")


@pytest.mark.parametrize(
    "fault", ["none", "expired", "same_controller", "ttl", "stale", "edited", "missing", "stop"]
)
def test_witnessed_transfer(tmp_path, fault):
    from ozagia.integrations.ozma.role_transfer import inspect_transfer
    from contextlib import closing
    import sqlite3

    reopen, state, _ = setup_vault(tmp_path)
    state.update(agent="one", actor="writer")
    vault = reopen()
    pin = lambda: state["pin"]

    def claim(name):
        receipt = vault.assume("writer", graph_pin=pin, ttl_ms=20, request_id=name)
        state["receipts"]["writer"] = receipt
        return receipt

    first = claim("first")
    old = vault.renew(first, graph_pin=pin, ttl_ms=20, request_id="renew")
    state["receipts"]["writer"] = old
    state["agent"] = "two"
    with pytest.raises(PermissionError):
        claim("overlap")
    state["agent"] = "one"
    if fault == "expired":
        state["now"] += 21
    else:
        release(vault, state, "writer")
    state["agent"] = "two"
    if fault == "same_controller":
        state["controller"] = "control.one"
    current = claim("second")
    vault = reopen()
    assert claim("second") == current
    if fault == "stop":
        state["stop"] = True
    if fault == "stale":
        old = first
    if fault in ("edited", "missing"):
        with closing(sqlite3.connect(tmp_path / "store/role-leases.sqlite")) as db, db:
            if fault == "edited":
                db.execute("UPDATE role_requests SET fingerprint='bad' WHERE request='second'")
            else:
                db.execute('DELETE FROM delta_ledger WHERE ref LIKE \'%"action":"release"%\'')

    def inspect():
        return inspect_transfer(
            vault, old, current, graph_pin=pin, ttl_ms=19 if fault == "ttl" else 20
        )

    if fault != "none":
        with pytest.raises(PermissionError):
            inspect()
        return
    report = inspect()
    assert report["generation"] == 2 and not report["live_handover"] and report == inspect()
    release(vault, state, "writer")
    state["agent"] = "one"
    restored = claim("restored")
    assert (
        inspect_transfer(reopen(), current, restored, graph_pin=pin, ttl_ms=20)["generation"] == 3
    )


@pytest.mark.parametrize(
    "fault", ["none", "actor", "pin", "password", "purpose", "stop", "rotation", "interrupt"]
)
def test_vault_access(tmp_path, fault):
    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    doc = vault.public_graph()
    pin = a.digest(doc)
    roles = v.resolve(doc, "lab")
    state["actor"] = "operator"
    assert len(doc["nodes"]) == 13 and len(doc["edges"]) == 18
    ledger = a.Ledger(tmp_path / "test.sqlite")
    ledger.append("lab", a.DELEGATION, dict(enrollment=pin))
    record = ledger.feed()[0]
    calls = []

    def unlock():
        assert reopen().audit()[-1]["phase"] == "requested"
        calls.append(1)
        if fault == "rotation":
            state["actor"] = "writer"
        if fault == "interrupt":
            raise InterruptedError
        return passwords["review" if fault == "password" else "operator"]

    if fault == "actor":
        state["actor"] = "review"
    if fault == "stop":
        state["stop"] = True
    if fault == "pin":
        pin = "f" * 64
    if fault == "purpose":
        record["kind"] = v.KINDS["review"]

    def sign():
        return vault.sign(
            "operator",
            record,
            reviewed_digest=a.digest(record),
            graph_pin=lambda: pin,
            unlock=unlock,
        )

    if fault == "none":
        assert a.verify(sign(), **roles["operator"]) == record
    else:
        with pytest.raises((PermissionError, ValueError, InterruptedError)):
            sign()
    rows = reopen().audit()
    assert [row["phase"] for row in rows[-2:]] == [
        "requested",
        "completed" if fault == "none" else "denied",
    ]
    assert rows[-1]["request"] == rows[-2]["request"]
    assert len(calls) == int(fault in ("password", "none", "interrupt", "rotation"))
    for secret in passwords.values():
        assert secret not in vault.path.read_bytes()
    assert "PRIVATE KEY" not in json.dumps([doc, rows])


@pytest.mark.parametrize(
    "fault", ["missing", "changed", "truncated", "lost_request", "lost_result", "busy"]
)
def test_audit_fence(tmp_path, fault):
    import fcntl

    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    pin = a.digest(vault.public_graph())
    state["actor"] = "operator"
    ledger = a.Ledger(tmp_path / "test.sqlite")
    ledger.append("lab", a.DELEGATION, dict(enrollment=pin))
    record = ledger.feed()[0]
    calls = []

    def unlock():
        calls.append(1)
        assert vault.witness.check("lab", vault.audit())
        return passwords["operator"]

    if fault == "missing":
        vault.witness.path.unlink()
    if fault in ("changed", "truncated"):
        with vault._db() as db:
            db.execute(
                "UPDATE audit SET actor='other' WHERE seq<=2"
                if fault == "changed"
                else "DELETE FROM audit WHERE seq>6"
            )
    if fault.startswith("lost"):
        original = vault.witness.check

        def lose(scope, rows, *, append=False):
            result = original(scope, rows, append=append)
            if append and rows[-1]["phase"] == (
                "requested" if fault == "lost_request" else "completed"
            ):
                raise InterruptedError
            return result

        vault.witness.check = lose
    lock = os.open(vault.path.parent, os.O_RDONLY)
    try:
        if fault == "busy":
            fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(OSError):
            vault.sign(
                "operator",
                record,
                reviewed_digest=a.digest(record),
                graph_pin=lambda: pin,
                unlock=unlock,
            )
    finally:
        os.close(lock)
    assert len(calls) == int(fault == "lost_result")
    if fault == "lost_result":
        assert reopen().reconcile()
        assert len(reopen().audit()) == 10
    if fault == "lost_request":
        with pytest.raises(PermissionError):
            reopen().reconcile()


def test_pause_during_acknowledgment_withholds_signature(tmp_path):
    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    state["actor"] = "operator"
    pin = a.digest(vault.public_graph())
    ledger = a.Ledger(tmp_path / "proposal.sqlite")
    ledger.append("lab", a.DELEGATION, dict(enrollment=pin))
    record = ledger.feed()[0]
    check = vault.witness.check

    def pause(scope, rows, *, append):
        checksum = check(scope, rows, append=append)
        if append and rows[-1]["phase"] == "completed":
            state["stop"] = True
        return checksum

    vault.witness.check = pause
    with pytest.raises(PermissionError):
        vault.sign(
            "operator",
            record,
            reviewed_digest=a.digest(record),
            graph_pin=lambda: pin,
            unlock=lambda: passwords["operator"],
        )
    assert reopen().reconcile() and reopen().audit()[-1]["phase"] == "completed"


@pytest.mark.parametrize(
    "first,second",
    [
        ("writer", "review"),
        ("review", "writer"),
        ("designation", "review"),
        ("review", "designation"),
    ],
)
def test_assumption_separation_survives_release_and_restart(tmp_path, first, second):
    reopen, state, _ = setup_vault(tmp_path)
    vault = reopen()
    pin = a.digest(vault.public_graph())
    state["agent"] = "agent.a"
    assert assume(vault, state, first) == first
    original = vault.holder(first, pin)
    state["actor"] = second
    with pytest.raises(PermissionError):
        assume(reopen(), state, second)
    state["agent"] = "agent.b"
    with pytest.raises(PermissionError):
        release(reopen(), state, first)
    with pytest.raises(PermissionError):
        assume(reopen(), state, first)
    state["agent"] = "agent.a"
    release(vault, state, first)
    with pytest.raises(PermissionError):
        assume(reopen(), state, second)
    state["agent"] = "agent.b"
    assume(reopen(), state, second)
    assert reopen().holder(second, pin) != original
    state["allowed"] = False
    with pytest.raises(PermissionError):
        vault.holder(second, pin)
    assert any(row["actor"] == "agent.a" and row["phase"] == "denied" for row in vault.audit())


@pytest.mark.parametrize("fault", ["expiry", "ineligible", "session", "principal"])
def test_role_must_survive_final_witness_ack(tmp_path, fault):
    reopen, state, passwords = setup_vault(tmp_path)
    state.update(agent="checker", actor="review")
    vault = reopen()
    assume(vault, state, "review")
    ledger = a.Ledger(tmp_path / "test.sqlite")
    ledger.append("lab", v.KINDS["review"], dict(test=True))
    record = ledger.feed()[0]
    original = vault.witness.check

    def delayed(scope, rows, *, append):
        result = original(scope, rows, append=append)
        if append and rows[-1]["phase"] == "completed":
            if fault == "expiry":
                state["now"] = 120
            if fault == "ineligible":
                state["allowed"] = False
            if fault == "session":
                state["receipts"].clear()
            if fault == "principal":
                state["actor"] = "writer"
        return result

    vault.witness.check = delayed
    with pytest.raises(PermissionError):
        vault.sign(
            "review",
            record,
            reviewed_digest=a.digest(record),
            graph_pin=lambda: state["pin"],
            unlock=lambda: passwords["review"],
        )
    assert reopen().audit()[-1]["phase"] == "completed"


def test_activation_expiring_during_ack_cannot_be_delivered_or_replayed(tmp_path):
    reopen, state, _ = setup_vault(tmp_path)
    state["agent"] = "writer.a"
    vault = reopen()
    original = vault.witness.check

    def delayed(scope, rows, *, append):
        checksum = original(scope, rows, append=append)
        if append and rows[-1]["phase"] == "completed":
            state["now"] = 120
        return checksum

    vault.witness.check = delayed
    for current in (vault, reopen()):
        with pytest.raises(PermissionError):
            current.assume("writer", graph_pin=lambda: state["pin"], ttl_ms=20, request_id="first")
    with pytest.raises(PermissionError):
        assume(reopen(), state, "review")
    state["agent"] = "writer.b"
    assume(reopen(), state, "writer")
    assert state["receipts"]["writer"]["generation"] == 2


def test_expiry_delayed_release_and_related_agent(tmp_path):
    reopen, state, _ = setup_vault(tmp_path)
    state["agent"] = "producer"
    vault = reopen()
    pin = state["pin"]
    assume(vault, state, "writer")
    previous = state["receipts"]["writer"]
    state["now"] = 120
    with pytest.raises(PermissionError):
        reopen().holder("writer", pin)
    state.update(agent="fork", root="root.producer")
    with pytest.raises(PermissionError):
        assume(reopen(), state, "review")
    state.update(agent="producer")
    assume(reopen(), state, "writer")
    assert state["receipts"]["writer"]["generation"] == 2
    with pytest.raises(PermissionError):
        vault.release(previous, request_id="late")
    assert vault.holder("writer", pin) == a.digest(state["receipts"]["writer"])


def test_role_renewal_reopens_lost_response_and_rejects_old_receipt(tmp_path):
    reopen, state, _ = setup_vault(tmp_path)
    state["agent"] = "agent.a"
    vault = reopen()
    assume(vault, state, "review")
    old = state["receipts"]["review"]
    state["now"] = 110

    def renew():
        return reopen().renew(old, graph_pin=lambda: state["pin"], ttl_ms=30, request_id="extend")

    renewed = renew()
    assert renew() == renewed and renewed["expiresAt"] == 140 and renewed["revision"] == 2
    with pytest.raises(PermissionError):
        vault.holder("review", state["pin"])
    with pytest.raises(PermissionError):
        vault.release(old, request_id="old")
    state["receipts"]["review"] = renewed
    assert vault.holder("review", state["pin"]) == a.digest(renewed)
    state["now"] = 140
    with pytest.raises(PermissionError):
        renew()
    assert reopen().reconcile()


def test_concurrent_claims_and_agent_operator_denial(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    reopen, state, _ = setup_vault(tmp_path)
    vault = reopen()
    pin = a.digest(vault.public_graph())
    state["agent"] = "stable.agent"
    barrier = Barrier(2)

    def claim(role):
        session = reopen()
        barrier.wait(timeout=5)
        try:
            return assume(session, state, role)
        except (BlockingIOError, PermissionError):
            return None

    with ThreadPoolExecutor(2) as pool:
        (winner,) = [role for role in pool.map(claim, ["writer", "review"]) if role]
    assert vault.holder(winner, pin)
    state["actor"] = "operator"
    with pytest.raises(PermissionError):
        assume(vault, state, "operator")
    ledger = a.Ledger(tmp_path / "ops.sqlite")
    ledger.append("lab", a.DELEGATION, dict(enrollment=pin))
    record = ledger.feed()[0]
    with pytest.raises(PermissionError):
        vault.sign(
            "operator",
            record,
            reviewed_digest=a.digest(record),
            graph_pin=lambda: pin,
            unlock=pytest.fail,
        )
    state["allowed"] = False
    release(vault, state, winner)
    with pytest.raises(PermissionError):
        assume(vault, state, winner)


def test_graph_cli_preview_and_review(tmp_path, monkeypatch, capsys):
    import sys
    import getpass
    import time
    from ozagia.integrations.ozma import operator_delegation as op

    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    doc = vault.public_graph()
    root = v.resolve(doc, "lab")["operator"]["key"]
    now = int(time.time())
    binding = dict(run="a" * 64)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            dict(
                scope="lab",
                epoch=1,
                valid_from=now - 5,
                expires_at=now + 120,
                revoked=[],
                project="sdk",
                resource="inventory",
                operations=["inspect"],
                ttl=5,
                why="preview test",
                binding=binding,
            )
        )
    )
    monkeypatch.setattr(a.inventory, "subject", lambda x: x)
    monkeypatch.setattr(a, "portfolio_callbacks", lambda *_: (lambda: binding, lambda: False))
    args = [
        "operator_delegation",
        str(tmp_path),
        str(config),
        "--vault",
        str(vault.path.parent),
        "--witness",
        str(vault.witness.path.parent),
        "--principal",
        "operator",
        "--operator-key",
        root,
        "--graph-pin",
        a.digest(doc),
    ]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(getpass, "getpass", pytest.fail)
    op.main()
    preview = json.loads(capsys.readouterr().out)
    assert not preview["dispatch_authorized"] and len(vault.audit()) == 8
    args.extend(["--sign-reviewed-digest", preview["review_digest"]])
    vault.witness.path.rename(tmp_path / "offline")
    with pytest.raises(FileNotFoundError):
        op.main()
    assert not capsys.readouterr().out
    (tmp_path / "offline").rename(vault.witness.path)

    class Secret:
        def encode(self):
            return passwords["operator"]

    monkeypatch.setattr(getpass, "getpass", lambda _: Secret())
    op.main()
    event = json.loads(capsys.readouterr().out)
    assert a.verify(event, "operator", root)["ref"] == preview["proposal"]["grant"]
    assert len(vault.audit()) == 10


@pytest.mark.parametrize(
    "sandbox",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                "OZAGIA_AUTHORITY_TEST_SDK" not in os.environ,
                reason="requires pinned SDK and bubblewrap",
            ),
        ),
    ],
)
@pytest.mark.parametrize(
    "target", [("sdk", "inventory"), ("consumer", "inventory"), ("sdk", "other"), None]
)
def test_leased_host_lifecycle(tmp_path, monkeypatch, sandbox, target):
    from pathlib import Path
    from ozagia.core import inventory_brief
    from ozagia.integrations.ozma import operator_delegation as op
    from ozagia.integrations.ozma.leased_session import LeasedSession

    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    doc = vault.public_graph()
    pin = state["pin"]
    state["actor"] = "operator"
    root = v.resolve(doc, "lab")["operator"]["key"]
    brief = dict(
        task=inventory_brief.TASK,
        packet="a" * 64,
        snapshot="b" * 64,
        owner=None,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
        evidence=dict.fromkeys(inventory_brief.LABELS, "observed"),
        inventory=dict(
            revision="c" * 40,
            writer_evidence=dict(
                boundaries={"source edits": {}}, project_journal=dict(authority=None)
            ),
        ),
    )
    item = inventory_brief.review_subject(
        brief, dict(sha256=a.digest(brief)), brief["packet"], "d" * 64, dict(runtime="e" * 40)
    )
    export = dict(
        subject=item,
        inventory_brief=brief,
        writer_comparison={
            k: dict(unchanged=True, inventory="x", runtime="x")
            for k in ("source edits", "project journal documentation")
        },
    )
    binding = a.inventory.subject(export)
    repo = Path(os.environ["OZAGIA_AUTHORITY_TEST_SDK"]) if sandbox else None
    if not sandbox:
        monkeypatch.setattr(
            a.inventory, "verify", lambda _, pairs: [a.verify(*pair) for pair in pairs]
        )
    cfg = dict(
        scope="lab",
        epoch=1,
        valid_from=1,
        expires_at=99,
        revoked=[],
        project=target[0] if target else "sdk",
        resource=target[1] if target else "inventory",
        operations=["inspect"],
        ttl=5,
        why="session drill",
        binding=binding,
    )
    proposal = op.prepare(cfg, None, root, lambda: export, lambda: 10, role_graph=doc)
    event = op.issue_vault(
        cfg,
        root,
        lambda: export,
        lambda: 10,
        vault=vault,
        reviewed_digest=a.digest(proposal),
        graph_pin=lambda: pin,
        unlock=lambda: passwords["operator"],
    )
    delegation = a.verify(event, "operator", root)
    point = delegation["point"]
    host = tmp_path / "host"
    host.mkdir(mode=0o700)
    common = dict(
        issuer="operator",
        root_key=root,
        scope="lab",
        checkpoint=lambda: (1, point),
        export=lambda: export,
        stopped=lambda: False,
        clock=lambda: 10**10,
    )
    provider = a.LocalAuthority(
        host, **common, enrollment=vault.public_graph, principal=lambda: "operator"
    )
    assert provider.install(event) == point
    now = 10**10
    common["clock"] = lambda: now
    agents = {
        k: dict(
            controller="controller." + k,
            roles=["writer", "designation", "review"],
            parents=[],
            generation=0,
            expiresAt=90000,
        )
        for k in ["first", "second", "third", "fourth"]
    }
    agents["child"] = dict(
        controller="fork", parents=["first"], roles=["review"], generation=1, expiresAt=90000
    )
    registry = dict(
        scope="lab",
        epoch=1,
        graph=pin,
        maxTtl=5000,
        expiresAt=90000,
        agents=agents,
        sessions={k: dict(agent=k, expiresAt=90000) for k in agents},
    )
    registry_pin = a.digest(registry)

    def session(name, role):
        return LeasedSession(
            scope="lab",
            role=role,
            authenticated=lambda: name,
            registry=lambda: registry,
            registry_pin=lambda: registry_pin,
            graph_pin=lambda: pin,
            vault_directory=vault.path.parent,
            witness=vault.witness,
            authority_directory=host,
            issuer="operator",
            operator_key=root,
            checkpoint=common["checkpoint"],
            export=common["export"],
            stopped=common["stopped"],
            clock=common["clock"],
        )

    writer = session("first", "writer")
    claim = writer.acquire(ttl_ms=2000, request_id="write")
    assert writer.on_sdk_wake(claim) is None
    job = dict(request_id="inspect.inventory", subject=a.digest(binding))
    with pytest.raises(PermissionError):
        writer.local_review(claim, point, "inspect", pytest.fail, **job)
    for name in ["first", "child"]:
        with pytest.raises(PermissionError):
            session(name, "review").acquire(ttl_ms=2000, request_id=name)
    parent = None
    for name, role in [("second", "designation"), ("third", "review")]:
        client = session(name, role)
        handle = client.acquire(ttl_ms=2000, request_id=role)

        def exchange(request):
            evidence = dict(delegation=delegation, parent=parent, reviewed_digest=a.digest(request))
            return client.sign_reviewed(
                handle, request, reviewed=lambda: evidence, unlock=lambda: passwords[role]
            )

        with pytest.raises(PermissionError):
            client.decide(
                claim,
                point=point,
                evidence=a.digest(role),
                assess=pytest.fail,
                detached=pytest.fail,
            )
        response = client.decide(
            handle,
            point=point,
            evidence=a.digest(role),
            assess=lambda *_: "designate" if role == "designation" else "accept_inventory",
            detached=exchange,
        )
        parent = response["record"]["point"]
        if role == "review":
            assert writer.on_sdk_wake(claim) is None
            client = session(name, role)
            assert client.recover(handle) == handle
            report = client.inspect_pending(handle, repo)
            assert report["status"] == "matched_external_evidence" and report["binding"] == binding
            assert not report["dispatch_authorized"] and report["acceptance"] is None
            assert client.inspect_pending(handle, repo) is None
        client.release(handle, request_id="done." + role)
    writer = session("first", "writer")
    assert writer.acquire(ttl_ms=2000, request_id="write") == claim
    renewed = writer.renew(claim, ttl_ms=3000, request_id="renew")
    writer = session("first", "writer")
    with pytest.raises(PermissionError):
        writer.recover(claim)
    with pytest.raises(PermissionError):
        session("second", "writer").recover(renewed)
    assert writer.recover(renewed) == renewed
    if target is None:
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(host / "authority.sqlite")) as db, db:
            db.execute(
                "CREATE TRIGGER fail_notify BEFORE INSERT ON outbox WHEN NEW.kind='sdk_inventory_completed' BEGIN SELECT RAISE(ABORT,'notification failed'); END"
            )
        with pytest.raises(sqlite3.IntegrityError, match="notification failed"):
            writer.on_sdk_wake(renewed)
        with closing(sqlite3.connect(host / "authority.sqlite")) as db, db:
            assert db.execute("SELECT outcome FROM local_reviews").fetchall() == [(None,)]
            db.execute("DROP TRIGGER fail_notify")
        with pytest.raises(RuntimeError, match="reconciliation"):
            writer.on_sdk_wake(renewed)
        assert not any(e["kind"] == "sdk_inventory_completed" for e in provider.notifications())
        return
    if target != ("sdk", "inventory"):
        assert writer.on_sdk_wake(renewed) is None
        with pytest.raises(PermissionError):
            writer.inspect_sdk_inventory(renewed, point)
        writer.release(renewed, request_id="done.writer")
        return
    with pytest.raises(PermissionError):
        writer.local_review(claim, point, "inspect", pytest.fail, **job)
    calls = []

    def inspect(fence):
        calls.append(fence)
        return a.digest([binding, fence])

    result = writer.local_review(renewed, point, "inspect", inspect, **job)
    assert result == a.digest([binding, 1]) and calls == [1]
    writer = session("first", "writer")
    writer.recover(renewed)
    assert writer.local_review(renewed, point, "inspect", pytest.fail, **job) == result
    with pytest.raises(PermissionError):
        writer.local_review(
            renewed, point, "inspect", pytest.fail, request_id=job["request_id"], subject="b" * 64
        )

    def interrupted(fence):
        calls.append(fence)
        raise InterruptedError

    second = dict(request_id="inspect.other", subject="c" * 64)
    with pytest.raises(InterruptedError):
        writer.local_review(renewed, point, "inspect", interrupted, **second)
    writer = session("first", "writer")
    writer.recover(renewed)
    with pytest.raises(RuntimeError, match="reconciliation"):
        writer.local_review(renewed, point, "inspect", pytest.fail, **second)
    assert len(calls) == 2
    if sandbox:
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from test_role_channel import tls_pair
        from ozagia.integrations.ozma import role_channel, authority_custody

        transport = tmp_path / "transport"
        transport.mkdir()
        server, client_tls, fingerprint, _ = tls_pair(transport)
        doc = dict(
            schema="org.ozagia.role-peers/1",
            scope="lab",
            registry=registry_pin,
            peers={fingerprint: "first"},
        )
        peer_pin = a.digest(doc)
        host_config = dict(
            registry=lambda: registry,
            graph_pin=lambda: pin,
            vault_directory=vault.path.parent,
            witness=vault.witness,
            authority_directory=host,
            issuer="operator",
            operator_key=root,
            checkpoint=common["checkpoint"],
            export=common["export"],
            clock=common["clock"],
        )

        def serve(sock):
            return role_channel.sdk_wake(
                server.wrap_socket(sock, server_side=True),
                context=server,
                scope="lab",
                registry_pin=lambda: registry_pin,
                directory=lambda: doc,
                checkpoint=lambda: peer_pin,
                stopped=common["stopped"],
                host=host_config,
                expected=renewed,
                timeout=30,
            )

        with ThreadPoolExecutor(1) as pool:
            left, right = socket.socketpair()
            left.settimeout(5)
            right.settimeout(5)
            future = pool.submit(serve, left)
            with client_tls.wrap_socket(right, server_hostname="host") as remote:
                send, read, _ = authority_custody._frames(remote, 5)
                send(dict(wake=read()["challenge"]))
                inspected = future.result()
    else:
        # Simulate a prior completed review from before completion events existed.
        inspected = writer.inspect_sdk_inventory(renewed, point)
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(host / "authority.sqlite")) as db, db:
            assert (
                db.execute("DELETE FROM outbox WHERE kind='sdk_inventory_completed'").rowcount == 1
            )
    assert inspected["binding"] == binding and not inspected["dispatch_authorized"]
    writer = session("first", "writer")
    writer.recover(renewed)
    if not sandbox:
        assert writer.on_sdk_wake(renewed) == inspected
    assert writer.inspect_sdk_inventory(renewed, point) == inspected
    assert writer.on_sdk_wake(renewed) is None
    completed = [
        event for event in provider.notifications() if event["kind"] == "sdk_inventory_completed"
    ]
    assert len(completed) == 1 and completed[0]["point"] == point
    assert (
        completed[0]["data"]["result"] == inspected["result"]
        and not completed[0]["dispatch_authorized"]
    )
    with pytest.raises(PermissionError):
        writer.inspect_sdk_inventory(renewed, "wrong")
    with pytest.raises(PermissionError):
        session("third", "review").inspect_sdk_inventory(renewed, point)
    import sqlite3
    from contextlib import closing

    if not sandbox:
        with closing(sqlite3.connect(host / "authority.sqlite")) as db:
            (original,) = db.execute(
                "SELECT payload FROM outbox WHERE kind='sdk_inventory_completed'"
            ).fetchone()
            for bad in (
                "{",
                json.dumps(dict(json.loads(original), subject="f" * 64), sort_keys=True),
            ):
                with db:
                    db.execute(
                        "UPDATE outbox SET payload=? WHERE kind='sdk_inventory_completed'", (bad,)
                    )
                with pytest.raises(PermissionError):
                    writer.on_sdk_wake(renewed)
                with pytest.raises(PermissionError):
                    writer.inspect_sdk_inventory(renewed, point)
            with db:
                db.execute(
                    "UPDATE outbox SET payload=? WHERE kind='sdk_inventory_completed'", (original,)
                )
                saved = db.execute(
                    "SELECT * FROM local_reviews WHERE request LIKE 'sdk.inventory.%'"
                ).fetchone()
                db.execute("DELETE FROM local_reviews WHERE request LIKE 'sdk.inventory.%'")
            with pytest.raises(PermissionError):
                writer.on_sdk_wake(renewed)
            with pytest.raises(PermissionError):
                writer.inspect_sdk_inventory(renewed, point)
            with db:
                db.execute("INSERT INTO local_reviews VALUES(?,?,?,?,?)", saved)
        assert writer.on_sdk_wake(renewed) is None

    with closing(sqlite3.connect(host / "authority.sqlite")) as db, db:
        assert (
            db.execute(
                "UPDATE local_reviews SET outcome=? WHERE request LIKE 'sdk.inventory.%'",
                ("0" * 64,),
            ).rowcount
            == 1
        )
    with pytest.raises(PermissionError):
        writer.inspect_sdk_inventory(renewed, point)
    with pytest.raises(PermissionError):
        writer.on_sdk_wake(renewed)
    if sandbox:

        def expire(fence):
            nonlocal now
            now += 3 * 10**9
            return a.digest(fence)

        with pytest.raises(PermissionError):
            writer.local_review(
                renewed, point, "inspect", expire, request_id="expires", subject=a.digest("expires")
            )
        with closing(sqlite3.connect(host / "authority.sqlite")) as db:
            assert db.execute(
                "SELECT outcome FROM local_reviews WHERE request='expires'"
            ).fetchone() == (None,)
    else:
        with closing(sqlite3.connect(host / "authority.sqlite")) as db, db:
            db.execute(
                "UPDATE local_reviews SET outcome=? WHERE request LIKE 'sdk.inventory.%'",
                (inspected["result"],),
            )
        successor = writer.renew(renewed, ttl_ms=4000, request_id="renew.again")
        with pytest.raises(PermissionError):
            writer.inspect_sdk_inventory(successor, point)
        writer.release(successor, request_id="done.writer")
        replacement = session("fourth", "writer")
        claim2 = replacement.acquire(ttl_ms=2000, request_id="takeover")
        replacement = session("fourth", "writer")
        replacement.recover(claim2)
        for wrong in [claim, renewed, claim2]:
            with pytest.raises(PermissionError):
                replacement.inspect_transfer(claim2, previous=wrong, ttl_ms=2000)
        transfer = replacement.inspect_transfer(claim2, previous=successor, ttl_ms=2000)
        assert transfer["generation"] == 2 and transfer["current"] == claim2
        assert replacement.on_sdk_wake(claim2) is None
        replacement.release(claim2, request_id="return")
        restored = writer.acquire(ttl_ms=2000, request_id="resume")
        assert writer.inspect_transfer(restored, previous=claim2, ttl_ms=2000)["generation"] == 3
        assert writer.on_sdk_wake(restored) is None
        writer.release(restored, request_id="finished")
        assert (
            len([e for e in provider.notifications() if e["kind"] == "sdk_inventory_completed"])
            == 1
        )
    with pytest.raises(PermissionError):
        session("first", "review").acquire(ttl_ms=2000, request_id="late")


def test_graph_delegation(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import operator_delegation as op, authority_custody as custody

    reopen, state, passwords = setup_vault(tmp_path)
    vault = reopen()
    doc = vault.public_graph()
    pin = a.digest(doc)
    root = v.resolve(doc, "lab")["operator"]["key"]
    state["actor"] = "operator"
    binding = dict(run="a" * 64)
    monkeypatch.setattr(a.inventory, "subject", lambda x: x)
    cfg = dict(
        scope="lab",
        epoch=1,
        valid_from=1,
        expires_at=99,
        revoked=[],
        project="sdk",
        resource="inventory",
        operations=["inspect"],
        ttl=5,
        why="vault test",
        binding=binding,
    )
    proposal = op.prepare(cfg, None, root, lambda: binding, lambda: 10, role_graph=doc)
    event = op.issue_vault(
        cfg,
        root,
        lambda: binding,
        lambda: 10,
        vault=vault,
        reviewed_digest=a.digest(proposal),
        graph_pin=lambda: pin,
        unlock=lambda: passwords["operator"],
    )
    delegation = a.verify(event, "operator", root)
    point = delegation["point"]
    host = tmp_path / "host"
    host.mkdir(mode=0o700)
    provider = a.LocalAuthority(
        host,
        issuer="operator",
        root_key=root,
        scope="lab",
        checkpoint=lambda: (1, point),
        enrollment=vault.public_graph,
        holder=vault.holder,
        export=lambda: binding,
        principal=lambda: state["actor"],
        stopped=lambda: False,
        clock=lambda: 10**10,
    )
    assert provider.install(event) == point
    parent = None
    for role in ("designation", "review"):
        state["actor"] = role
        state["agent"] = "agent." + role
        assume(vault, state, role)

        def exchange(request):
            return custody.sign_inventory(
                None,
                role,
                None,
                request,
                delegation=delegation,
                parent=parent,
                clock=lambda: 10,
                reviewed_digest=a.digest(request),
                vault=reopen(),
                graph_pin=lambda: pin,
                unlock=lambda: passwords[role],
            )

        response = provider.decide(
            role,
            point=point,
            evidence=a.digest(role),
            assess=lambda *_: "designate" if role == "designation" else "accept_inventory",
            detached=exchange,
        )
        parent = response["record"]["point"]
    assert provider.notifications()[-1]["kind"] == "inspection_required"
    monkeypatch.setattr(a.inventory, "verify", lambda _, pairs: [a.verify(*pair) for pair in pairs])
    assert provider.on_wake(None)["status"] == "matched_external_evidence"
    state["actor"] = "writer"
    with pytest.raises(PermissionError):
        provider.acquire(point, "inspect")
    state["agent"] = "agent.writer"
    assume(vault, state, "writer")
    assert vault.assumed_principal("writer", pin) == "writer"
    lease = provider.acquire(point, "inspect")
    assert provider.fenced(lease, point, "inspect", lambda fence: fence) == 1
    state["receipts"]["writer"] = vault.renew(
        state["receipts"]["writer"], graph_pin=lambda: pin, ttl_ms=30, request_id="extend-writer"
    )
    with pytest.raises(PermissionError):
        provider.fenced(lease, point, "inspect", pytest.fail)
    provider.release(lease)
    lease = provider.acquire(point, "inspect")
    release(vault, state, "writer")
    state["agent"] = "agent.successor"
    assume(vault, state, "writer")
    with pytest.raises(PermissionError):
        provider.fenced(lease, point, "inspect", pytest.fail)
    provider.release(lease)
    assert [
        x["role"] for x in reopen().audit() if x["phase"] == "completed" and x["action"] == "sign"
    ] == ["operator", "designation", "review"]
    doc["edges"].pop()
    with pytest.raises((PermissionError, ValueError)):
        v.resolve(doc, "lab")
