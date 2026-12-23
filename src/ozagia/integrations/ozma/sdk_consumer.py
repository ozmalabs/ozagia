"""Exercise the installed Ozagia role consumer after SDK verification, in scratch."""

import json
from pathlib import Path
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
        stopped=lambda: any((folder / n).exists() for n in ("STOP", "PAUSE")),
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
    if phase in ("release", "finish"):
        return leases.release(lease, request_id=phase)["action"]

    def record(generation, revision):
        with (folder / str(generation)).open("x") as out:
            out.write(owner)
        return [generation, revision]

    if phase == "stale":

        def denied(*_):
            raise ValueError("stale callback executed")

        try:
            leases.fenced(lease, "record", denied)
        except PermissionError:
            return "fenced"
        raise ValueError("stale writer")
    require(phase in ("start", "takeover"))
    return leases.fenced(lease, "record", record)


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
            ("finish", "release"),
        ]:
            guard()
            raw = subprocess.check_output(
                [sys.executable, "-IB", "-m", __spec__.name, str(epoch), phase], cwd=tmp, timeout=10
            )
            phases[phase] = json.loads(raw)
            require(phases[phase] == expected)
        require([(Path(tmp) / n).read_text() for n in ("1", "2")] == ["incumbent", "successor"])
    guard()
    return dict(revision=revision, phases=phases, provider="local-mock", live_handover=False)


if __name__ == "__main__":
    print(json.dumps(step(Path.cwd(), int(sys.argv[1]), sys.argv[2])))
