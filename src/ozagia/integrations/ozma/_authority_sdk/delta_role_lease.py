# SPDX-License-Identifier: MIT
"""Local role activation for a trusted SDK host. Public receipts carry no authority."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3
import time
import uuid

from .delta_ledger import Ledger, _json

KIND = "org.ozma.role-lease/1"
MAX = 9007199254740991


def _require(condition):
    if not condition:
        raise PermissionError("role lease unavailable")


def _id(value):
    _require(type(value) is str and re.fullmatch("[A-Za-z0-9_.:-]{1,128}", value))
    return value


def _number(value):
    _require(type(value) is int and 0 < value <= MAX)
    return value


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


class RoleLeases:
    """One shared trusted database. Resolve identity and current policy inside the lock.

    Callbacks must never re-enter this database. Keep the authority object host-side.
    The conflict domain is the stable scope, independent of sessions and policy epochs.
    """

    def __init__(
        self,
        path,
        *,
        scope,
        authenticate,
        policy,
        eligible,
        stopped,
        may_revoke=None,
        clock=lambda: time.time_ns() // 1000000,
    ):
        self.scope = _id(scope)
        self.authenticate, self.policy, self.eligible = authenticate, policy, eligible
        self.stopped, self.clock = stopped, clock
        self.may_revoke = may_revoke
        self.ledger = Ledger(path)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS role_meta(scope TEXT PRIMARY KEY, epoch INTEGER,
                    policy TEXT, observed INTEGER);
                CREATE TABLE IF NOT EXISTS role_current(scope TEXT, role TEXT, generation INTEGER,
                    lease TEXT, PRIMARY KEY(scope,role));
                CREATE TABLE IF NOT EXISTS role_history(scope TEXT, role TEXT, identity TEXT,
                    PRIMARY KEY(scope,role,identity));
                CREATE TABLE IF NOT EXISTS role_requests(scope TEXT, request TEXT, fingerprint TEXT,
                    result TEXT, PRIMARY KEY(scope,request));
            """)

    def _connect(self):
        return sqlite3.connect(self.ledger.path, isolation_level=None, timeout=5)

    def _context(self, db):
        actor = json.loads(_json(self.authenticate()))
        _require(
            set(actor) == {"agent", "session", "controller", "lineage", "expiresAt"}
        )
        for field in ("agent", "session", "controller"):
            _id(actor[field])
        roots = actor["lineage"]
        _require(
            type(roots) is list and roots and roots == sorted(set(map(_id, roots)))
        )
        policy = json.loads(_json(self.policy()))
        _require(
            set(policy)
            == {
                "scope",
                "epoch",
                "graph",
                "control",
                "roles",
                "conflicts",
                "expiresAt",
                "maxTtl",
            }
            and policy["scope"] == self.scope
            and type(policy["roles"]) is dict
            and policy["roles"]
        )
        for field in ("epoch", "expiresAt", "maxTtl"):
            _number(policy[field])
        for field in ("graph", "control"):
            _id(policy[field])
        for role, operations in policy["roles"].items():
            _id(role)
            _require(
                type(operations) is list
                and operations
                and len(set(map(_id, operations))) == len(operations)
            )
        _require(type(policy["conflicts"]) is list)
        for pair in policy["conflicts"]:
            _require(
                type(pair) is list
                and len(pair) == 2
                and pair[0] != pair[1]
                and all(role in policy["roles"] for role in pair)
            )
        now = _number(self.clock())
        _number(actor["expiresAt"])
        previous = db.execute(
            "SELECT epoch,policy,observed FROM role_meta WHERE scope=?", (self.scope,)
        ).fetchone()
        fingerprint = _digest(policy)
        if previous:
            _require(
                now >= previous[2]
                and (
                    policy["epoch"] > previous[0]
                    or (policy["epoch"] == previous[0] and fingerprint == previous[1])
                )
            )
        db.execute(
            "INSERT OR REPLACE INTO role_meta VALUES(?,?,?,?)",
            (self.scope, policy["epoch"], fingerprint, now),
        )
        _require(now < actor["expiresAt"])
        return actor, policy, now

    def _begin(self, db):
        db.execute("BEGIN IMMEDIATE")
        try:
            return self._context(db)
        except PermissionError:
            # Only the trusted clock and policy floor can have changed so far.
            db.commit()
            raise

    def _entry(self, db, observed, deadline):
        # A host may stop execution during authentication or policy resolution.
        _require(self.stopped() is False)
        now = _number(self.clock())
        _require(now >= observed)
        db.execute("UPDATE role_meta SET observed=? WHERE scope=?", (now, self.scope))
        _require(now < deadline)

    def _current(self, db, role):
        row = db.execute(
            "SELECT generation,lease FROM role_current WHERE scope=? AND role=?",
            (self.scope, role),
        ).fetchone()
        if not row:
            return 0, None
        return row[0], json.loads(row[1]) if row[1] else None

    def _eligible(self, actor, policy, role, now):
        _require(
            self.stopped() is False
            and role in policy["roles"]
            and now < policy["expiresAt"]
        )
        until = _number(self.eligible(actor["agent"], role, policy["epoch"]))
        _require(now < until)
        return min(until, actor["expiresAt"], policy["expiresAt"])

    def _change(self, action, role, request, *, lease=None, ttl=None):
        _id(role)
        _id(request)
        with closing(self._connect()) as db:
            actor, policy, now = self._begin(db)
            # Retain observed time and policy even on a stale-handle refusal.
            db.execute("SAVEPOINT admission")
            try:
                fingerprint = _digest([action, role, actor, lease, ttl])
                previous = db.execute(
                    "SELECT fingerprint,result FROM role_requests WHERE scope=? AND request=?",
                    (self.scope, request),
                ).fetchone()
                if previous:
                    _require(fingerprint == previous[0])
                    db.commit()
                    return json.loads(previous[1])
                generation, current = self._current(db, role)
                if action != "acquire":
                    _require(current is not None and _json(current) == _json(lease))
                    if action == "revoke":
                        _require(
                            self.may_revoke is not None
                            and self.may_revoke(actor["agent"], role, policy["epoch"])
                            is True
                        )
                    else:
                        _require(current["holder"] == actor)
                if action in ("release", "revoke"):
                    result = dict(
                        id=current["id"], revision=current["revision"], action=action
                    )
                    active = None
                else:
                    until = self._eligible(actor, policy, role, now)
                    _require(_number(ttl) <= policy["maxTtl"])
                    identities = set(
                        [actor["agent"], actor["controller"], *actor["lineage"]]
                    )
                    for pair in policy["conflicts"]:
                        if role in pair:
                            other = pair[1 - pair.index(role)]
                            for identity in identities:
                                _require(
                                    not db.execute(
                                        "SELECT 1 FROM role_history WHERE scope=? AND role=? AND identity=?",
                                        (self.scope, other, identity),
                                    ).fetchone()
                                )
                    if action == "acquire":
                        _require(
                            current is None
                            or current["expiresAt"] <= now
                            or current["epoch"] < policy["epoch"]
                        )
                        generation += 1
                        result = dict(
                            kind=KIND,
                            id=uuid.uuid4().hex,
                            scope=self.scope,
                            role=role,
                            epoch=policy["epoch"],
                            graph=policy["graph"],
                            control=policy["control"],
                            generation=generation,
                            revision=1,
                            holder=actor,
                            validFrom=now,
                            operations=policy["roles"][role],
                        )
                        db.executemany(
                            "INSERT OR IGNORE INTO role_history VALUES(?,?,?)",
                            [(self.scope, role, i) for i in identities],
                        )
                    else:
                        _require(
                            current["epoch"] == policy["epoch"]
                            and now < current["expiresAt"]
                        )
                        result = dict(current, revision=current["revision"] + 1)
                    result["expiresAt"] = min(now + ttl, until)
                    active = _json(result)
                db.execute(
                    "INSERT OR REPLACE INTO role_current VALUES(?,?,?,?)",
                    (self.scope, role, generation, active),
                )
                db.execute(
                    "INSERT INTO role_requests VALUES(?,?,?,?)",
                    (self.scope, request, fingerprint, _json(result)),
                )
                Ledger._insert(
                    db,
                    self.scope,
                    "org.ozma.role-transition/1",
                    dict(
                        request=request,
                        action=action,
                        role=role,
                        result=result,
                        agent=actor["agent"],
                    ),
                    [],
                )
                again, latest, end = self._context(db)
                _require(again == actor and latest == policy)
                if active:
                    _require(
                        end
                        < result["expiresAt"]
                        <= self._eligible(actor, policy, role, end)
                    )
                    _require(self.stopped() is False)
                    final_actor, final_policy, final_time = self._context(db)
                    _require(
                        final_actor == actor
                        and final_policy == policy
                        and final_time < result["expiresAt"]
                    )
                    deadline = result["expiresAt"]
                    if action == "renew":
                        deadline = min(deadline, current["expiresAt"])
                    self._entry(db, final_time, deadline)
                db.commit()
                return result
            except PermissionError:
                # Admission may have observed a newer policy or clock while
                # revalidating. Roll back the transition, never that high-water mark.
                observed = db.execute(
                    "SELECT scope,epoch,policy,observed FROM role_meta WHERE scope=?",
                    (self.scope,),
                ).fetchone()
                db.execute("ROLLBACK TO admission")
                db.execute("INSERT OR REPLACE INTO role_meta VALUES(?,?,?,?)", observed)
                db.commit()
                raise

    def acquire(self, role, ttl_ms, *, request_id):
        return self._change("acquire", role, request_id, ttl=ttl_ms)

    def renew(self, lease, ttl_ms, *, request_id):
        return self._change("renew", lease["role"], request_id, lease=lease, ttl=ttl_ms)

    def release(self, lease, *, request_id):
        return self._change("release", lease["role"], request_id, lease=lease)

    def revoke(self, lease, *, request_id):
        return self._change("revoke", lease["role"], request_id, lease=lease)

    def fenced(self, lease, operation, callback):
        """Guard short local use; external destinations must enforce their own fence."""
        with closing(self._connect()) as db:
            actor, policy, now = self._begin(db)
            try:
                role = lease["role"]
                _, current = self._current(db, role)
                _require(
                    current is not None
                    and _json(current) == _json(lease)
                    and actor == current["holder"]
                    and current["epoch"] == policy["epoch"]
                    and operation in current["operations"]
                    and now
                    < current["expiresAt"]
                    <= self._eligible(actor, policy, role, now)
                )
                _require(self.stopped() is False)
                again, latest, end = self._context(db)
                _require(
                    again == actor
                    and policy == latest
                    and now <= end < current["expiresAt"]
                )
                self._entry(db, end, current["expiresAt"])
                return callback(current["generation"], current["revision"])
            finally:
                db.commit()
