"""Cross-check local SDK lease history against the separately witnessed vault."""

from collections import Counter
from contextlib import closing
import json
import sqlite3

from ._authority_sdk.delta_role_lease import _digest, _json
from .local_authority import digest, require


def check(vault, rows):
    completed = {
        (r["actor"], r["role"], r["action"], r["target"])
        for r in rows
        if r["phase"] == "completed" and r["action"] in ("assume", "release", "renew")
    }
    with vault._db() as db:
        active = dict(
            db.execute("SELECT role,receipt FROM activations WHERE scope=?", (vault.scope,))
        )
    try:
        with closing(sqlite3.connect(vault._lease_path().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            replay(db, vault.scope, completed, active)
    except (sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        raise PermissionError("unreconciled role history") from exc


def replay(db, scope, completed, active):
    kind = "org.ozma.role-transition/1"
    events = db.execute(
        "SELECT point,ref,parents FROM delta_ledger WHERE scope=? AND kind=? ORDER BY seq",
        (scope, kind),
    )
    history = set()
    current = {}
    generations = Counter()
    requests = {}
    operations = Counter()
    epoch = observed = 0
    for point, body, parents in events:
        ref = json.loads(body)
        require(body == _json(ref) and parents == "[]" and point == _digest([scope, kind, ref, []]))
        role, actor, action, result = ref["role"], ref["agent"], ref["action"], ref["result"]
        require(ref["request"] not in requests)
        requests[ref["request"]] = _json(result)
        prior = current.get(role)
        if action == "release":
            require(
                prior
                and prior["holder"]["agent"] == actor
                and (actor, role, action, digest(prior)) in completed
                and result == dict(action="release", id=prior["id"], revision=prior["revision"])
            )
            current[role] = None
        else:
            holder = result["holder"]
            epoch = max(epoch, result["epoch"])
            observed = max(observed, result["validFrom"])
            require(
                result["scope"] == scope and result["role"] == role and holder["agent"] == actor
            )
            if action == "acquire":
                generations[role] += 1
                require(result["revision"] == 1)
                history.update((role, x) for x in [actor, holder["controller"], *holder["lineage"]])
                action = "assume"
            else:
                require(
                    action == "renew"
                    and prior
                    and result
                    == dict(prior, revision=prior["revision"] + 1, expiresAt=result["expiresAt"])
                )
            require(result["generation"] == generations[role])
            current[role] = result
        operations[actor, role, action] += 1
    require(operations == Counter((a, r, k) for a, r, k, _ in completed))
    require(active == {r: digest(v) for r, v in current.items() if v})
    if (
        not requests
        and not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'role_%'").fetchone()
    ):
        return
    if requests:
        floor = db.execute(
            "SELECT epoch,observed FROM role_meta WHERE scope=?", (scope,)
        ).fetchone()
        require(floor and floor[0] >= epoch and floor[1] >= observed)
    require(
        set(db.execute("SELECT role,identity FROM role_history WHERE scope=?", (scope,))) == history
    )
    require(
        dict(db.execute("SELECT request,result FROM role_requests WHERE scope=?", (scope,)))
        == requests
    )
    require(
        set(db.execute("SELECT role,generation,lease FROM role_current WHERE scope=?", (scope,)))
        == {
            (role, generations[role], _json(value) if value else None)
            for role, value in current.items()
        }
    )
