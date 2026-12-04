"""Deterministic local capacity fixture backed by resource grant claims.

This models slot ownership for tests and offline orchestration.  It does not
create a process, container, VM, or other provider resource.  Grant claim
records are the only restart-persistent state; workload counts are deliberately
fixture-local and must be inspected again after a restart.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ozagia.core import resource_grants as RG
from ozagia.core.grant_lifecycle import GrantLease, normalize_ids

_TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
MAX_SLOTS = 64


class LocalCapacityError(ValueError):
    """A local fixture lifecycle transition was refused."""


class LocalCapacityPool:
    """Finite logical slots leased through the normal resource claim ledger.

    Supply one configured resource grant id per slot. The host's grant checks
    and approval rules remain authoritative. This class only tracks local fake
    work and never invokes a provider.
    """

    def __init__(self, root: str | Path, grant_ids: object, *,
                 pool_id: str = "local-pool") -> None:
        self.root = Path(root).resolve()
        self.grant_ids = normalize_ids(grant_ids)
        if not self.grant_ids or len(self.grant_ids) > MAX_SLOTS:
            raise LocalCapacityError(f"pool must have 1..{MAX_SLOTS} slots")
        if not isinstance(pool_id, str) or not _TOKEN.fullmatch(pool_id):
            raise LocalCapacityError("invalid pool id")
        self.pool_id = pool_id
        self._slots: dict[str, dict[str, Any]] = {}

    def _slot(self, slot: str) -> dict[str, Any]:
        if slot not in self.grant_ids:
            raise LocalCapacityError(f"unknown slot {slot!r}")
        return self._slots.setdefault(slot, {
            "state": "available", "session": None, "claim_id": None,
            "work": None, "work_known": False, "drain_verified": False,
        })

    def provision(self, slot: str, *, session: str,
                  ambiguous: bool = False) -> dict[str, Any]:
        """Claim a logical slot; ``ambiguous`` simulates a lost response."""
        if not isinstance(session, str) or not _TOKEN.fullmatch(session):
            raise LocalCapacityError("invalid session")
        state = self._slot(slot)
        if state["state"] != "available":
            raise LocalCapacityError("slot is not available")
        ledger_session = f"{self.pool_id}:{session}"
        lease = GrantLease(
            self.root, [slot], task="local-capacity", session=ledger_session,
            reason=f"offline local capacity fixture {self.pool_id}")
        if not lease.acquire():
            raise LocalCapacityError("resource grant claim refused")
        claim = lease.claims[0]
        if ambiguous:
            # Simulate a response lost after the durable claim was committed.
            # The caller must use reconcile(), as a restarted process would.
            return {"slot": slot, "state": "uncertain",
                    "session": ledger_session, "provider_resource": False}
        state.update(state="active", session=ledger_session,
                     claim_id=claim["claim_id"], work=0, work_known=True,
                     drain_verified=False)
        return self.inspect(slot)

    def inspect(self, slot: str) -> dict[str, Any]:
        """Return local fixture state and the corresponding ledger status."""
        state = self._slot(slot)
        claim_status = None
        if state["claim_id"]:
            claim_status = RG.claim_status(self.root, state["claim_id"])
        return {"slot": slot, **state.copy(), "claim_status": claim_status,
                "provider_resource": False}

    def reconcile(self) -> list[dict[str, Any]]:
        """Recover claims after a lost create response or process restart."""
        rows = RG.claims(self.root, status="active").get("claims", [])
        for slot in self.grant_ids:
            state = self._slot(slot)
            if state["state"] != "available":
                continue
            matches = [row for row in rows
                       if row.get("grant_id") == slot
                       and row.get("task") == "local-capacity"
                       and str(row.get("session", "")).startswith(
                           f"{self.pool_id}:")]
            if len(matches) > 1:
                state.update(state="conflict", work=None, work_known=False,
                             claim_ids=[row["claim_id"] for row in matches])
            elif len(matches) == 1:
                row = matches[0]
                state.update(state="uncertain", session=row["session"],
                             claim_id=row["claim_id"], work=None,
                             work_known=False,
                             drain_verified=False)
        return [self.inspect(slot) for slot in self.grant_ids]

    def add_work(self, slot: str, count: int = 1) -> dict[str, Any]:
        """Fixture hook representing work attached to a logical slot."""
        state = self._slot(slot)
        if state["state"] != "active" or not isinstance(count, int) \
                or count < 1 or count > 10000:
            raise LocalCapacityError("invalid work addition or inactive slot")
        state["work"] += count
        return self.inspect(slot)

    def complete_work(self, slot: str, count: int = 1) -> dict[str, Any]:
        """Complete fixture work deterministically, rejecting underflow."""
        state = self._slot(slot)
        if state["state"] not in {"active", "draining"} \
                or state["work"] is None \
                or not isinstance(count, int) or count < 1 \
                or count > state["work"]:
            raise LocalCapacityError("invalid work completion")
        state["work"] -= count
        return self.inspect(slot)

    def observe_work(self, slot: str, count: int) -> dict[str, Any]:
        """Explicitly re-establish a recovered fixture's current work count."""
        state = self._slot(slot)
        if state["state"] != "uncertain" or not isinstance(count, int) \
                or count < 0 or count > 10000:
            raise LocalCapacityError("invalid work observation")
        state.update(state="active", work=count, work_known=True)
        return self.inspect(slot)

    def drain(self, slot: str) -> dict[str, Any]:
        """Verify local quiescence; refuse to mark drained while work remains."""
        state = self._slot(slot)
        if state["state"] not in {"active", "draining"}:
            raise LocalCapacityError("slot cannot be drained in this state")
        if state["work"] is None or state.get("work_known") is not True:
            raise LocalCapacityError("work count must be explicitly observed")
        state["state"] = "draining"
        if state["work"] != 0:
            state["drain_verified"] = False
            raise LocalCapacityError("local work remains; drain is unverified")
        state.update(state="drained", drain_verified=True)
        return self.inspect(slot)

    def release(self, slot: str) -> dict[str, Any]:
        """Release its claim only after the fixture has verified drain."""
        state = self._slot(slot)
        if state["state"] != "drained" or state["drain_verified"] is not True:
            raise LocalCapacityError("verified drain required before release")
        row = RG.claim_status(self.root, state["claim_id"])
        lease = GrantLease(self.root, [slot], task="local-capacity",
                           session=state["session"])
        lease.claims = [row]
        lease.release(observed={"cleanup": "done",
                                "evidence": "fixture local work count is zero"})
        state["state"] = "released"
        return self.inspect(slot)
