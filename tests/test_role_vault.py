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
    state = dict(actor="operator", stop=False)

    def open_vault(create=False):
        return v.Vault(
            store,
            witness=Witness(audit, "lab", create=create),
            scope="lab",
            principal=lambda: state["actor"],
            stopped=lambda: state["stop"],
            create=create,
        )

    vault = open_vault(True)
    passwords = {role: os.urandom(32) for role in v.KINDS}
    for role in v.KINDS:
        state["actor"] = role
        vault.enroll(role, lambda: passwords[role])
    return open_vault, state, passwords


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
    assert len(doc["nodes"]) == 13 and len(doc["edges"]) == 12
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
        export=lambda: binding,
        principal=lambda: state["actor"],
        stopped=lambda: False,
        clock=lambda: 10**10,
    )
    assert provider.install(event) == point
    parent = None
    for role in ("designation", "review"):
        state["actor"] = role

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
    assert [
        x["role"] for x in reopen().audit() if x["phase"] == "completed" and x["action"] == "sign"
    ] == ["operator", "designation", "review"]
    doc["edges"].pop()
    with pytest.raises((PermissionError, ValueError)):
        v.resolve(doc, "lab")
