"""Reopen an explicit release and successor claim. No task ownership authority."""

from contextlib import closing
from copy import deepcopy
import json

from ._authority_sdk.delta_role_lease import _digest
from .local_authority import digest, require


def inspect_transfer(vault, previous, current, *, graph_pin, ttl_ms):
    """Check the latest acquisition against the prior receipt and retained audit."""
    return inspect_claim(vault, digest(previous), current, graph_pin=graph_pin, ttl_ms=ttl_ms)


def inspect_claim(vault, previous_digest, current, *, graph_pin, ttl_ms):
    """Resolve the predecessor from the SDK journal, never from an untrusted receipt."""
    new = deepcopy(current)
    role = new["role"]
    pin = graph_pin()
    require(
        role in ("designation", "writer", "review")
        and new["scope"] == vault.scope
        and new["graph"] == pin
        and new["revision"] == 1
        and type(ttl_ms) is int
        and ttl_ms > 0
    )

    def roots(r):
        h = r["holder"]
        return {h["agent"], h["controller"], *h["lineage"]}

    audit = vault.reconcile()
    require(vault.holder(role, pin) == digest(new))
    leases = vault._leases(pin)
    kind = "org.ozma.role-transition/1"

    def inspect():
        with closing(leases._connect()) as db:
            db.execute("BEGIN")
            generation, live = leases._current(db, role)
            require(generation == new["generation"] and digest(live) == digest(new))
            transitions = []
            for point, body, parents in db.execute(
                "SELECT point,ref,parents FROM delta_ledger WHERE scope=? AND kind=? ORDER BY seq DESC",
                (vault.scope, kind),
            ):
                ref = json.loads(body)
                require(parents == "[]" and point == _digest([vault.scope, kind, ref, []]))
                if ref["role"] != role:
                    continue
                row = db.execute(
                    "SELECT fingerprint,result FROM role_requests WHERE scope=? AND request=?",
                    (vault.scope, ref["request"]),
                ).fetchone()
                require(row and digest(json.loads(row[1])) == digest(ref["result"]))
                transitions.append((point, ref, row[0]))
                if len(transitions) == 3:
                    break
            require(len(transitions) == 3)
            return transitions

    rows = inspect()
    (_, claim, claim_hash), (_, release, release_hash), (_, prior, _) = rows
    old = prior["result"]
    require(
        prior["action"] in ("acquire", "renew")
        and digest(old) == previous_digest
        and old["role"] == role
        and old["scope"] == vault.scope
        and old["graph"] == pin
        and old["epoch"] == new["epoch"]
        and old["control"] == new["control"]
        and old["generation"] + 1 == new["generation"]
        and old["id"] != new["id"]
        and roots(old).isdisjoint(roots(new))
        and old["holder"]["session"] != new["holder"]["session"]
        and prior["agent"] == release["agent"] == old["holder"]["agent"]
        and release["action"] == "release"
        and release["result"] == dict(action="release", id=old["id"], revision=old["revision"])
        and claim["action"] == "acquire"
        and claim["agent"] == new["holder"]["agent"]
        and digest(claim["result"]) == digest(new)
    )
    require(
        claim_hash == _digest(["acquire", role, new["holder"], None, ttl_ms])
        and release_hash == _digest(["release", role, old["holder"], old, None])
    )
    events = [
        r
        for r in vault.audit()
        if r["role"] == role
        and r["phase"] == "completed"
        and r["action"] in ("assume", "renew", "release")
    ]
    target = digest([pin, claim["request"], ttl_ms, None])
    require(
        len(events) >= 2
        and events[-1]["action"] == "assume"
        and events[-1]["target"] == target
        and events[-1]["actor"] == claim["agent"]
    )
    # Lost replies may produce repeated, witnessed attempts for the same operation.
    while (
        events
        and events[-1]["action"] == "assume"
        and events[-1]["target"] == target
        and events[-1]["actor"] == claim["agent"]
    ):
        events.pop()
    require(
        events
        and events[-1]["action"] == "release"
        and events[-1]["target"] == digest(old)
        and events[-1]["actor"] == release["agent"]
    )
    require(
        rows == inspect()
        and vault.reconcile() == audit
        and graph_pin() == pin
        and vault.holder(role, pin) == digest(new)
    )
    return dict(
        scope=vault.scope,
        role=role,
        previous=digest(old),
        current=digest(new),
        generation=new["generation"],
        release=rows[1][0],
        claim=rows[0][0],
        audit=audit,
        dispatch_authorized=False,
        live_handover=False,
        acceptance=None,
    )
