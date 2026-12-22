import os
import pytest

from ozagia.integrations.ozma import authority_custody as c

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix custody")


def signing_inputs(tmp_path):
    pytest.importorskip("cryptography", minversion="43")
    if not os.getuid():
        pytest.skip("no privileged custodian")
    from ozagia.integrations.ozma import local_authority as a

    tmp_path.chmod(0o700)
    accounts = dict(
        designation=os.getuid(),
        review=os.getuid() + 1,
        operator=os.getuid() + 2,
        writer=os.getuid() + 3,
    )
    item = c.prepare(tmp_path, "designation", accounts, create=True)
    ledger = a.Ledger(tmp_path / "test.sqlite")
    policy = dict(
        scope="test",
        designation=dict(principal="owner", key=item["key"]),
        epoch=1,
        writer="worker",
        valid_from=1,
        expires_at=99,
        revoked=[],
    )
    delegation = dict(point="a" * 64, ref=dict(policy=policy, binding=dict(run="c" * 64), ttl=5))
    ledger.append(
        "test",
        "org.ozagia.inventory-designation/1",
        dict(
            decision="designate",
            run="c" * 64,
            epoch=1,
            writer="worker",
            issued_at=10,
            expires_at=99,
        ),
    )
    request = dict(
        role="designation", delegation="a" * 64, evidence="b" * 64, record=ledger.feed()[0]
    )
    pin = a.digest(request)
    return accounts, item, policy, delegation, request, pin


def test_sign_only_reviewed_inventory(tmp_path):
    from ozagia.integrations.ozma import local_authority as a

    accounts, item, policy, delegation, request, pin = signing_inputs(tmp_path)

    def sign():
        return c.sign_inventory(
            tmp_path,
            "designation",
            accounts,
            request,
            delegation=delegation,
            parent=None,
            clock=lambda: 10,
            reviewed_digest=pin,
        )

    assert a.verify(sign(), "owner", item["key"]) == request["record"]
    policy["writer"] = "other"
    with pytest.raises(PermissionError):
        sign()
    policy["writer"] = "worker"
    request["evidence"] = "c" * 64
    with pytest.raises(PermissionError):
        sign()


@pytest.mark.parametrize(
    "fault", ["none", "host", "shared", "pin", "withdraw", "expiry", "rollback"]
)
def test_custodian_reply(tmp_path, monkeypatch, fault):
    import socket
    from ozagia.integrations.ozma import local_authority as a

    if not hasattr(socket, "SO_PEERCRED"):
        pytest.skip("Linux only")
    accounts, item, policy, delegation, request, pin = signing_inputs(tmp_path)
    host = os.getuid() + 10
    left, right = socket.socketpair()
    if fault not in ("host", "shared"):
        monkeypatch.setattr(c, "_peer_uid", lambda sock: host)
    if fault == "shared":
        host = accounts["designation"]
    calls = []

    def reviewed():
        calls.append(1)
        if fault == "withdraw" and len(calls) == 2:
            return None
        return dict(
            delegation=delegation, parent=None, reviewed_digest="0" * 64 if fault == "pin" else pin
        )

    times = iter([10, 15 if fault == "expiry" else 9 if fault == "rollback" else 10])
    with left, right:
        send, read, _ = c._frames(left, 2)
        if fault not in ("host", "shared"):
            send(request)

        def reply():
            c.answer(
                right,
                tmp_path,
                "designation",
                accounts,
                host_uid=host,
                reviewed=reviewed,
                clock=lambda: next(times),
                timeout=2,
            )

        if fault == "none":
            reply()
            assert a.verify(read(), "owner", item["key"]) == request["record"]
        else:
            with pytest.raises(PermissionError):
                reply()
            assert left.recv(1) == b""
            if fault in ("host", "shared"):
                assert not calls


def test_account_map_pin(tmp_path):
    import hashlib
    import json

    path = tmp_path / "roles.json"
    accounts = {role: 2000 + i for i, role in enumerate(c.ROLES)}
    path.write_text(json.dumps(accounts))
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    assert c.pinned_accounts(path, pin) == accounts
    path.write_text(json.dumps(dict(accounts, review=9999)))
    with pytest.raises(PermissionError):
        c.pinned_accounts(path, pin)


@pytest.mark.parametrize("fault", ["none", "oversize", "truncated", "wrong_peer", "duplicate"])
def test_single_exchange(fault):
    import socket
    import json

    if not hasattr(socket, "SO_PEERCRED") or not os.getuid():
        pytest.skip("requires unprivileged Linux credentials")
    accounts = dict(
        review=os.getuid(),
        operator=os.getuid() + 1,
        writer=os.getuid() + 2,
        designation=os.getuid() + 3,
    )
    names = {role: "local." + role for role in c.ROLES}
    left, right = socket.socketpair()
    request = dict(role="designation" if fault == "wrong_peer" else "review")
    with left, right:
        if fault == "wrong_peer":
            with pytest.raises(PermissionError):
                c.exchange(left, accounts, names, request, timeout=1)
            assert right.recv(1) == b""
            return
        payload = b'{"a":1,"a":2}' if fault == "duplicate" else b'{"a":1}'
        size = 65537 if fault == "oversize" else len(payload) + int(fault == "truncated")
        right.sendall(size.to_bytes(4, "big") + payload)
        right.shutdown(socket.SHUT_WR)
        if fault == "none":
            assert c.exchange(left, accounts, names, request, timeout=1) == {"a": 1}
            length = int.from_bytes(right.recv(4), "big")
            assert json.loads(right.recv(length)) == request
        else:
            with pytest.raises((PermissionError, ValueError)):
                c.exchange(left, accounts, names, request, timeout=1)


def test_kernel_peer_identity():
    import socket

    if not hasattr(socket, "SO_PEERCRED") or not os.getuid():
        pytest.skip("requires unprivileged Linux credentials")
    accounts = {role: os.getuid() + i for i, role in enumerate(c.ROLES)}
    names = {role: "local." + role for role in c.ROLES}
    left, right = socket.socketpair()
    with left, right:
        assert c.peer_principal(left, accounts, names) == "local.operator"
        accounts["operator"] += 10
        with pytest.raises(PermissionError):
            c.peer_principal(left, accounts, names)
    with socket.socket() as tcp:
        with pytest.raises(PermissionError):
            c.peer_principal(tcp, accounts, names)


def test_key_custody(tmp_path):
    pytest.importorskip("cryptography", minversion="43")
    if not os.getuid():
        pytest.skip("no privileged custodian")
    accounts = {role: os.getuid() + i for i, role in enumerate(c.ROLES)}
    tmp_path.chmod(0o700)
    with pytest.raises(PermissionError):
        c.prepare(tmp_path, "review", accounts, create=True)
    assert not list(tmp_path.iterdir())
    item = c.prepare(tmp_path, "operator", accounts, create=True)
    assert set(item) == {"key", "role", "uid"} and len(item["key"]) == 64
    with pytest.raises(FileExistsError):
        c.prepare(tmp_path, "operator", accounts, create=True)
    assert item == c.prepare(tmp_path, "operator", accounts)
    (path,) = tmp_path.iterdir()
    path.chmod(0o640)
    with pytest.raises(PermissionError):
        c.prepare(tmp_path, "operator", accounts)
    path.chmod(0o600)
    alias = tmp_path / "alias"
    alias.hardlink_to(path)
    with pytest.raises(PermissionError):
        c.prepare(tmp_path, "operator", accounts)
    path.unlink()
    path.symlink_to(alias)
    with pytest.raises(OSError):
        c.prepare(tmp_path, "operator", accounts)
    tmp_path.chmod(0o750)
    with pytest.raises(PermissionError):
        c.prepare(tmp_path, "operator", accounts)


@pytest.mark.parametrize(
    "fault", ["none", "shared", "wrong_root", "repeat", "key", "principal", "uid", "privileged"]
)
def test_public_preflight(fault):
    pytest.importorskip("cryptography", minversion="43")
    accounts = {role: 2000 + i for i, role in enumerate(c.ROLES)}
    principals = {role: "local." + role for role in c.ROLES}
    records = [dict(role=r, uid=accounts[r], key=c.identity()[1]) for r in c.ROLES]
    pin = records[0]["key"]
    if fault == "shared":
        accounts["writer"] = accounts["review"]
    if fault == "wrong_root":
        pin = c.identity()[1]
    if fault == "repeat":
        records[-1] = records[1]
    if fault == "key":
        records[-1]["key"] = pin
    if fault == "principal":
        principals["review"] = principals["designation"]
    if fault == "uid":
        records[1]["uid"] = accounts["operator"]
    if fault == "privileged":
        accounts["operator"] = records[0]["uid"] = 0
    if fault == "none":
        result = c.enrollment(accounts, principals, records, operator_key=pin)
        assert result["roles"]["operator"]["key"] == pin and not result["dispatch_authorized"]
    else:
        with pytest.raises(PermissionError):
            c.enrollment(accounts, principals, records, operator_key=pin)
