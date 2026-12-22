from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from pathlib import Path

from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment


def _policy(cap=None):
    rules = [] if cap is None else [IntentRule("budget_cap", cap, "mandatory", Provenance("explicit", "test"))]
    return resolve_policy(rules)


def _inputs(policy, cost=1):
    return dict(authority=Authority("p", "task", "rev", True, True, True), task="question",
                policy=policy, catalog=CatalogSnapshot("cat", (Deployment("local", True, True,
                    ("answer",), max_cost=cost),)), capability="answer", max_cost=cost,
                ttl=60, enabled=True)


def test_shared_budget_survives_restart_and_unknown_is_held(tmp_path: Path):
    path = tmp_path / "ledger.db"
    owner = LocalAssignmentOwner(path, lambda *_: (_ for _ in ()).throw(RuntimeError()))
    result = owner.assign(**_inputs(_policy(1)))
    assert result.status == "unknown"
    restarted = LocalAssignmentOwner(path, lambda *_: {"read_only": True})
    assert restarted.assign(**_inputs(_policy(1))).reason == "shared aggregate budget cap exhausted"


def test_concurrent_reservations_cannot_overspend_cap(tmp_path: Path):
    path = tmp_path / "ledger.db"
    owner = LocalAssignmentOwner(path, lambda *_: {"read_only": True})
    args = _inputs(_policy(2))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: owner.assign(**args), range(8)))
    assert sum(result.status == "completed" for result in results) == 2
    assert sum(result.status == "blocked" for result in results) == 6


def test_deployment_cost_must_fit_caller_max_cost(tmp_path: Path):
    owner = LocalAssignmentOwner(tmp_path / "ledger.db", lambda *_: {"read_only": True})
    assert "exceeds caller max_cost" in owner.assign(**_inputs(_policy(), cost=2) | {"max_cost": 1}).reason


def test_revocation_during_driver_keeps_budget_and_blocks_late_success(tmp_path: Path):
    entered, release = Event(), Event()
    def driver(*_):
        entered.set()
        release.wait(5)
        return {"read_only": True}
    owner = LocalAssignmentOwner(tmp_path / "ledger.db", driver)
    args = _inputs(_policy(1))
    results = []
    thread = Thread(target=lambda: results.append(owner.assign(**args)))
    thread.start()
    assert entered.wait(5)
    ident = owner.recover()[0]["id"]
    assert owner.revoke(ident)
    release.set()
    thread.join(5)
    assert not thread.is_alive()
    assert results[0].status == "unknown"
    assert owner.recover()[0]["state"] == "revoked"
    assert "budget cap exhausted" in owner.assign(**args).reason


def test_decimal_aggregate_boundary_is_exact(tmp_path: Path):
    owner = LocalAssignmentOwner(tmp_path / "ledger.db", lambda *_: {"read_only": True})
    assert owner.assign(**_inputs(_policy(0.3), cost=0.1)).status == "completed"
    assert owner.assign(**_inputs(_policy(0.3), cost=0.2)).status == "completed"
    assert "budget cap exhausted" in owner.assign(**_inputs(_policy(0.3), cost=0.1)).reason


def test_unknown_deployment_cost_blocks(tmp_path: Path):
    owner = LocalAssignmentOwner(tmp_path / "ledger.db", lambda *_: {"read_only": True})
    args = _inputs(_policy())
    args["catalog"] = CatalogSnapshot("cat", (Deployment("local", True, True, ("answer",)),))
    assert "cost is unknown" in owner.assign(**args).reason
