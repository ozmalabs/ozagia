import os
import pytest

from ozagia.integrations.ozma import authority_custody as c

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix custody")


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
