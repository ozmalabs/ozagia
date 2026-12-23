"""Graph roles and a local encrypted signing vault. No private-key export API."""

from contextlib import closing
from copy import deepcopy
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from ozagia.core.memory import Builder
from .local_authority import (
    DELEGATION,
    delta_events,
    digest,
    identity,
    label,
    public,
    require,
    verify,
)

KINDS = {
    "operator": DELEGATION,
    "designation": "org.ozagia.inventory-designation/1",
    "review": "org.ozagia.inventory-review/1",
    "writer": "org.ozagia.writer-presence/1",
}
CHECKS = (
    ("review", "writer"),
    ("review", "designation"),
    ("designation", "writer"),
    ("operator", "designation"),
    ("operator", "writer"),
    ("operator", "review"),
)


def graph(scope, roles):
    """Canonical, public Ozagia graph. Roles are scoped and have exactly one principal."""
    require(label(scope) and type(roles) is dict and set(roles) == set(KINDS))
    b = Builder()
    root = b.node("AuthorityScope", {"scope": scope}, key=("AuthorityScope", scope))
    for role, kind in KINDS.items():
        row = roles[role]
        require(set(row) == {"principal", "key"} and label(row["principal"]))
        public(row["key"])
        principal = b.node(
            "Principal", {"principal": row["principal"]}, key=("Principal", row["principal"])
        )
        position = b.node(
            "AuthorityRole", {"role": role, "kind": kind}, key=("AuthorityRole", scope, role)
        )
        key = b.node("VerificationKey", {"key": row["key"]}, key=("VerificationKey", row["key"]))
        b.edge(principal, "holds", position)
        b.edge(position, "within", root)
        b.edge(position, "verified_by", key)
    for checker, subject in CHECKS:
        b.edge(
            b.find(("AuthorityRole", scope, checker)),
            "checks",
            b.find(("AuthorityRole", scope, subject)),
        )
    require(len(b.find_nodes("Principal")) == len(b.find_nodes("VerificationKey")) == len(KINDS))
    return dict(nodes=b.nodes, edges=b.edges)


def resolve(document, scope):
    nodes = {n["id"]: n for n in document["nodes"]}
    roles = {}
    for i, node in nodes.items():
        if node["type"] != "AuthorityRole":
            continue
        (owner,) = [
            nodes[e["src"]] for e in document["edges"] if e["tgt"] == i and e["type"] == "holds"
        ]
        (key,) = [
            nodes[e["tgt"]]
            for e in document["edges"]
            if e["src"] == i and e["type"] == "verified_by"
        ]
        roles[node["attrs"]["role"]] = dict(
            principal=owner["attrs"]["principal"], key=key["attrs"]["key"]
        )
    require(digest(graph(scope, roles)) == digest(document))
    return roles


class Vault:
    """Host owns the callbacks, independently pinned graph, audit storage and unlock UI."""

    def __init__(
        self,
        directory,
        *,
        scope,
        principal,
        stopped,
        witness=None,
        create=False,
        agent=None,
        eligible=None,
        control=None,
        activation=None,
        clock=lambda: time.time_ns() // 1000000,
    ):
        directory = Path(directory)
        require(
            directory.resolve(strict=True) == directory
            and directory.is_dir()
            and directory.stat().st_uid == os.geteuid()
            and directory.stat().st_mode & 0o077 == 0
            and label(scope)
        )
        self.path = directory / "roles.sqlite"
        self.witness = witness
        self.agent, self.eligible = agent, eligible
        self.control, self.activation, self.clock = control, activation, clock
        if witness is not None and hasattr(witness, "path"):
            require(
                not witness.path.is_relative_to(directory)
                and not directory.is_relative_to(witness.path.parent)
            )
        self.scope, self.principal, self.stopped = scope, principal, stopped
        if create:
            from ._authority_sdk.delta_ledger import Ledger

            leases = directory / "role-leases.sqlite"
            os.close(os.open(leases, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600))
            Ledger(leases)
            os.close(os.open(self.path, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600))
            with self._db() as db:
                db.executescript("""CREATE TABLE keys(scope TEXT,role TEXT,principal TEXT,public TEXT UNIQUE,
                    encrypted BLOB,PRIMARY KEY(scope,role),UNIQUE(scope,principal));
                    CREATE TABLE activations(scope TEXT,role TEXT,receipt TEXT,PRIMARY KEY(scope,role));
                    CREATE TABLE audit(seq INTEGER PRIMARY KEY,request TEXT,scope TEXT,actor TEXT,
                    role TEXT,action TEXT,target TEXT,phase TEXT,at_ns INTEGER,UNIQUE(request,phase));""")
        with self._db() as db:
            db.execute("SELECT seq FROM audit LIMIT 1")

    def _db(self):
        st = self.path.lstat()
        require(
            self.path.is_file()
            and self.path.resolve() == self.path
            and st.st_nlink == 1
            and st.st_uid == os.geteuid()
            and st.st_mode & 0o077 == 0
        )
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return closing(db)

    def reconcile(self, *, append=False):
        from .vault_witness import validate

        require(self.witness is not None)
        rows = self.audit()
        checksum = validate(self.scope, rows, pending=append)
        require(self.witness.check(self.scope, deepcopy(rows), append=append) == checksum)
        if not append:
            from .role_continuity import check

            check(self, rows)
        return checksum

    def _access(self, role, action, target, work, release_check=None):
        import fcntl

        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.reconcile()
            return self._locked_access(role, action, target, work, release_check)
        finally:
            os.close(fd)

    def _actor(self, role):
        if role == "operator":
            require(self.agent is None or self.agent() is None)
            return self.principal()
        require(callable(self.agent) and callable(self.eligible))
        identity = self.agent()
        require(type(identity) is dict)
        actor = identity["agent"]
        require(label(actor))
        return actor

    def _lease_path(self):
        path = self.path.parent / "role-leases.sqlite"
        require(
            path.resolve(strict=True) == path
            and path.is_file()
            and path.stat().st_nlink == 1
            and path.stat().st_uid == os.geteuid()
            and not path.stat().st_mode & 0o077
        )
        return path

    def _leases(self, pin):
        from ._authority_sdk.delta_role_lease import RoleLeases

        path = self._lease_path()

        def policy():
            rule = self.control()
            require(rule["graph"] == pin and digest(self.public_graph()) == pin)
            return dict(
                rule,
                scope=self.scope,
                roles={r: ["inventory." + r] for r in KINDS if r != "operator"},
                conflicts=[list(edge) for edge in CHECKS if "operator" not in edge],
            )

        return RoleLeases(
            path,
            scope=self.scope,
            authenticate=self.agent,
            policy=policy,
            eligible=self.eligible,
            stopped=self.stopped,
            clock=self.clock,
        )

    def assume(self, role, *, graph_pin, ttl_ms, request_id):
        return self._activate(role, graph_pin, ttl_ms, request_id, None)

    def renew(self, receipt, *, graph_pin, ttl_ms, request_id):
        previous = deepcopy(receipt)
        return self._activate(previous["role"], graph_pin, ttl_ms, request_id, previous)

    def _activate(self, role, graph_pin, ttl_ms, request_id, previous):
        require(role in ("writer", "designation", "review"))
        pin = graph_pin()

        def claim(db, actor):
            document = self.public_graph()
            require(digest(document) == pin and graph_pin() == pin)
            roles = resolve(document, self.scope)
            require(actor != roles["operator"]["principal"])
            leases = self._leases(pin)
            if previous is None:
                receipt = leases.acquire(role, ttl_ms, request_id=request_id)
            else:
                require(previous["holder"]["agent"] == actor and previous["graph"] == pin)
                receipt = leases.renew(previous, ttl_ms, request_id=request_id)
                require(
                    receipt["id"] == previous["id"]
                    and receipt["revision"] == previous["revision"] + 1
                )
            require(receipt["holder"]["agent"] == actor)
            leases.fenced(receipt, "inventory." + role, lambda *_: None)
            db.execute(
                "INSERT OR REPLACE INTO activations VALUES(?,?,?)",
                (self.scope, role, digest(receipt)),
            )
            return receipt

        def deliver(receipt):
            require(graph_pin() == pin)
            self._leases(pin).fenced(receipt, "inventory." + role, lambda *_: None)
            return True

        action = "assume" if previous is None else "renew"
        return self._access(
            role, action, digest([pin, request_id, ttl_ms, previous]), claim, deliver
        )

    def release(self, receipt, *, request_id):
        role = receipt["role"]
        require(role in ("writer", "designation", "review"))

        def drop(db, actor):
            require(receipt["holder"]["agent"] == actor)
            self._leases(receipt["graph"]).release(receipt, request_id=request_id)
            db.execute(
                "DELETE FROM activations WHERE scope=? AND role=? AND receipt=?",
                (self.scope, role, digest(receipt)),
            )

        self._access(role, "release", digest(receipt), drop)

    def recover(self, role, expected, *, graph_pin):
        require(role in ("writer", "review", "designation"))
        self.reconcile()
        pin = graph_pin()
        actor = self._actor(role)
        with self._db() as db:
            require(
                db.execute(
                    "SELECT receipt FROM activations WHERE scope=? AND role=?", (self.scope, role)
                ).fetchone()
                == (expected,)
            )
        leases = self._leases(pin)
        with closing(leases._connect()) as db:
            _, receipt = leases._current(db, role)
        require(
            receipt is not None
            and digest(receipt) == expected
            and receipt["holder"]["agent"] == actor
        )
        leases.fenced(receipt, "inventory." + role, lambda *_: None)
        require(graph_pin() == pin and self._actor(role) == actor)
        self.reconcile()
        return receipt

    def _holder(self, role, pin):
        actor = self._actor(role)
        require(callable(self.activation))
        receipt = deepcopy(self.activation(role))
        require(
            type(receipt) is dict
            and receipt["role"] == role
            and receipt["holder"]["agent"] == actor
            and receipt["graph"] == pin
        )
        with self._db() as db:
            require(
                db.execute(
                    "SELECT receipt FROM activations WHERE scope=? AND role=?", (self.scope, role)
                ).fetchone()
                == (digest(receipt),)
            )
        self._leases(pin).fenced(receipt, "inventory." + role, lambda *_: None)
        # Fence resource leases and in-flight assessments to this exact renewal revision.
        return digest(receipt)

    def holder(self, role, pin):
        self.reconcile()
        require(self.stopped() is False and digest(self.public_graph()) == pin)
        return self._holder(role, pin)

    def assumed_principal(self, role, pin):
        self.holder(role, pin)
        document = self.public_graph()
        require(digest(document) == pin)
        return resolve(document, self.scope)[role]["principal"]

    def _locked_access(self, role, action, target, work, release_check):
        current = self.principal if action == "enroll" else lambda: self._actor(role)
        actor = current()
        require(label(actor) and role in KINDS and re.fullmatch("[a-f0-9]{64}", target))
        request = uuid.uuid4().hex
        with self._db() as db:

            def log(phase):
                db.execute(
                    "INSERT INTO audit VALUES(NULL,?,?,?,?,?,?,?,?)",
                    (request, self.scope, actor, role, action, target, phase, time.time_ns()),
                )

            log("requested")
            self.reconcile(append=True)
            try:
                require(current() == actor and self.stopped() is False)
                db.execute("BEGIN IMMEDIATE")
                result = work(db, actor)
                require(current() == actor and self.stopped() is False)
                log("completed")
                db.commit()
            except BaseException:
                db.rollback()
                log("denied")
                self.reconcile(append=True)
                raise
            self.reconcile(append=True)
            if release_check is not None:
                require(release_check(result))
            require(current() == actor and self.stopped() is False)
            return result

    def enroll(self, role, unlock):
        from cryptography.hazmat.primitives import serialization as s

        def create(db, actor):
            require(self.agent is None or self.agent() is None)
            password = unlock()
            require(self.agent is None or self.agent() is None)
            require(type(password) is bytes and len(password) >= 20)
            key, pub = identity()
            sealed = key.private_bytes(
                s.Encoding.PEM, s.PrivateFormat.PKCS8, s.BestAvailableEncryption(password)
            )
            db.execute("INSERT INTO keys VALUES(?,?,?,?,?)", (self.scope, role, actor, pub, sealed))
            return dict(principal=actor, key=pub)

        return self._access(role, "enroll", digest([self.scope, role]), create)

    def public_graph(self):
        with self._db() as db:
            return graph(
                self.scope,
                {
                    r: dict(principal=p, key=k)
                    for r, p, k in db.execute(
                        "SELECT role,principal,public FROM keys WHERE scope=?", (self.scope,)
                    )
                },
            )

    def sign(self, role, record, *, reviewed_digest, graph_pin, unlock):
        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        record = deepcopy(record)
        target = digest(record)
        activation = None
        pinned = graph_pin()

        def release_check(_event):
            document = self.public_graph()
            require(digest(document) == pinned == graph_pin())
            require(resolve(document, self.scope)[role]["principal"] == self.principal())
            return role == "operator" or self._holder(role, pinned) == activation

        def sign(db, actor):
            nonlocal activation
            require(
                record["scope"] == self.scope
                and record["kind"] == KINDS[role]
                and reviewed_digest == target
            )
            document = self.public_graph()
            require(digest(document) == pinned == graph_pin())
            roles = resolve(document, self.scope)
            who = roles[role]
            if role != "operator":
                activation = self._holder(role, pinned)
            require(who["principal"] == self.principal())
            if role == "operator":
                require(record["ref"]["enrollment"] == digest(document))
            (sealed,) = db.execute(
                "SELECT encrypted FROM keys WHERE scope=? AND role=?", (self.scope, role)
            ).fetchone()
            password = unlock()
            require(type(password) is bytes and len(password) >= 20)
            key = load_pem_private_key(sealed, password)
            require(
                self.stopped() is False
                and self._actor(role) == actor
                and self.principal() == who["principal"]
                and digest(document) == graph_pin()
            )
            if role != "operator":
                require(self._holder(role, pinned) == activation)
            event = delta_events.envelope(record, signer=who["principal"], private_key=key)
            require(digest(verify(event, **who)) == target and digest(document) == graph_pin())
            return event

        return self._access(role, "sign", target, sign, release_check)

    def audit(self):
        with self._db() as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM audit WHERE scope=? ORDER BY seq", (self.scope,)
                )
            ]


def main():
    import argparse
    import getpass
    import json
    import warnings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("scope")
    parser.add_argument("--witness", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("initialize", "graph", "audit", "verify-audit"):
        sub.add_parser(action)
    create = sub.add_parser("enroll")
    create.add_argument("role", choices=KINDS)
    create.add_argument("principal")
    args = parser.parse_args()

    def stopped():
        return any(os.path.lexists(args.directory / name) for name in ("STOP", "PAUSE"))

    require(not stopped() or args.action in ("audit", "graph", "verify-audit"))
    from .vault_witness import Witness

    if args.action in ("initialize", "enroll", "verify-audit") and args.witness is None:
        parser.error("a separate --witness directory is required")
    if args.action == "initialize":
        require(
            not os.path.lexists(args.directory / "roles.sqlite")
            and not args.witness.is_relative_to(args.directory)
            and not args.directory.is_relative_to(args.witness)
        )
    witness = (
        Witness(args.witness, args.scope, create=args.action == "initialize")
        if args.witness
        else None
    )
    vault = Vault(
        args.directory,
        scope=args.scope,
        principal=lambda: args.principal,
        stopped=stopped,
        witness=witness,
        create=args.action == "initialize",
    )
    if args.action == "initialize":
        return
    if args.action == "verify-audit":
        print(json.dumps(dict(scope=args.scope, checksum=vault.reconcile())))
        return
    if args.action == "enroll":

        def unlock():
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("New role passphrase: ").encode()
                require(password == getpass.getpass("Confirm role passphrase: ").encode())
                return password

        result = vault.enroll(args.role, unlock)
    elif args.action == "graph":
        document = vault.public_graph()
        result = dict(graph=document, digest=digest(document))
    else:
        result = vault.audit()
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
