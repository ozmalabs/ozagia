"""Exercise the installed Ozagia role consumer after SDK verification, in scratch."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

from . import role_session
from ._authority_sdk import delta_ledger, delta_role_lease
from .local_authority import require, digest


def participant(folder, epoch, name):
    end = epoch + 90000
    require(epoch <= time.time_ns() // 1000000 < end)
    names = ("incumbent", "successor")
    registry = dict(
        scope="local.sdk.consumer",
        epoch=epoch,
        graph="local",
        maxTtl=60000,
        expiresAt=end,
        agents={
            n: dict(
                controller="local." + n, parents=[], roles=["writer"], generation=0, expiresAt=end
            )
            for n in names
        },
        sessions={n: dict(agent=n, expiresAt=end) for n in names},
    )
    pin = digest(registry)
    session = role_session.RoleSession(
        scope=registry["scope"],
        authenticated=lambda: name,
        registry=lambda: registry,
        checkpoint=lambda: pin,
    )
    return delta_role_lease.RoleLeases(
        folder / "leases.sqlite",
        scope=registry["scope"],
        authenticate=session.agent,
        policy=lambda: dict(
            session.control(),
            scope=registry["scope"],
            roles={"writer": ["record"], "review": ["check"]},
            conflicts=[["writer", "review"]],
        ),
        eligible=session.eligible,
        stopped=lambda: any(os.path.lexists(folder / n) for n in ("STOP", "PAUSE")),
    )


def step(folder, epoch, phase):
    owner = "incumbent" if phase in ("start", "release", "stale") else "successor"
    leases = participant(folder, epoch, owner)

    def claim():
        return leases.acquire("writer", 60000, request_id=owner)

    if phase == "overlap":
        try:
            claim()
        except PermissionError:
            return "excluded"
        raise ValueError("simultaneous writer")
    lease = claim()
    require(lease["generation"] == (1 if owner == "incumbent" else 2))
    if phase in ("renew", "recover", "finish_renewed", "repeat_release"):
        renewed = leases.renew(lease, 60000, request_id="renew-successor")
        require(renewed["id"] == lease["id"] and renewed["revision"] == 2)
        if phase == "renew":
            # Drop the receipt; the next participant has only the request identity.
            return None
        if phase in ("finish_renewed", "repeat_release"):
            return leases.release(renewed, request_id="finish")["action"]
        return leases.fenced(renewed, "record", lambda generation, revision: [generation, revision])
    if phase == "old_release":
        try:
            leases.release(lease, request_id="old-release")
        except PermissionError:
            return "fenced"
        raise ValueError("superseded revision released current owner")
    if phase in ("release", "finish"):
        return leases.release(lease, request_id=phase)["action"]

    def record(generation, revision):
        with (folder / str(generation)).open("x") as out:
            out.write(owner)
        return [generation, revision]

    if phase in ("stale", "old_write"):

        def denied(*_):
            raise ValueError("stale callback executed")

        try:
            leases.fenced(lease, "record", denied)
        except PermissionError:
            return "fenced"
        raise ValueError("stale writer")
    require(phase in ("start", "takeover"))
    return leases.fenced(lease, "record", record)


def audit(folder, *, pending=False):
    from contextlib import closing

    path = folder / "leases.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        events = [
            json.loads(row[0]) for row in db.execute("SELECT ref FROM delta_ledger ORDER BY seq")
        ]
        current = db.execute("SELECT scope,role,generation,lease FROM role_current").fetchall()
        receipts = {
            key: json.loads(value)
            for key, value in db.execute("SELECT request,result FROM role_requests")
        }
    expected = [
        ("incumbent", "acquire", "incumbent"),
        ("release", "release", "incumbent"),
        ("successor", "acquire", "successor"),
        ("renew-successor", "renew", "successor"),
        ("finish", "release", "successor"),
    ]
    if pending:
        expected.pop()
    require([(e["request"], e["action"], e["agent"]) for e in events] == expected)
    require(all(e["role"] == "writer" for e in events))
    require(receipts == {e["request"]: e["result"] for e in events})
    require(len(current) == 1 and current[0][:3] == ("local.sdk.consumer", "writer", 2))
    active = current[0][3]
    if pending:
        require(active is not None and json.loads(active) == receipts["renew-successor"])
    else:
        require(active is None)
    require(receipts["incumbent"]["id"] != receipts["successor"]["id"])
    for key, generation, rev in [
        ("incumbent", 1, 1),
        ("successor", 2, 1),
        ("renew-successor", 2, 2),
    ]:
        require((receipts[key]["generation"], receipts[key]["revision"]) == (generation, rev))
    for key, end, revision in [
        ("incumbent", "release", 1),
        ("successor", "renew-successor", 2),
        ("renew-successor", "finish", 2),
    ]:
        if pending and end == "finish":
            continue
        require(
            receipts[key]["id"] == receipts[end]["id"] and receipts[end]["revision"] == revision
        )
    return dict(
        transitions=len(events),
        vacant=active is None,
        last_generation=2,
        last_revision=2,
        renewal=digest(receipts["renew-successor"]),
    )


def check(root, revision, guard):
    from ozagia.core.migration_delivery import original

    for module in (delta_role_lease, delta_ledger):
        path = Path(module.__file__)
        require(
            path.read_bytes() == original(root, "show", revision + ":python/ozma_sdk/" + path.name)
        )
    epoch = time.time_ns() // 1000000
    phases = {}
    with tempfile.TemporaryDirectory() as tmp:
        for phase, expected in [
            ("start", [1, 1]),
            ("overlap", "excluded"),
            ("release", "release"),
            ("takeover", [2, 1]),
            ("stale", "fenced"),
            ("renew", None),
            ("old_write", "fenced"),
            ("old_release", "fenced"),
            ("recover", [2, 2]),
            ("finish_renewed", "release"),
            ("repeat_release", "release"),
        ]:
            guard()
            raw = subprocess.check_output(
                [sys.executable, "-IB", "-m", __spec__.name, str(epoch), phase], cwd=tmp, timeout=10
            )
            phases[phase] = json.loads(raw)
            require(phases[phase] == expected)
            if phase == "renew":
                committed = audit(Path(tmp), pending=True)
            elif phase == "recover":
                require(audit(Path(tmp), pending=True) == committed)
        require([(Path(tmp) / n).read_text() for n in ("1", "2")] == ["incumbent", "successor"])
        evidence = audit(Path(tmp))
        require(evidence["renewal"] == committed["renewal"])
        phases["finish"] = phases.pop("finish_renewed")
    guard()
    return dict(
        revision=revision, phases=phases, audit=evidence, provider="local-mock", live_handover=False
    )


if __name__ == "__main__":
    print(json.dumps(step(Path.cwd(), int(sys.argv[1]), sys.argv[2])))
