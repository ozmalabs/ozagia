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
        self.authenticated, self.registry, self.checkpoint, self.clock = (
            authenticated,
            registry,
            checkpoint,
            clock,
        )

    def _resolve(self):
        session = self.authenticated()
        require(label(session))
        document = deepcopy(self.registry())
        pin = digest(document)
        require(
            pin == self.checkpoint()
            and set(document)
            == {"scope", "epoch", "graph", "maxTtl", "expiresAt", "sessions", "agents"}
            and document["scope"] == self.scope
        )
        sessions, agents = document["sessions"], document["agents"]
        require(type(sessions) is dict and type(agents) is dict and session in sessions)
        binding = sessions[session]
        require(set(binding) == {"agent", "expiresAt"} and label(binding["agent"]))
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
                and set(row["roles"]) <= {"designation", "writer", "review"}
            )
            for parent in row["parents"]:
                require(
                    label(parent)
                    and parent in agents
                    and agents[parent]["generation"] < row["generation"]
                )
                pending.append(parent)
            seen.add(agent)
            roots.update((agent, row["controller"]))
            deadlines.append(row["expiresAt"])
        now = self.clock()
        require(
            type(now) is int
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
