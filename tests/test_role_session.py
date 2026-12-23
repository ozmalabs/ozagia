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

    def connect():
        return RoleSession(
            scope="sdk",
            authenticated=lambda: state["session"],
            registry=lambda: registry,
            checkpoint=lambda: state["pin"],
            clock=lambda: state["now"],
        )

    return registry, state, connect


@pytest.mark.parametrize("first,second", [("writer", "review"), ("review", "writer")])
def test_multiple_parents_and_new_session_cannot_switch_roles(tmp_path, first, second):
    registry, state, connect = context()
    registry["sessions"]["replacement"] = deepcopy(registry["sessions"]["one"])
    state["pin"] = digest(registry)

    def open_leases():
        session = connect()
        return RoleLeases(
            tmp_path / "lease.sqlite",
            scope="sdk",
            authenticate=session.agent,
            policy=lambda: policy(session),
            eligible=session.eligible,
            stopped=lambda: False,
            clock=lambda: state["now"],
        )

    def policy(session):
        return dict(
            session.control(),
            scope="sdk",
            roles={"writer": ["write"], "review": ["check"]},
            conflicts=[["review", "writer"]],
        )

    leases = open_leases()
    old = leases.acquire(first, 10, request_id="initial")
    leases.release(old, request_id="release")
    for name in ("child", "replacement"):
        state["session"] = name
        with pytest.raises(PermissionError):
            open_leases().acquire(second, 10, request_id=name)
    state["session"] = "three"
    assert (
        open_leases().acquire(second, 10, request_id="independent")["holder"]["agent"] == "three"
    )


def test_callbacks_cannot_mix_authenticated_snapshots():
    registry, state, connect = context()
    session = connect()
    assert session.agent()["agent"] == "one"
    state["session"] = "two"
    with pytest.raises(PermissionError):
        session.control()
    state["session"] = "one"
    registry["epoch"] = 2
    state["pin"] = digest(registry)
    with pytest.raises(PermissionError):
        session.eligible("one", "review", 2)
    assert connect().control()["epoch"] == 2


@pytest.mark.parametrize(
    "fault",
    [
        "untrusted",
        "missing",
        "cycle",
        "expired",
        "unknown",
        "role",
        "epoch",
        "generation",
        "ttl",
        "boolean",
    ],
)
def test_refusal(fault):
    registry, state, connect = context()
    state["session"] = "child"
    if fault == "generation":
        registry["agents"]["two"]["generation"] = False
    if fault == "ttl":
        registry["maxTtl"] = 0
    if fault == "boolean":
        registry["epoch"] = True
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
        connect().eligible("child", "review", 2 if fault == "epoch" else 1)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "controller",
        "child",
        "replacement",
        "wrong_role",
        "stale",
        "drift",
        "stop",
        "expiry",
        "different_registry",
        "graph",
    ],
)
def test_authenticated_team_preflight(fault):
    from ozagia.integrations.ozma.role_session import inspect_team
    from ozagia.integrations.ozma import role_vault as v

    registry, _, _ = context()
    graph = v.graph(
        "sdk",
        {role: dict(principal=role, key=f"{i:02x}" * 32) for i, role in enumerate(v.KINDS, 1)},
    )
    registry["graph"] = digest(graph)
    registry["agents"]["three"]["roles"] = ["designation"]
    names = dict(writer="one", review="two", designation="three")
    if fault == "controller":
        registry["agents"]["two"]["controller"] = "controller.one"
    if fault == "child":
        names["review"] = "child"
    if fault == "replacement":
        registry["sessions"]["two"]["agent"] = "one"
    if fault == "wrong_role":
        registry["agents"]["three"]["roles"] = []
    if fault == "graph":
        registry["graph"] = "old"

    def channel(role):
        doc = deepcopy(registry)
        if fault == "different_registry" and role == "review":
            doc["epoch"] += 1
        pin = digest(doc)
        if fault == "stale" and role == "writer":
            doc["epoch"] += 1
        return RoleSession(
            scope="sdk",
            authenticated=lambda: names[role],
            registry=lambda: doc,
            checkpoint=lambda: pin,
            clock=lambda: 100,
        )

    sessions = {role: channel(role) for role in names}
    calls = 0

    def get_graph():
        nonlocal calls
        calls += 1
        if fault == "drift" and calls == 2:
            names["writer"] = "two"
        return graph

    def run():
        return inspect_team(
            sessions,
            scope="sdk",
            graph=get_graph,
            graph_pin=lambda: digest(graph),
            stopped=lambda: fault == "stop" and calls == 2,
            clock=lambda: 450 if fault == "expiry" else 100,
        )

    if fault != "none":
        with pytest.raises(PermissionError):
            run()
        return
    report = run()
    assert report["disjoint"] and report["expires_at_ms"] == 450
    assert not report["leases_checked"] and not report["dispatch_authorized"]
    assert "controller.one" not in str(report)
