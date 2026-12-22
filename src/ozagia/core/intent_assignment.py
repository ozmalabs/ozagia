"""Opt-in, bounded local assignment ledger.

This is deliberately an owner boundary, not a dispatcher. A host must provide
current authority/evidence and an authorized local executor; unknown facts block.
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from ozagia.core.intent_routing import CatalogSnapshot, resolve_shadow


@dataclass(frozen=True)
class Authority:
    principal: str | None
    task_id: str | None
    policy_revision: str | None
    allowed: bool | None
    local_only: bool | None
    opt_in: bool | None
    revoked: bool | None = False


@dataclass(frozen=True)
class AssignmentResult:
    status: str
    assignment_id: str | None = None
    receipt: dict | None = None
    reason: str = ""


class LocalAssignmentOwner:
    """SQLite-backed reservation/receipt owner, accepting only local read work."""

    def __init__(self, path: str | Path, driver: Callable[[str, str], dict], *, clock=time.time):
        self.path, self.driver, self.clock = Path(path), driver, clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS assignments (id TEXT PRIMARY KEY, task TEXT NOT NULL, state TEXT NOT NULL, reserved REAL NOT NULL, expires REAL NOT NULL, receipt TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, policy_revision TEXT NOT NULL, amount TEXT NOT NULL, state TEXT NOT NULL)")
            columns = {row[1]: row[2] for row in db.execute("PRAGMA table_info(budget_reservations)")}
            if columns.get("amount", "").upper() != "TEXT":
                db.execute("ALTER TABLE budget_reservations RENAME TO budget_reservations_legacy")
                db.execute("CREATE TABLE budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, policy_revision TEXT NOT NULL, amount TEXT NOT NULL, state TEXT NOT NULL)")
                db.execute("INSERT INTO budget_reservations SELECT id, principal, policy_revision, CAST(amount AS TEXT), state FROM budget_reservations_legacy")
                db.execute("DROP TABLE budget_reservations_legacy")

    def _db(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def assign(self, *, authority: Authority | None, task: str, policy, catalog: CatalogSnapshot | None,
               capability: str, max_cost: float, ttl: float, enabled: bool = False) -> AssignmentResult:
        if not enabled:
            return AssignmentResult("blocked", reason="assignment is not opted in")
        if (authority is None or not authority.principal or not authority.task_id or not authority.policy_revision
                or authority.allowed is not True or authority.local_only is not True
                or authority.opt_in is not True or authority.revoked is not False):
            return AssignmentResult("blocked", reason="current authority or local-only evidence unavailable")
        if (task != "question" or type(max_cost) not in (int, float) or not math.isfinite(max_cost)
                or max_cost < 0 or ttl <= 0 or not math.isfinite(ttl)):
            return AssignmentResult("blocked", reason="only bounded read-only questions with a finite cost bound are supported")
        route = resolve_shadow(task=task, policy=policy, catalog=catalog, required_capability=capability)
        if route.route != "inference_candidate" or not route.deployment or catalog is None:
            return AssignmentResult("blocked", reason=route.reason)
        dep = next((d for d in catalog.deployments if d.id == route.deployment), None)
        if dep is None or dep.local is not True or dep.available is not True:
            return AssignmentResult("blocked", reason="selected route lacks verified local availability")
        if (type(dep.max_cost) not in (int, float) or not math.isfinite(dep.max_cost)
                or dep.max_cost < 0 or dep.max_cost > max_cost):
            return AssignmentResult("blocked", reason="deployment cost is unknown or exceeds caller max_cost")
        cap = policy.get("budget_cap")
        if cap is not None and (cap.kind != "mandatory" or type(cap.value) not in (int, float)
                                or not math.isfinite(cap.value) or cap.value < 0):
            return AssignmentResult("blocked", reason="effective budget cap is not a valid mandatory ceiling")
        try:
            amount = Decimal(str(dep.max_cost))
            cap_amount = Decimal(str(cap.value)) if cap is not None else None
        except InvalidOperation:
            return AssignmentResult("blocked", reason="invalid decimal budget amount")
        ident, now = uuid.uuid4().hex, self.clock()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if cap is not None:
                rows = db.execute("SELECT amount FROM budget_reservations WHERE principal=? AND policy_revision=? AND state IN ('reserved','unknown','completed')",
                                   (authority.principal, authority.policy_revision)).fetchall()
                spent = sum((Decimal(row[0]) for row in rows), Decimal(0))
                if spent + amount > cap_amount:
                    return AssignmentResult("blocked", reason="shared aggregate budget cap exhausted")
            db.execute("INSERT INTO assignments VALUES (?, ?, 'reserved', ?, ?, NULL)",
                       (ident, authority.task_id, now, now + min(ttl, 300)))
            db.execute("INSERT INTO budget_reservations VALUES (?, ?, ?, ?, 'reserved')",
                       (ident, authority.principal, authority.policy_revision, str(amount)))
        # Reservation is durable before the effect. A crash/lost acknowledgement
        # remains unknown and is never replayed automatically.
        try:
            output = self.driver(route.deployment, authority.task_id)
        except BaseException:
            with self._db() as db:
                db.execute("UPDATE assignments SET state='unknown' WHERE id=?", (ident,))
                db.execute("UPDATE budget_reservations SET state='unknown' WHERE id=?", (ident,))
            return AssignmentResult("unknown", ident, reason="dispatch outcome unknown; reconcile, do not retry")
        if not isinstance(output, dict) or output.get("read_only") is not True:
            with self._db() as db:
                db.execute("UPDATE assignments SET state='unknown' WHERE id=?", (ident,))
                db.execute("UPDATE budget_reservations SET state='unknown' WHERE id=?", (ident,))
            return AssignmentResult("unknown", ident, reason="driver did not prove read-only completion")
        receipt = {"assignment_id": ident, "task_id": authority.task_id, "principal": authority.principal,
                   "policy_revision": authority.policy_revision, "deployment": route.deployment,
                   "catalog_revision": route.catalog_revision, "completed_at": self.clock(),
                   "evidence": output.get("evidence"), "outcome": output.get("outcome")}
        encoded = json.dumps(receipt, sort_keys=True)
        with self._db() as db:
            cur = db.execute("UPDATE assignments SET state='completed', receipt=? WHERE id=? AND state='reserved'", (encoded, ident))
            if cur.rowcount == 1:
                db.execute("UPDATE budget_reservations SET state='completed' WHERE id=? AND state='reserved'", (ident,))
            else:
                return AssignmentResult("unknown", ident, reason="assignment was revoked while dispatch was in flight; spend remains reserved")
        return AssignmentResult("completed", ident, receipt)

    def revoke(self, assignment_id: str) -> bool:
        with self._db() as db:
            cur = db.execute("UPDATE assignments SET state='revoked' WHERE id=? AND state='reserved'", (assignment_id,))
            return cur.rowcount == 1

    def recover(self) -> list[dict]:
        """Expose persisted receipts and unresolved reservations; never redispatch."""
        with self._db() as db:
            rows = db.execute("SELECT id, task, state, reserved, expires, receipt FROM assignments ORDER BY reserved").fetchall()
        return [{"id": r[0], "task": r[1], "state": r[2], "reserved": r[3], "expires": r[4],
                 "receipt": json.loads(r[5]) if r[5] else None} for r in rows]
