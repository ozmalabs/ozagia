"""Opt-in, bounded local assignment ledger.

This is deliberately an owner boundary, not a dispatcher. A host must provide
current authority/evidence and an authorized local executor; unknown facts block.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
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
        if task != "question" or max_cost != 0 or ttl <= 0:
            return AssignmentResult("blocked", reason="only zero-cost bounded read-only questions are supported")
        route = resolve_shadow(task=task, policy=policy, catalog=catalog, required_capability=capability)
        if route.route != "inference_candidate" or not route.deployment or catalog is None:
            return AssignmentResult("blocked", reason=route.reason)
        dep = next((d for d in catalog.deployments if d.id == route.deployment), None)
        if dep is None or dep.local is not True or dep.available is not True:
            return AssignmentResult("blocked", reason="selected route lacks verified local availability")
        ident, now = uuid.uuid4().hex, self.clock()
        with self._db() as db:
            db.execute("INSERT INTO assignments VALUES (?, ?, 'reserved', ?, ?, NULL)",
                       (ident, authority.task_id, now, now + min(ttl, 300)))
        # Reservation is durable before the effect. A crash/lost acknowledgement
        # remains unknown and is never replayed automatically.
        try:
            output = self.driver(route.deployment, authority.task_id)
        except BaseException:
            return AssignmentResult("unknown", ident, reason="dispatch outcome unknown; reconcile, do not retry")
        if not isinstance(output, dict) or output.get("read_only") is not True:
            with self._db() as db:
                db.execute("UPDATE assignments SET state='unknown' WHERE id=?", (ident,))
            return AssignmentResult("unknown", ident, reason="driver did not prove read-only completion")
        receipt = {"assignment_id": ident, "task_id": authority.task_id, "principal": authority.principal,
                   "policy_revision": authority.policy_revision, "deployment": route.deployment,
                   "catalog_revision": route.catalog_revision, "completed_at": self.clock(),
                   "evidence": output.get("evidence"), "outcome": output.get("outcome")}
        encoded = json.dumps(receipt, sort_keys=True)
        with self._db() as db:
            db.execute("UPDATE assignments SET state='completed', receipt=? WHERE id=?", (encoded, ident))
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
