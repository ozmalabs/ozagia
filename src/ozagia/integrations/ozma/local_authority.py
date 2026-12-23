"""Host-only, delegated inventory issuance and local review leases."""

from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from ozagia.core import inventory_attestation as inventory
from ozagia.core.work_generation import digest
from ._authority_sdk import delta_events
from ._authority_sdk.delta_lease import Leases
from ._authority_sdk.delta_ledger import Ledger

DELEGATION = "org.ozagia.local-delegation/2"
OPERATIONS = frozenset({"inspect", "verify", "propose"})


def require(ok):
    if not ok:
        raise PermissionError("local authority check failed")


def public(key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    require(type(key) is str and re.fullmatch("[0-9a-f]{64}", key))
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))


def verify(event, principal, key):
    from cryptography.exceptions import InvalidSignature

    try:
        return delta_events.verify_event(event, keys={principal: public(key)})
    except (InvalidSignature, ValueError, TypeError, KeyError) as exc:
        raise PermissionError("invalid authority envelope") from exc


def label(value):
    return type(value) is str and re.fullmatch("[a-z0-9_.:-]{1,128}", value)


def identity():
    """Create one service key in memory. The custodian retains the private object."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    return key, key.public_key().public_bytes_raw().hex()


def portfolio_callbacks(root, runtime):
    """Use the deployed inventory exporter and both watcher markers on every reliance."""
    from ozagia.inventory_review_cli import export
    from ozagia.core.review_portfolio import current_portfolio

    root = Path(root)
    runtime = Path(runtime)
    state = root / "ozagia-rounds"
    require(
        root.resolve(strict=True) == root
        and state.resolve(strict=True) == state
        and state.is_dir()
        and runtime.resolve(strict=True) == runtime
        and runtime == root / "ozagia-round-runtime"
    )

    def stopped():
        if not state.is_dir() or state.resolve() != state:
            return True
        for name in ("STOP", "PAUSE"):
            try:
                (state / name).lstat()
            except FileNotFoundError:
                continue
            return True
        return False

    def current():
        require(not stopped())
        folder = current_portfolio(root)
        result = export(state, folder / "graph.json", runtime)
        require(current_portfolio(root) == folder and not stopped())
        return result

    return current, stopped


class LocalAuthority:
    """Construct only inside a trusted host. All callbacks are host capabilities."""

    def __init__(
        self,
        directory,
        *,
        issuer,
        root_key,
        scope,
        checkpoint,
        enrollment,
        export,
        principal,
        stopped,
        holder=None,
        clock=time.time_ns,
    ):
        directory = Path(directory)
        require(
            directory.resolve(strict=True) == directory
            and directory.is_dir()
            and directory.stat().st_uid == os.geteuid()
            and not directory.stat().st_mode & 0o077
        )
        require(label(issuer) and label(scope))
        public(root_key)
        self.root_key, self.issuer, self.scope = root_key, issuer, scope
        self.checkpoint, self.export, self.principal, self.stopped = (
            checkpoint,
            export,
            principal,
            stopped,
        )
        self.clock = clock
        self.enrollment = enrollment
        self.holder = holder
        self.path = directory / "authority.sqlite"
        for path in (self.path, directory / "leases.sqlite"):
            if os.path.lexists(path):
                require(
                    path.resolve() == path
                    and path.is_file()
                    and path.stat().st_nlink == 1
                    and path.stat().st_uid == os.geteuid()
                )
        self.leases = Leases(directory / "leases.sqlite", clock=clock)
        self.ledger = Ledger(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS delegation(scope TEXT PRIMARY KEY, epoch INTEGER,
                    point TEXT, envelope TEXT, last_ns INTEGER);
                CREATE TABLE IF NOT EXISTS decisions(point TEXT, role TEXT, evidence TEXT,
                    event TEXT, PRIMARY KEY(point,role));
                CREATE TABLE IF NOT EXISTS outbox(seq INTEGER PRIMARY KEY, scope TEXT,
                    point TEXT, kind TEXT, payload TEXT, UNIQUE(scope,point,kind));
                CREATE TABLE IF NOT EXISTS inspected(point TEXT PRIMARY KEY, proof TEXT);
                CREATE TABLE IF NOT EXISTS withdrawn(point TEXT PRIMARY KEY, reason TEXT);
                CREATE TABLE IF NOT EXISTS lease_binding(scope TEXT PRIMARY KEY, fence INTEGER,
                    point TEXT, operation TEXT, expires_ns INTEGER);
                CREATE TABLE IF NOT EXISTS receipts(scope TEXT, consumer TEXT, seq INTEGER,
                    PRIMARY KEY(scope,consumer));
                CREATE TABLE IF NOT EXISTS role_fences(scope TEXT PRIMARY KEY, fence INTEGER, assumption TEXT);
                CREATE TABLE IF NOT EXISTS local_reviews(scope TEXT, request TEXT,
                    binding TEXT NOT NULL, fence INTEGER NOT NULL, outcome TEXT,
                    PRIMARY KEY(scope, request));
            """)

    def _validate(self, event):
        row = verify(event, self.issuer, self.root_key)
        require(row["scope"] == self.scope and row["kind"] == DELEGATION and not row["parents"])
        grant = row["ref"]
        require(
            set(grant)
            == {
                "policy",
                "project",
                "resource",
                "operations",
                "ttl",
                "binding",
                "why",
                "enrollment",
            }
            and type(grant["enrollment"]) is str
            and re.fullmatch("[0-9a-f]{64}", grant["enrollment"])
        )
        policy = grant["policy"]
        require(
            set(policy)
            == {
                "scope",
                "epoch",
                "writer",
                "designation",
                "review",
                "valid_from",
                "expires_at",
                "revoked",
            }
            and policy["scope"] == self.scope
            and label(grant["project"])
            and label(grant["resource"])
            and type(grant["why"]) is str
            and grant["why"].strip()
            and type(grant["ttl"]) is int
            and 1 <= grant["ttl"] <= 300
            and type(grant["operations"]) is list
            and grant["operations"]
            and set(grant["operations"]) <= OPERATIONS
            and type(policy["epoch"]) is int
            and policy["epoch"] > 0
            and type(policy["revoked"]) is list
            and all(re.fullmatch("[a-f0-9]{64}", p) for p in policy["revoked"])
        )
        principals = [self.issuer, policy["writer"]]
        keys = [self.root_key]
        for role in inventory.ROLES:
            item = policy[role]
            require(set(item) == {"principal", "key"})
            public(item["key"])
            keys.append(item["key"])
            principals.append(item["principal"])
        require(
            all(label(p) for p in principals) and len(set(principals)) == 4 and len(set(keys)) == 3
        )
        return row

    def _check_enrollment(self, grant):
        from . import authority_custody as custody

        roles = deepcopy(self.enrollment())
        if type(roles) is dict and set(roles) == {"nodes", "edges"}:
            from .role_vault import resolve

            require(digest(roles) == grant["enrollment"])
            current = resolve(roles, self.scope)
            policy = grant["policy"]
            require(
                current["operator"] == dict(principal=self.issuer, key=self.root_key)
                and current["writer"]["principal"] == policy["writer"]
                and all(current[role] == policy[role] for role in inventory.ROLES)
            )
            return
        require(
            type(roles) is dict
            and set(roles) == set(custody.ROLES)
            and digest(roles) == grant["enrollment"]
        )
        accounts = {role: item["uid"] for role, item in roles.items()}
        principals = {role: item["principal"] for role, item in roles.items()}
        records = [
            dict(role=role, uid=item["uid"], key=item["key"]) for role, item in roles.items()
        ]
        checked = custody.enrollment(accounts, principals, records, operator_key=self.root_key)[
            "roles"
        ]
        policy = grant["policy"]
        require(
            digest(checked) == digest(roles)
            and principals["operator"] == self.issuer
            and principals["writer"] == policy["writer"]
            and all(
                policy[role] == dict(principal=principals[role], key=roles[role]["key"])
                for role in inventory.ROLES
            )
        )

    def _assumption(self, role, grant):
        registry = self.enrollment()
        require(digest(registry) == grant["enrollment"])
        if "nodes" not in registry:
            return None
        require(callable(self.holder))
        receipt = self.holder(role, grant["enrollment"])
        require(type(receipt) is str and re.fullmatch("[a-f0-9]{64}", receipt))
        return receipt

    def _current(self, db, event=None):
        saved = db.execute(
            "SELECT epoch,point,envelope,last_ns FROM delegation WHERE scope=?", (self.scope,)
        ).fetchone()
        if event is None:
            require(saved is not None)
            event = json.loads(saved[2])
        row = self._validate(event)
        grant = row["ref"]
        policy = grant["policy"]
        epoch = policy["epoch"]
        if saved:
            require(epoch > saved[0] or (epoch == saved[0] and row["point"] == saved[1]))
        require(digest(inventory.subject(self.export())) == digest(grant["binding"]))
        checkpoint = self.checkpoint()
        self._check_enrollment(grant)
        require(
            type(checkpoint) is tuple
            and len(checkpoint) == 2
            and type(checkpoint[0]) is int
            and checkpoint == (epoch, row["point"])
            and self.stopped() is False
        )
        require(not db.execute("SELECT 1 FROM withdrawn WHERE point=?", (row["point"],)).fetchone())
        now = self.clock()
        require(
            type(now) is int
            and (not saved or now >= saved[3])
            and type(policy["valid_from"]) is int
            and type(policy["expires_at"]) is int
            and 0 <= policy["valid_from"] <= now // 10**9 < policy["expires_at"]
        )
        db.execute(
            "INSERT OR REPLACE INTO delegation VALUES(?,?,?,?,?)",
            (self.scope, epoch, row["point"], json.dumps(event), now),
        )
        return row, now

    def _notify(self, db, point, kind, data):
        db.execute(
            "INSERT OR IGNORE INTO outbox(scope,point,kind,payload) VALUES(?,?,?,?)",
            (self.scope, point, kind, json.dumps(data, sort_keys=True)),
        )

    def check_delegation(self, record):
        """Check the exact installed record, withdrawal and current host inputs."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current, now = self._current(db)
            require(digest(current) == digest(record))
            return now

    def install(self, event):
        """Persist a separately signed grant only at the current host checkpoint."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row, _ = self._current(db, deepcopy(event))
            point = Ledger._insert(db, self.scope, DELEGATION, row["ref"], [])
            require(point == row["point"])
            self._notify(db, point, "designation_required", dict(binding=row["ref"]["binding"]))
            return point

    def decide(self, role, *, point, evidence, assess, signer=None, detached=None):
        """Issue one explicit role decision; adverse assessments never produce a signature."""
        require((signer is None) != (detached is None))
        require(
            role in inventory.ROLES
            and type(evidence) is str
            and re.fullmatch("[a-f0-9]{64}", evidence)
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row, now = self._current(db)
            require(point == row["point"])
            grant = row["ref"]
            policy = grant["policy"]
            who = policy[role]
            require(self.principal() == who["principal"])
            assumption = self._assumption(role, grant)
            require(assumption is None or detached is not None)
            previous = {
                k: (e, json.loads(v))
                for k, e, v in db.execute(
                    "SELECT role,evidence,event FROM decisions WHERE point=?", (point,)
                )
            }
            parents = []
            expiry = policy["expires_at"]
            if role == "review":
                require("designation" in previous and evidence != previous["designation"][0])
                parent = verify(previous["designation"][1], **policy["designation"])
                parents = [parent["point"]]
                expiry = parent["ref"]["expires_at"]
                require(parent["point"] not in policy["revoked"] and now // 10**9 < expiry)
            if role in previous:
                old, event = previous[role]
                require(old == evidence)
                record = verify(event, **who)
                require(
                    record["point"] not in policy["revoked"]
                    and now // 10**9 < record["ref"]["expires_at"]
                )
                return event
            decision = "designate" if role == "designation" else "accept_inventory"
            verdict = assess(deepcopy(grant), evidence, deepcopy(previous.get("designation")))
            require(assumption == self._assumption(role, grant))
            require(self.principal() == who["principal"])
            if verdict in ("reject", "uncertain"):
                self._withdraw(db, point, role, verdict, evidence)
                db.commit()
                raise PermissionError("inventory decision withheld; new delegation required")
            require(verdict == decision)
            _, now = self._current(db)
            ref = dict(
                grant["binding"],
                writer=policy["writer"],
                epoch=policy["epoch"],
                issued_at=now // 10**9,
                expires_at=expiry,
                decision=decision,
            )
            kind = "org.ozagia.inventory-" + role + "/1"
            key = Ledger._insert(db, self.scope, kind, ref, parents)
            require(key not in policy["revoked"])
            record = dict(point=key, scope=self.scope, kind=kind, ref=ref, parents=parents)
            if detached is None:
                event = delta_events.envelope(record, signer=who["principal"], private_key=signer)
            else:
                # Never hold the authority transaction across a custodian round trip.
                # The speculative ledger insertion is rolled back before handing off.
                db.rollback()
                request = dict(role=role, delegation=point, evidence=evidence, record=record)
                event = deepcopy(detached(deepcopy(request)))
                require(digest(verify(event, **who)) == digest(record))
                db.execute("BEGIN IMMEDIATE")
                current, returned = self._current(db)
                require(assumption == self._assumption(role, grant))
                require(
                    current["point"] == point
                    and self.principal() == who["principal"]
                    and now <= returned < min(expiry * 10**9, now + grant["ttl"] * 10**9)
                )
                existing = db.execute(
                    "SELECT evidence,event FROM decisions WHERE point=? AND role=?", (point, role)
                ).fetchone()
                if existing:
                    require(
                        existing[0] == evidence and digest(json.loads(existing[1])) == digest(event)
                    )
                    return event
                require(Ledger._insert(db, self.scope, kind, ref, parents) == key)
            require(digest(verify(event, **who)) == digest(record))
            current, end = self._current(db)
            require(assumption == self._assumption(role, grant))
            require(
                current["point"] == point
                and self.principal() == who["principal"]
                and (detached is None or now <= end < now + grant["ttl"] * 10**9)
                and end // 10**9 < expiry
            )
            db.execute(
                "INSERT INTO decisions VALUES(?,?,?,?)", (point, role, evidence, json.dumps(event))
            )
            self._notify(
                db,
                point,
                "review_required" if not parents else "inspection_required",
                dict(event=key, evidence=evidence),
            )
            return event

    def _withdraw(self, db, point, role, reason, evidence):
        require(type(evidence) is str and re.fullmatch("[a-f0-9]{64}", evidence))
        db.execute("INSERT INTO withdrawn VALUES(?,?)", (point, reason))
        self._notify(db, point, "withdrawn", dict(role=role, reason=reason, evidence=evidence))

    def withdraw(self, point, evidence):
        """Either authenticated decision custodian can stop future use, even under PAUSE."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            stored = db.execute(
                "SELECT envelope FROM delegation WHERE scope=? AND point=?", (self.scope, point)
            ).fetchone()
            require(stored is not None)
            row = self._validate(json.loads(stored[0]))
            require(row["point"] == point)
            actor = self.principal()
            policy = row["ref"]["policy"]
            require(actor in (policy["designation"]["principal"], policy["review"]["principal"]))
            if not db.execute("SELECT 1 FROM withdrawn WHERE point=?", (point,)).fetchone():
                self._withdraw(db, point, actor, "revoked", evidence)

    def on_wake(self, repo):
        """Consume only a current, unacknowledged inspection request on startup or wake."""
        with closing(sqlite3.connect(self.path)) as db:
            pending = db.execute(
                """SELECT d.point FROM delegation d JOIN outbox o
                   ON o.scope=d.scope AND o.point=d.point AND o.kind='inspection_required'
                   WHERE d.scope=? AND NOT EXISTS
                   (SELECT 1 FROM inspected i WHERE i.point=d.point)
                   AND NOT EXISTS (SELECT 1 FROM withdrawn w WHERE w.point=d.point)""",
                (self.scope,),
            ).fetchone()
        if pending:
            return self._inspect(pending[0], repo, pending_only=True)

    def inspect(self, point, repo):
        """Reconcile the pair through the independent pinned SDK verifier before leasing."""
        return self._inspect(point, repo, pending_only=False)

    def _inspect(self, point, repo, *, pending_only):
        actor = self.principal()

        def inputs(db):
            row, now = self._current(db)
            require(row["point"] == point)
            policy = row["ref"]["policy"]
            require(
                actor == self.principal()
                and actor in (policy["review"]["principal"], policy["writer"])
            )
            events = {
                k: json.loads(v)
                for k, v in db.execute("SELECT role,event FROM decisions WHERE point=?", (point,))
            }
            role = "review" if actor == policy["review"]["principal"] else "writer"
            claim = self._assumption(role, row["ref"])
            require(claim is None or role == "review")
            return row["ref"], events, now, claim

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            grant, events, start, claim = inputs(db)
        # A custodian must be able to withdraw while sandbox verification runs.
        result = inventory.inspect(
            self.export(), grant["policy"], events, repo, lambda: self.clock() // 10**9
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current, latest, end, latest_claim = inputs(db)
            require(
                claim == latest_claim
                and digest(current) == digest(grant)
                and digest(latest) == digest(events)
                and digest(result["binding"]) == digest(grant["binding"])
                and start // 10**9 <= result["evaluated_at"] <= end // 10**9 < result["expires_at"]
            )
            if (
                pending_only
                and db.execute("SELECT 1 FROM inspected WHERE point=?", (point,)).fetchone()
            ):
                return None
            db.execute("INSERT OR REPLACE INTO inspected VALUES(?,?)", (point, digest(events)))
            self._notify(db, point, "inspection_matched", dict(points=result["points"]))
            return result

    def notifications(self, after=0):
        """Durable ordered hints. Consumers persist their cursor only after reconciliation."""
        require(type(after) is int and after >= 0)
        with closing(sqlite3.connect(self.path)) as db:
            return [
                dict(seq=i, point=p, kind=k, data=json.loads(v), dispatch_authorized=False)
                for i, p, k, v in db.execute(
                    "SELECT seq,point,kind,payload FROM outbox WHERE scope=? AND seq>? ORDER BY seq LIMIT 100",
                    (self.scope, after),
                )
            ]

    def deliver(self, consumer, notify):
        """Drain on host wake. A lost acknowledgment redelivers the same idempotency key."""
        require(label(consumer) and self.principal() == consumer)
        with closing(sqlite3.connect(self.path)) as db:
            cursor = db.execute(
                "SELECT seq FROM receipts WHERE scope=? AND consumer=?", (self.scope, consumer)
            ).fetchone()
            after = cursor[0] if cursor else 0
            for event in self.notifications(after):
                require(self.stopped() is False and self.principal() == consumer)
                token = digest([self.scope, consumer, event])
                # Never hold a write lock while another principal evaluates the request.
                if notify(token, event.copy()) != token:
                    break
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(
                        "INSERT OR IGNORE INTO receipts VALUES(?,?,0)", (self.scope, consumer)
                    )
                    changed = db.execute(
                        "UPDATE receipts SET seq=? WHERE scope=? AND consumer=? AND seq=?",
                        (event["seq"], self.scope, consumer, after),
                    ).rowcount
                    require(changed == 1)
                after = event["seq"]
            return after

    def _access(self, db, point, operation):
        row, now = self._current(db)
        grant = row["ref"]
        policy = grant["policy"]
        require(
            row["point"] == point
            and operation in grant["operations"]
            and self.principal() == policy["writer"]
        )
        events = {
            k: json.loads(v)
            for k, v in db.execute("SELECT role,event FROM decisions WHERE point=?", (point,))
        }
        require(set(events) == set(inventory.ROLES))
        require(
            db.execute("SELECT proof FROM inspected WHERE point=?", (point,)).fetchone()
            == (digest(events),)
        )
        parents = []
        for role in inventory.ROLES:
            record = verify(events[role], **policy[role])
            ref = record["ref"]
            expected = dict(
                grant["binding"],
                epoch=policy["epoch"],
                writer=policy["writer"],
                issued_at=ref["issued_at"],
                expires_at=policy["expires_at"],
                decision="accept_inventory" if parents else "designate",
            )
            require(
                record["scope"] == self.scope
                and record["parents"] == parents
                and record["kind"] == "org.ozagia.inventory-" + role + "/1"
                and digest(ref) == digest(expected)
                and policy["valid_from"] <= ref["issued_at"] <= now // 10**9
                and record["point"] not in policy["revoked"]
            )
            parents.append(record["point"])
        scope = digest([self.scope, grant["project"], grant["resource"]])
        return (
            scope,
            policy["writer"],
            grant["ttl"] * 10**9,
            policy["expires_at"] * 10**9,
            self._assumption("writer", grant),
        )

    def acquire(self, point, operation):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            scope, owner, ttl, deadline, assumption = self._access(db, point, operation)
        lease = self.leases.acquire(scope, owner, min(ttl, deadline - self.clock()))
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "INSERT INTO lease_binding VALUES(?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET fence=excluded.fence,point=excluded.point,operation=excluded.operation,expires_ns=excluded.expires_ns WHERE excluded.fence>lease_binding.fence",
                    (scope, lease.fence, point, operation, lease.expires_ns),
                )
                db.execute(
                    "INSERT INTO role_fences VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET fence=excluded.fence,assumption=excluded.assumption WHERE excluded.fence>role_fences.fence",
                    (scope, lease.fence, assumption),
                )
            self.fenced(lease, point, operation, lambda _: None)
        except BaseException:
            self.leases.release(lease)
            raise
        return lease

    def _sdk_completion(self, db, point, binding):
        event = db.execute(
            "SELECT payload FROM outbox WHERE scope=? AND point=? AND kind='sdk_inventory_completed'",
            (self.scope, point),
        ).fetchone()
        if event is None:
            return None
        try:
            subject = json.loads(event[0])["subject"]
        except (TypeError, ValueError, KeyError) as exc:
            raise PermissionError("invalid SDK completion") from exc
        require(type(subject) is str and re.fullmatch("[0-9a-f]{64}", subject))
        request = "sdk.inventory." + digest(point)
        result = digest(
            dict(
                subject=subject,
                binding=binding,
                point=point,
                scope="SDK writer inventory only",
                approval=None,
                acceptance=None,
                dispatch_authorized=False,
                live_handover=False,
            )
        )
        payload = dict(subject=subject, result=result, request=request)
        require(event[0] == json.dumps(payload, sort_keys=True))
        require(
            db.execute(
                "SELECT outcome FROM local_reviews WHERE scope=? AND request=?",
                (self.scope, request),
            ).fetchone()
            == (result,)
        )
        return payload

    def pending_sdk_inventory(self, expected):
        """Look up only the current inspection notification. Never consume other scopes."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute(
                """SELECT d.point FROM delegation d JOIN inspected i ON i.point=d.point
                JOIN outbox o ON o.scope=d.scope AND o.point=d.point AND o.kind='inspection_matched'
                WHERE d.scope=? AND NOT EXISTS (SELECT 1 FROM withdrawn WHERE point=d.point)
                """,
                (self.scope,),
            ).fetchone()
            if not pending:
                return None
            row, _ = self._current(db)
            grant = row["ref"]
            if (grant["project"], grant["resource"]) != (
                "sdk",
                "inventory",
            ) or "inspect" not in grant["operations"]:
                return None
            require(
                row["point"] == pending[0]
                and self.principal() == grant["policy"]["writer"]
                and expected is not None
                and expected == self._assumption("writer", grant)
            )
            if self._sdk_completion(db, pending[0], grant["binding"]) is None:
                return pending[0]
            return None

    def sdk_inventory(self, point):
        """Resolve only the installed SDK inventory inspection, never a caller's grant."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row, _ = self._current(db)
            grant = row["ref"]
            require(
                row["point"] == point
                and grant["project"] == "sdk"
                and grant["resource"] == "inventory"
                and "inspect" in grant["operations"]
                and self.principal() == grant["policy"]["writer"]
            )
            return grant["binding"]

    def review_once(
        self, lease, point, operation, callback, *, request_id, subject, expected, sdk_result=None
    ):
        """Persist intent before local work. A missing outcome never retries a callback."""
        require(
            label(request_id) and type(subject) is str and re.fullmatch("[a-f0-9]{64}", subject)
        )
        binding = digest([point, operation, subject, expected])

        def completed(db, result):
            if sdk_result is None:
                return result
            require(
                result == sdk_result
                and operation == "inspect"
                and request_id == "sdk.inventory." + digest(point)
                and lease.scope == digest([self.scope, "sdk", "inventory"])
            )
            changed = db.total_changes
            self._notify(
                db,
                point,
                "sdk_inventory_completed",
                dict(subject=subject, result=result, request=request_id),
            )
            published = db.total_changes > changed
            record, _ = self._current(db)
            require(
                record["point"] == point
                and self._sdk_completion(db, point, record["ref"]["binding"])
                == dict(subject=subject, result=result, request=request_id)
            )
            return result, published

        def reserve(db, fence, assumption):
            require(expected is not None and expected == assumption)
            row = db.execute(
                "SELECT binding,outcome FROM local_reviews WHERE scope=? AND request=?",
                (self.scope, request_id),
            ).fetchone()
            if row:
                require(row[0] == binding)
                if row[1] is None:
                    raise RuntimeError("interrupted local review requires reconciliation")
                require(re.fullmatch("[a-f0-9]{64}", row[1]))
                return completed(db, row[1])
            if sdk_result is not None:
                require(
                    db.execute(
                        "SELECT 1 FROM outbox WHERE scope=? AND point=? AND kind='sdk_inventory_completed'",
                        (self.scope, point),
                    ).fetchone()
                    is None
                )
            db.execute(
                "INSERT INTO local_reviews VALUES(?,?,?,?,NULL)",
                (self.scope, request_id, binding, fence),
            )
            return None

        # Keep the intent durable independently of the guarded callback transaction.
        previous = self._guarded(lease, point, operation, reserve)
        if previous is not None:
            return previous
        result = self.fenced(lease, point, operation, callback)
        require(type(result) is str and re.fullmatch("[a-f0-9]{64}", result))

        def finish(db, fence, assumption):
            require(assumption == expected)
            require(
                db.execute(
                    "UPDATE local_reviews SET outcome=? WHERE scope=? AND request=? AND binding=? AND fence=? AND outcome IS NULL",
                    (result, self.scope, request_id, binding, fence),
                ).rowcount
                == 1
            )
            return completed(db, result)

        return self._guarded(lease, point, operation, finish)

    def fenced(self, lease, point, operation, callback):
        """Only short host-selected local review operations; no external effects."""
        return self._guarded(lease, point, operation, lambda db, fence, assumption: callback(fence))

    def _guarded(self, lease, point, operation, callback):

        def guarded(fence):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                scope, owner, _, deadline, assumption = self._access(db, point, operation)
                require(
                    db.execute(
                        "SELECT fence,assumption FROM role_fences WHERE scope=?", (scope,)
                    ).fetchone()
                    == (fence, assumption)
                )
                require(
                    db.execute(
                        "SELECT fence,point,operation,expires_ns FROM lease_binding WHERE scope=?",
                        (scope,),
                    ).fetchone()
                    == (fence, point, operation, lease.expires_ns)
                )
                epoch, pinned, last, envelope = db.execute(
                    "SELECT epoch,point,last_ns,envelope FROM delegation WHERE scope=?",
                    (self.scope,),
                ).fetchone()
                require(
                    (lease.scope, lease.owner) == (scope, owner)
                    and self.checkpoint() == (epoch, pinned)
                    and self.principal() == owner
                    and self.stopped() is False
                )
                grant = json.loads(envelope)["record"]["ref"]
                self._check_enrollment(grant)
                require(assumption == self._assumption("writer", grant))
                require(last <= self.clock() < min(lease.expires_ns, deadline))
                return callback(db, fence, assumption)

        return self.leases.fenced(lease, guarded)

    def release(self, lease):
        require(self.principal() == lease.owner)
        self.leases.release(lease)
