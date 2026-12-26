"""Opt-in, bounded local assignment ledger.

This is deliberately an owner boundary, not a dispatcher. A host must provide
current authority/evidence and an authorized local executor; unknown facts block.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal, DecimalException, Inexact, InvalidOperation, localcontext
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


def _staged(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='budget_reservations_legacy' COLLATE NOCASE").fetchone()


def _stored_amount(raw):
    if not isinstance(raw, str) or not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', raw):
        raise ValueError('Malformed budget amount')
    value = Decimal(raw)
    if not value.is_finite() or value < 0:
        raise ValueError('Invalid budget amount')
    return value


class LocalAssignmentOwner:
    """SQLite-backed reservation/receipt owner, accepting only local read work."""

    def __init__(self, path: str | Path, driver: Callable[[str, str], dict], *, clock=time.time):
        self.path, self.driver, self.clock = Path(path), driver, clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _staged(db):
                raise RuntimeError("Interrupted budget migration requires manual reconciliation")
            db.execute("CREATE TABLE IF NOT EXISTS assignments (id TEXT PRIMARY KEY, task TEXT NOT NULL, state TEXT NOT NULL, reserved REAL NOT NULL, expires REAL NOT NULL, receipt TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, policy_revision TEXT NOT NULL, amount TEXT NOT NULL, state TEXT NOT NULL)")
            columns = {row[1]: row[2] for row in db.execute("PRAGMA table_info(budget_reservations)")}
            if columns.get("amount", "").upper() != "TEXT":
                def decimal_text(value):
                    if not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0:
                        raise ValueError("Invalid legacy budget amount")
                    return str(value)

                db.create_function("decimal_text", 1, decimal_text)
                db.execute("ALTER TABLE budget_reservations RENAME TO budget_reservations_legacy")
                db.execute("CREATE TABLE budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, policy_revision TEXT NOT NULL, amount TEXT NOT NULL, state TEXT NOT NULL)")
                db.execute("INSERT INTO budget_reservations SELECT id, principal, policy_revision, decimal_text(amount), state FROM budget_reservations_legacy")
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
            # Legacy assignments lack scope. Recheck both directions under the
            # writer lock, even without a cap or after a successful open.
            if (_staged(db) or db.execute(
                    "SELECT 1 FROM assignments a LEFT JOIN budget_reservations b ON b.id=a.id WHERE b.id IS NULL "
                    "UNION ALL SELECT 1 FROM budget_reservations b LEFT JOIN assignments a ON a.id=b.id "
                    "WHERE a.id IS NULL LIMIT 1").fetchone()):
                return AssignmentResult("blocked", reason="ledger requires manual reconciliation")
            rows = db.execute("SELECT amount,state FROM budget_reservations WHERE principal=? AND policy_revision=?",
                              (authority.principal, authority.policy_revision))
            try:
                with localcontext() as ctx:
                    # Never round away a positive hold when comparing to the ceiling.
                    ctx.traps[Inexact] = True
                    spent = amount
                    for raw, state in rows:
                        if state not in ('reserved', 'unknown', 'completed'):
                            return AssignmentResult("blocked", reason="unknown budget state")
                        spent += _stored_amount(raw)
                    if cap_amount is not None and spent > cap_amount:
                        return AssignmentResult("blocked", reason="shared aggregate budget cap exhausted")
            except (ValueError, DecimalException):
                return AssignmentResult("blocked", reason="invalid or inexact budget accounting")
            db.execute("INSERT INTO assignments VALUES (?, ?, 'reserved', ?, ?, NULL)",
                       (ident, authority.task_id, now, now + min(ttl, 300)))
            db.execute("INSERT INTO budget_reservations VALUES (?, ?, ?, ?, 'reserved')",
                       (ident, authority.principal, authority.policy_revision, str(amount)))
        # Reservation is durable before the effect. A crash/lost acknowledgement
        # remains unknown and is never replayed automatically.
        try:
            output = self.driver(route.deployment, authority.task_id)
        except Exception:
            output = None
        if not isinstance(output, dict) or output.get("read_only") is not True:
            with self._db() as db:
                changed = db.execute("UPDATE assignments SET state='unknown' WHERE id=? AND state='reserved'", (ident,))
                if changed.rowcount:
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

    def reconcile(self, assignment_id: str, *, owner_lookup: Callable[[str], dict | None]) -> AssignmentResult:
        """Resolve a persisted uncertain reservation using trusted readback only.

        ``owner_lookup`` is an explicit host-supplied lookup by assignment id. A
        returned receipt must bind the id and persisted task/principal/policy;
        absence and malformed/uncertain responses retain the reservation. This
        method never calls the driver and consequently cannot replay work.
        """
        with self._db() as db:
            row = db.execute("SELECT a.task,a.state,a.receipt,b.principal,b.policy_revision,b.state,b.amount "
                             "FROM assignments a JOIN budget_reservations b ON b.id=a.id WHERE a.id=?",
                             (assignment_id,)).fetchone()
        if row is None:
            return AssignmentResult("blocked", assignment_id, reason="assignment not found")
        task, state, encoded, principal, revision, budget_state, amount = row
        if budget_state == "completed" and encoded:
            return AssignmentResult(state, assignment_id, json.loads(encoded) if state == "completed" else None)
        if state not in ("reserved", "unknown", "revoked"):
            return AssignmentResult("blocked", assignment_id, reason="assignment is not reconcilable")
        try:
            evidence = owner_lookup(assignment_id)
        except Exception:
            return AssignmentResult("unknown", assignment_id, reason="trusted owner lookup uncertain; budget remains held")
        if evidence is None:
            return AssignmentResult("unknown", assignment_id, reason="owner has no receipt; budget remains held")
        if not isinstance(evidence, dict) or evidence.get("read_only") is not True:
            return AssignmentResult("unknown", assignment_id, reason="owner receipt is not validated; budget remains held")
        # Check every identity field we issued, plus a finite actual spend no
        # greater than the reserved amount. No response is trusted on presence alone.
        try:
            actual = Decimal(str(evidence["actual_spend"]))
            reserved = _stored_amount(amount)
            valid = (evidence.get("assignment_id") == assignment_id and evidence.get("task_id") == task
                     and evidence.get("principal") == principal and evidence.get("policy_revision") == revision
                     and actual.is_finite() and Decimal(0) <= actual <= reserved)
        except (KeyError, InvalidOperation, TypeError, ValueError):
            valid = False
            actual = Decimal(0)
        if not valid:
            return AssignmentResult("unknown", assignment_id, reason="owner receipt binding/spend invalid; budget remains held")
        receipt = dict(evidence)
        receipt["actual_spend"] = str(actual)
        encoded = json.dumps(receipt, sort_keys=True)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT state FROM assignments WHERE id=?", (assignment_id,)).fetchone()
            if current is None or current[0] != state:
                return AssignmentResult("unknown", assignment_id, reason="assignment changed during reconciliation")
            changed = db.execute("UPDATE budget_reservations SET amount=?,state='completed' "
                                 "WHERE id=? AND state IN ('reserved','unknown')", (str(actual), assignment_id))
            if not changed.rowcount:
                return AssignmentResult("unknown", assignment_id, reason="budget already reconciled")
            if state == "revoked":
                # Settle the charge without restoring access to a revoked result.
                db.execute("UPDATE assignments SET receipt=? WHERE id=?",
                           (json.dumps({"actual_spend": str(actual)}), assignment_id))
                return AssignmentResult("revoked", assignment_id)
            db.execute("UPDATE assignments SET state='completed',receipt=? WHERE id=?", (encoded, assignment_id))
        return AssignmentResult("completed", assignment_id, receipt)

    def recover(self) -> list[dict]:
        """Durable readback of assignments and their held/actual budget amounts."""
        with self._db() as db:
            rows = db.execute("SELECT a.id,a.task,a.state,a.reserved,a.expires,a.receipt,b.amount,b.state "
                              "FROM assignments a LEFT JOIN budget_reservations b ON b.id=a.id ORDER BY a.reserved").fetchall()
        return [{"id": r[0], "task": r[1], "state": r[2], "reserved": r[3], "expires": r[4],
                 "receipt": json.loads(r[5]) if r[5] else None, "budget_amount": r[6],
                 "budget_state": r[7] if r[7] is not None else "unpaired"} for r in rows]
