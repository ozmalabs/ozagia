from copy import deepcopy
import pytest
from ozagia.integrations.ozma.role_session import RoleSession, digest
from ozagia.integrations.ozma._authority_sdk.delta_role_lease import RoleLeases


def context():
    def agent(name, parents):
        return dict(
            controller="controller." + name,
            parents=parents,
            roles=["writer", "review"],
            expiresAt=500,
            generation=int(bool(parents)),
        )

    agents = {name: agent(name, []) for name in ("one", "two", "three")}
    agents["child"] = agent("child", ["one", "two"])
    registry = dict(
        scope="sdk",
        epoch=1,
        graph="graph",
        expiresAt=600,
        maxTtl=20,
        agents=agents,
        sessions={name: dict(agent=name, expiresAt=450) for name in agents},
    )
    state = dict(session="one", pin=digest(registry), now=100)
    session = RoleSession(
        scope="sdk",
        authenticated=lambda: state["session"],
        registry=lambda: registry,
        checkpoint=lambda: state["pin"],
        clock=lambda: state["now"],
    )
    return registry, state, session


def test_multiple_parents_and_new_session_cannot_review(tmp_path):
    registry, state, session = context()
    registry["sessions"]["replacement"] = deepcopy(registry["sessions"]["one"])
    state["pin"] = digest(registry)

    def policy():
        return dict(
            session.control(),
            scope="sdk",
            roles={"writer": ["write"], "review": ["check"]},
            conflicts=[["review", "writer"]],
        )

    leases = RoleLeases(
        tmp_path / "lease.sqlite",
        scope="sdk",
        authenticate=session.agent,
        policy=policy,
        eligible=session.eligible,
        stopped=lambda: False,
        clock=lambda: state["now"],
    )
    old = leases.acquire("writer", 10, request_id="write")
    leases.release(old, request_id="release")
    for name in ("child", "replacement"):
        state["session"] = name
        with pytest.raises(PermissionError):
            leases.acquire("review", 10, request_id=name)
    state["session"] = "three"
    assert leases.acquire("review", 10, request_id="independent")["holder"]["agent"] == "three"


@pytest.mark.parametrize(
    "fault", ["untrusted", "missing", "cycle", "expired", "unknown", "role", "epoch"]
)
def test_refusal(fault):
    registry, state, session = context()
    state["session"] = "child"
    if fault == "untrusted":
        state["pin"] = "wrong"
    if fault == "missing":
        del registry["agents"]["two"]
    if fault == "cycle":
        registry["agents"]["child"]["parents"] = ["child"]
    if fault == "expired":
        registry["agents"]["one"]["expiresAt"] = 100
    if fault == "unknown":
        state["session"] = "other"
    if fault == "role":
        registry["agents"]["child"]["roles"] = []
    if fault != "untrusted":
        state["pin"] = digest(registry)
    with pytest.raises(PermissionError):
        session.eligible("child", "review", 2 if fault == "epoch" else 1)
