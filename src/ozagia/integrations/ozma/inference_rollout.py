"""Operator-only graph transitions on a provisioned SDK Mesh. No automatic approval."""

from copy import deepcopy
import json

from ._delta.inference_routing import _digest, _unique
from .inference_candidate import _graph
from .inference_decision import verify_decision
from .inference_gate import check_review
from .inference_review import review


def _current(db, mesh):
    row = db.execute("SELECT body FROM inference_graph WHERE mesh=?", (mesh,)).fetchone()
    if not row:
        raise ValueError("Missing provisioned mesh")
    graph = _graph(json.loads(row[0], object_pairs_hook=_unique), "current")
    if graph["mesh"] != mesh or mesh.startswith("local-"):
        raise ValueError("Expected a provisioned mesh outside the built-in local namespace")
    return graph


def _generation(db, mesh):
    row = db.execute("SELECT generation FROM inference_generation WHERE mesh=?", (mesh,)).fetchone()
    if not row:
        raise ValueError("Initialize rollout tracking before requesting a decision")
    return row[0]


def initialize(owner, mesh):
    """Install transaction-local revision tracking before collecting decisions.

    Even a graph replaced outside this API and then restored invalidates an old
    decision. SDK publication uses INSERT OR REPLACE, so track inserts as well.
    """
    with owner._transaction() as db:
        graph = _current(db, mesh)
        db.execute(
            "CREATE TABLE IF NOT EXISTS inference_generation(mesh TEXT PRIMARY KEY, generation INTEGER NOT NULL)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS inference_rollouts(
            mesh TEXT NOT NULL, generation INTEGER NOT NULL, point TEXT UNIQUE NOT NULL,
            action TEXT NOT NULL, target TEXT NOT NULL, review_digest TEXT NOT NULL,
            prior TEXT NOT NULL, decision TEXT NOT NULL, at_ms INTEGER NOT NULL,
            PRIMARY KEY(mesh,generation))""")
        for op in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS inference_history_{op} BEFORE {op} ON inference_rollouts
                BEGIN SELECT RAISE(ABORT,'rollout history is append-only'); END""")
        for op, ref in [("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD")]:
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS inference_epoch_{op} AFTER {op} ON inference_graph
                BEGIN UPDATE inference_generation SET generation=generation+1 WHERE mesh={ref}.mesh; END""")
        db.execute("INSERT OR IGNORE INTO inference_generation VALUES(?,0)", (mesh,))
        return dict(revision=graph["revision"], generation=_generation(db, mesh))


def _apply(owner, mesh, action, event, signer, key, authorize, *, candidate=None, report=None):
    event = deepcopy(event)
    with owner._transaction() as db:
        prior = _current(db, mesh)
        generation = _generation(db, mesh)
        if action == "rollback":
            last = db.execute(
                """SELECT prior,review_digest FROM inference_rollouts
                WHERE mesh=? AND generation=? AND target=? AND action='promote' """,
                (mesh, generation, prior["revision"]),
            ).fetchone()
            if not last:
                raise ValueError("No current promotion to reverse")
            candidate = _graph(json.loads(last[0], object_pairs_hook=_unique), "rollback")
            digest = last[1]
        else:
            if prior["revision"] != report["baseline"]:
                raise ValueError("Stale rollout baseline")
            digest = _digest(report)
        if candidate["mesh"] != mesh or candidate["expires_ms"] != prior["expires_ms"]:
            raise ValueError("Invalid rollout scope or expiry")
        if db.execute(
            "SELECT 1 FROM inference_orders WHERE mesh=? AND actual IS NULL LIMIT 1", (mesh,)
        ).fetchone():
            raise ValueError("Reconcile unresolved reservations before changing the graph")
        now = owner.clock()
        point = verify_decision(
            event,
            signer=signer,
            key=key,
            mesh=mesh,
            action=action,
            expected=prior["revision"],
            target=candidate["revision"],
            review_digest=digest,
            generation=generation,
            now_ms=now,
        )
        if authorize(signer, mesh, action, point) is not True:
            raise PermissionError("Rollout authorization denied")
        now = owner.clock()
        if not event["record"]["ref"]["issued_ms"] <= now < event["record"]["ref"]["expires_ms"]:
            raise ValueError("Decision expired before publication")
        owner._publish(db, candidate, prior["revision"])
        after = _generation(db, mesh)
        if after != generation + 1:
            raise ValueError("Rollout generation did not advance exactly once")
        db.execute(
            "INSERT INTO inference_rollouts VALUES(?,?,?,?,?,?,?,?,?)",
            (
                mesh,
                after,
                point,
                action,
                candidate["revision"],
                digest,
                json.dumps(prior),
                json.dumps(event),
                now,
            ),
        )
        return dict(
            generation=after, revision=candidate["revision"], point=point, review_digest=digest
        )


class Rollout:
    """Host-private authority. Never construct from request-supplied keys or grants."""

    def __init__(self, owner, mesh, *, signer, key, authorize, min_samples=10):
        if not callable(authorize) or type(min_samples) is not int or min_samples < 10:
            raise ValueError("Missing rollout authorization or invalid sample floor")
        self.owner, self.mesh, self.signer, self.key = owner, mesh, signer, key
        self.authorize, self.minimum = authorize, min_samples

    def promote(self, proposal, training, holdout, *, event):
        proposal, training, holdout = deepcopy((proposal, training, holdout))
        baseline = self.owner.snapshot(self.mesh)
        for _, outcomes in (training, holdout):
            if any(not o.get("work") for o in outcomes.values()):
                raise ValueError("Missing verified work identity")
        report = review(baseline, proposal, training, holdout)
        if proposal["min_samples"] < self.minimum:
            raise ValueError("Below authority sample floor")
        check_review(proposal, report)
        return _apply(
            self.owner,
            self.mesh,
            "promote",
            event,
            self.signer,
            self.key,
            self.authorize,
            candidate=proposal["graph"],
            report=report,
        )

    def rollback(self, *, event):
        """Restore only the immediate pre-promotion graph with a separate signed decision."""
        return _apply(
            self.owner, self.mesh, "rollback", event, self.signer, self.key, self.authorize
        )

    def history(self):
        """Host-only summaries, excluding graph bodies, signatures and raw evidence."""
        with self.owner._transaction() as db:
            return [
                dict(generation=g, point=p, action=a, revision=t, review_digest=d, at_ms=ms)
                for g, p, a, t, d, ms in db.execute(
                    """SELECT generation,point,action,target,review_digest,at_ms
                        FROM inference_rollouts WHERE mesh=? ORDER BY generation""",
                    (self.mesh,),
                )
            ]
