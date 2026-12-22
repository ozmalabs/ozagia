"""Operator-only graph transitions on a provisioned SDK Mesh. No automatic approval."""

from copy import deepcopy
import json
from contextlib import closing
from pathlib import Path
import sqlite3

from ._delta.inference_routing import _digest, _unique
from .inference_candidate import _graph
from .inference_decision import verify_decision
from .inference_gate import check_review
from .inference_review import review
from .inference_checkpoint import checkpoint
from .inference_history import verify_history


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


def _triggers():
    for op in ("UPDATE", "DELETE"):
        yield f"""CREATE TRIGGER inference_history_{op} BEFORE {op} ON inference_rollouts
                BEGIN SELECT RAISE(ABORT,'rollout history is append-only'); END"""
    for op, ref in [("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD")]:
        yield f"""CREATE TRIGGER inference_epoch_{op} AFTER {op} ON inference_graph
                BEGIN UPDATE inference_generation SET generation=generation+1 WHERE mesh={ref}.mesh; END"""


def _check_tracking(db):
    actual = {
        " ".join(row[0].split())
        for row in db.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'inference_%'"
        )
    }
    if not all(" ".join(sql.split()) in actual for sql in _triggers()):
        raise ValueError("Missing or changed rollout tracking triggers")


def initialize(owner, mesh):
    """Install transaction-local revision tracking before collecting decisions.

    Even a graph replaced outside this API and then restored invalidates an old
    decision. SDK publication uses INSERT OR REPLACE, so track inserts as well.
    """
    with owner._transaction() as db:
        graph = _current(db, mesh)
        existing = db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('inference_generation','inference_rollouts')"
        ).fetchone()[0]
        if existing == 1:
            raise ValueError("Incomplete rollout tracking schema")
        if existing:
            _check_tracking(db)
            if db.execute(
                "SELECT 1 FROM inference_rollouts WHERE mesh=? LIMIT 1", (mesh,)
            ).fetchone():
                _generation(db, mesh)
        db.execute(
            "CREATE TABLE IF NOT EXISTS inference_generation(mesh TEXT PRIMARY KEY, generation INTEGER NOT NULL)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS inference_rollouts(
            mesh TEXT NOT NULL, generation INTEGER NOT NULL, point TEXT UNIQUE NOT NULL,
            action TEXT NOT NULL, target TEXT NOT NULL, review_digest TEXT NOT NULL,
            prior TEXT NOT NULL, decision TEXT NOT NULL, at_ms INTEGER NOT NULL,
            PRIMARY KEY(mesh,generation))""")
        if not existing:
            for sql in _triggers():
                db.execute(sql)
        db.execute("INSERT OR IGNORE INTO inference_generation VALUES(?,0)", (mesh,))
        return dict(revision=graph["revision"], generation=_generation(db, mesh))


def _audit(db, mesh, keys, previous):
    _check_tracking(db)
    graph = _current(db, mesh)
    generation = _generation(db, mesh)
    fields = (
        "mesh",
        "generation",
        "point",
        "action",
        "target",
        "review_digest",
        "prior",
        "decision",
        "at_ms",
    )
    records = []
    for row in db.execute(
        """SELECT mesh,generation,point,action,target,review_digest,prior,decision,at_ms
                              FROM inference_rollouts WHERE mesh=? ORDER BY generation""",
        (mesh,),
    ):
        record = dict(zip(fields, row, strict=True))
        for field in ("prior", "decision"):
            record[field] = json.loads(record[field], object_pairs_hook=_unique)
        records.append(record)
    verify_history(records, mesh=mesh, keys=keys)
    if records and (
        records[-1]["generation"] > generation
        or (records[-1]["generation"] == generation and records[-1]["target"] != graph["revision"])
    ):
        raise ValueError("Current graph does not match rollout history")
    result = checkpoint(mesh, generation, graph["revision"], records, previous=previous)
    if (
        previous is not None
        and generation - previous["generation"] != len(records) - previous["count"]
    ):
        raise ValueError("Unexplained generation gap since trusted checkpoint")
    return result


def audit(path, mesh, *, keys, previous=None):
    """Verify a single SQLite read snapshot without initializing or changing the authority."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        return _audit(db, mesh, keys, previous)


def main():
    """Read-only audit using separately provisioned public keys and optional checkpoint."""
    import argparse
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--mesh", required=True)
    parser.add_argument(
        "--key", nargs=2, action="append", required=True, metavar=("SIGNER", "PUBLIC_PEM")
    )
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    keys = {}
    for signer, filename in args.key:
        key = load_pem_public_key(Path(filename).read_bytes())
        if not signer or signer in keys or not isinstance(key, Ed25519PublicKey):
            parser.error("Expected unique signer IDs and Ed25519 public keys")
        keys[signer] = key
    previous = None
    if args.previous is not None:
        previous = json.loads(args.previous.read_bytes(), object_pairs_hook=_unique)
        if not isinstance(previous, dict):
            parser.error("Expected a trusted checkpoint object")
    result = audit(args.database, args.mesh, keys=keys, previous=previous)
    print(json.dumps(result, sort_keys=True))


def _apply(
    owner,
    mesh,
    action,
    event,
    signer,
    key,
    authorize,
    *,
    keys,
    previous,
    candidate=None,
    report=None,
):
    event = deepcopy(event)
    with owner._transaction() as db:
        before = _audit(db, mesh, keys, previous)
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
            generation=after,
            revision=candidate["revision"],
            point=point,
            review_digest=digest,
            checkpoint=_audit(db, mesh, keys, before),
        )


class Rollout:
    """Host-private authority. Never construct from request-supplied keys or grants."""

    def __init__(
        self, owner, mesh, *, signer, key, authorize, min_samples=10, historical_keys=None
    ):
        if not callable(authorize) or type(min_samples) is not int or min_samples < 10:
            raise ValueError("Missing rollout authorization or invalid sample floor")
        self.owner, self.mesh, self.signer, self.key = owner, mesh, signer, key
        self.authorize, self.minimum = authorize, min_samples
        self.keys = dict(historical_keys or {})
        if signer in self.keys:
            raise ValueError("Use distinct key IDs for historical signers")
        self.keys[signer] = key

    def promote(self, proposal, training, holdout, *, event, previous=None):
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
            keys=self.keys,
            previous=previous,
            candidate=proposal["graph"],
            report=report,
        )

    def rollback(self, *, event, previous=None):
        """Restore only the immediate pre-promotion graph with a separate signed decision."""
        return _apply(
            self.owner,
            self.mesh,
            "rollback",
            event,
            self.signer,
            self.key,
            self.authorize,
            keys=self.keys,
            previous=previous,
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


if __name__ == "__main__":
    main()
