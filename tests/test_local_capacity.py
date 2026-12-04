"""Offline lifecycle checks for the logical local capacity fixture."""
from __future__ import annotations

from pathlib import Path

import pytest

from ozagia.core import resource_grants as RG
from ozagia.core.local_capacity import LocalCapacityError, LocalCapacityPool


def _grants(root: Path, *ids: str) -> None:
    path = root / "ozagia" / "resources.toml"
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(
        f'[resource_grants.{grant_id}]\nkind = "service"\nprovider = "other"'
        for grant_id in ids) + "\n", encoding="utf-8")


def _ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RG, "check_grant", lambda *a, **k: {
        "state": "ready", "ready": True, "checks": [], "permissions": [],
        "cleanup": "destroy", "budget": {"ttl_minutes": 30},
        "approval": {},
    })


def test_finite_slots_and_release_requires_verified_drain(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ready(monkeypatch)
    _grants(tmp_path, "slot-a", "slot-b")
    pool = LocalCapacityPool(tmp_path, ["slot-a", "slot-b"])
    assert pool.provision("slot-a", session="run-1")["state"] == "active"
    assert pool.provision("slot-b", session="run-2")["state"] == "active"
    with pytest.raises(LocalCapacityError, match="not available"):
        pool.provision("slot-a", session="run-3")
    pool.add_work("slot-a", 2)
    with pytest.raises(LocalCapacityError, match="work remains"):
        pool.drain("slot-a")
    with pytest.raises(LocalCapacityError, match="verified drain"):
        pool.release("slot-a")
    pool.complete_work("slot-a", 2)
    assert pool.drain("slot-a")["drain_verified"] is True
    pool.drain("slot-b")
    released = pool.release("slot-b")
    assert released["state"] == "released"
    assert RG.claim_status(tmp_path, released["claim_id"])["status"] == "released"


def test_ambiguous_create_recovers_from_claim_ledger(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ready(monkeypatch)
    _grants(tmp_path, "slot-a")
    pool = LocalCapacityPool(tmp_path, ["slot-a"], pool_id="workers")
    result = pool.provision("slot-a", session="run-7", ambiguous=True)
    assert result["state"] == "uncertain"
    recovered = LocalCapacityPool(tmp_path, ["slot-a"], pool_id="workers")
    row = recovered.reconcile()[0]
    assert row["state"] == "uncertain"
    assert row["session"] == "workers:run-7"
    assert row["claim_status"]["status"] == "active"
    with pytest.raises(LocalCapacityError, match="cannot be drained"):
        recovered.drain("slot-a")
    with pytest.raises(LocalCapacityError, match="work observation"):
        recovered.observe_work("slot-a", -1)
    recovered.observe_work("slot-a", 1)
    recovered.complete_work("slot-a")
    recovered.drain("slot-a")
    assert recovered.release("slot-a")["state"] == "released"


def test_invalid_pool_bounds(tmp_path: Path) -> None:
    with pytest.raises(LocalCapacityError, match="1..64"):
        LocalCapacityPool(tmp_path, [])
