"""Resolve authenticated sessions against an independently pinned agent graph."""

from copy import deepcopy
import time

from .local_authority import digest, label, require


class RoleSession:
    """Host callbacks supply non-bearer session references and a current registry pin."""

    def __init__(
        self, *, scope, authenticated, registry, checkpoint, clock=lambda: time.time_ns() // 1000000
    ):
        require(label(scope))
        self.scope = scope
        self._session = authenticated()
        self._pin = checkpoint()
        require(label(self._session) and type(self._pin) is str and len(self._pin) == 64)
        self.authenticated, self.registry, self.checkpoint, self.clock = (
            authenticated,
            registry,
            checkpoint,
            clock,
        )

    def _resolve(self):
        session = self.authenticated()
        require(session == self._session and self.checkpoint() == self._pin)
        document = deepcopy(self.registry())
        pin = digest(document)
        require(
            pin == self.checkpoint() == self._pin
            and type(document) is dict
            and set(document)
            == {"scope", "epoch", "graph", "maxTtl", "expiresAt", "sessions", "agents"}
            and document["scope"] == self.scope
            and label(document["graph"])
            and all(
                type(document[k]) is int and 0 < document[k] <= 9007199254740991
                for k in ("epoch", "maxTtl")
            )
        )
        sessions, agents = document["sessions"], document["agents"]
        require(type(sessions) is dict and type(agents) is dict and session in sessions)
        binding = sessions[session]
        require(
            type(binding) is dict
            and set(binding) == {"agent", "expiresAt"}
            and label(binding["agent"])
        )
        name = binding["agent"]
        require(name in agents)
        seen = set()
        pending = [name]
        roots = set()
        deadlines = [binding["expiresAt"], document["expiresAt"]]
        # Keep every ancestor and controller, even for a multi-parent handoff.
        while pending:
            agent = pending.pop()
            if agent in seen:
                continue
            require(label(agent) and agent in agents)
            row = agents[agent]
            require(
                type(row) is dict
                and set(row) == {"controller", "parents", "roles", "expiresAt", "generation"}
                and label(row["controller"])
                and type(row["generation"]) is int
                and row["generation"] >= 0
                and type(row["parents"]) is list
                and (row["generation"] == 0) == (not row["parents"])
                and type(row["roles"]) is list
                and all(label(r) for r in row["roles"])
                and set(row["roles"]) <= {"designation", "writer", "review"}
            )
            for parent in row["parents"]:
                require(
                    label(parent)
                    and parent in agents
                    and type(agents[parent]) is dict
                    and type(agents[parent].get("generation")) is int
                    and agents[parent]["generation"] < row["generation"]
                )
                pending.append(parent)
            seen.add(agent)
            roots.update((agent, row["controller"]))
            deadlines.append(row["expiresAt"])
        now = self.clock()
        require(
            type(now) is int
            and now > 0
            and all(type(end) is int and now < end <= 9007199254740991 for end in deadlines)
        )
        require(session == self.authenticated() and self.checkpoint() == pin)
        actor = dict(
            agent=name,
            session=session,
            controller=agents[name]["controller"],
            lineage=sorted(roots),
            expiresAt=min(deadlines),
        )
        control = {key: document[key] for key in ("graph", "epoch", "maxTtl", "expiresAt")}
        control["control"] = pin
        return actor, control, agents[name]["roles"]

    def agent(self):
        return self._resolve()[0]

    def control(self):
        return self._resolve()[1]

    def eligible(self, agent, role, epoch):
        actor, control, roles = self._resolve()
        require(actor["agent"] == agent and control["epoch"] == epoch and role in roles)
        return actor["expiresAt"]


def inspect_team(
    sessions, *, scope, graph, graph_pin, stopped, clock=lambda: time.time_ns() // 1000000
):
    """Check three already authenticated host channels without activating a role."""
    from .role_vault import resolve

    roles = ("designation", "writer", "review")
    require(type(sessions) is dict and set(sessions) == set(roles))
    channels = dict(sessions)

    def snapshot():
        require(stopped() is False)
        public = deepcopy(graph())
        pin = graph_pin()
        require(digest(public) == pin)
        resolve(public, scope)
        seen = set()
        references = set()
        control = None
        members = {}
        for role in roles:
            session = channels[role]
            require(type(session) is RoleSession and session.scope == scope)
            actor, policy, allowed = session._resolve()
            require(
                role in allowed and policy["graph"] == pin and actor["session"] not in references
            )
            require(control is None or control == policy)
            control = policy
            roots = set(actor["lineage"]) | {actor["agent"], actor["controller"]}
            require(seen.isdisjoint(roots))
            seen.update(roots)
            references.add(actor["session"])
            members[role] = actor
        require(pin == graph_pin() and stopped() is False)
        return control, members

    policy, members = snapshot()
    require((policy, members) == snapshot())
    end = min(row["expiresAt"] for row in members.values())
    now = clock()
    require(type(now) is int and 0 < now < end and stopped() is False)
    return dict(
        scope=scope,
        graph=policy["graph"],
        registry=policy["control"],
        epoch=policy["epoch"],
        team=digest(members),
        expires_at_ms=end,
        disjoint=True,
        leases_checked=False,
        acceptance=None,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
