import os
import pytest
from ozagia.integrations.ozma import operator_delegation as op
from ozagia.integrations.ozma import local_authority as a
from ozagia.integrations.ozma import authority_custody as c


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "stale",
        "wrong_root",
        "modified",
        "expired",
        "dispatch",
        "alias",
        "rotation",
        "pause",
    ],
)
def test_operator_review(tmp_path, monkeypatch, fault):
    pytest.importorskip("cryptography", minversion="43")
    if os.name != "posix" or not os.getuid():
        pytest.skip("unprivileged Unix operator required")
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    host = tmp_path / "host"
    host.mkdir(mode=0o700)
    accounts = {role: os.getuid() + i for i, role in enumerate(c.ROLES)}
    principals = {role: "lab." + role for role in c.ROLES}
    root = c.prepare(keys, "operator", accounts, create=True)
    records = [root] + [dict(role=r, uid=accounts[r], key=a.identity()[1]) for r in c.ROLES[1:]]
    binding = dict(run="a" * 64)
    monkeypatch.setattr(a.inventory, "subject", lambda export: export)
    cfg = dict(
        principals=principals,
        records=records,
        scope="lab",
        epoch=4,
        valid_from=1,
        expires_at=90,
        revoked=[],
        project="sdk",
        resource="inventory",
        operations=["inspect"],
        ttl=5,
        why="test transport",
        binding=binding,
    )
    calls = []

    def export():
        calls.append(1)
        if len(calls) > 2 and fault == "rotation":
            return dict(run="c" * 64)
        if len(calls) > 2 and fault == "pause":
            raise PermissionError
        return binding

    args = [cfg, accounts, root["key"], export, lambda: 10]
    proposal = op.prepare(*args)
    pin = a.digest(proposal)
    if fault == "stale":
        cfg["binding"] = dict(run="b" * 64)
    if fault == "wrong_root":
        args[2] = a.identity()[1]
    if fault == "modified":
        cfg["operations"].append("verify")
    if fault == "expired":
        args[-1] = lambda: 90
    if fault == "dispatch":
        cfg["operations"] = ["dispatch"]
    if fault == "alias":
        accounts["review"] = accounts["writer"]

    def issue():
        return op.issue(*args, directory=keys, reviewed_digest=pin)

    if fault != "none":
        with pytest.raises(PermissionError):
            issue()
        return
    event = issue()
    assert event == issue()
    point = event["record"]["point"]
    provider = a.LocalAuthority(
        host,
        issuer=principals["operator"],
        scope="lab",
        root_key=root["key"],
        checkpoint=lambda: (4, point),
        enrollment=lambda: proposal["enrollment"],
        principal=lambda: principals["operator"],
        export=export,
        stopped=lambda: False,
        clock=lambda: 10**10,
    )
    assert provider.install(event) == point
    assert provider.notifications()[0]["kind"] == "designation_required"
    assert not provider.notifications()[0]["dispatch_authorized"]
    proposal["enrollment"]["writer"]["uid"] += 10
    with pytest.raises(PermissionError):
        provider.install(event)
