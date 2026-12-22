from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment


def make(path, driver):
    policy = resolve_policy((IntentRule("budget_cap", 5, "mandatory", Provenance("explicit", "test")),))
    catalog = CatalogSnapshot("cat", (Deployment("local", True, True, ("answer",), max_cost=3),))
    owner = LocalAssignmentOwner(path, driver)
    args = dict(authority=Authority("p", "task", "rev", True, True, True), task="question",
                policy=policy, catalog=catalog, capability="answer", max_cost=3, ttl=60, enabled=True)
    return owner, args


def test_unknown_reconciles_bound_receipt_after_restart_without_replay(tmp_path):
    path = tmp_path / "budget.db"
    owner, args = make(path, lambda *_: (_ for _ in ()).throw(TimeoutError()))
    result = owner.assign(**args)
    receipt = {"assignment_id": result.assignment_id, "task_id": "task", "principal": "p",
               "policy_revision": "rev", "read_only": True, "actual_spend": "1.25"}
    restarted, _ = make(path, lambda *_: (_ for _ in ()).throw(AssertionError("replayed")))
    assert restarted.reconcile(result.assignment_id, owner_lookup=lambda ident: receipt).status == "completed"
    record = restarted.recover()[0]
    assert record["budget_amount"] == "1.25"
    assert record["receipt"] == receipt


def test_absence_and_mismatched_receipt_keep_budget_reserved(tmp_path):
    owner, args = make(tmp_path / "budget.db", lambda *_: (_ for _ in ()).throw(TimeoutError()))
    result = owner.assign(**args)
    assert owner.reconcile(result.assignment_id, owner_lookup=lambda _: None).status == "unknown"
    wrong = {"assignment_id": "other", "task_id": "task", "principal": "p",
             "policy_revision": "rev", "read_only": True, "actual_spend": "0"}
    assert owner.reconcile(result.assignment_id, owner_lookup=lambda _: wrong).status == "unknown"
    assert owner.recover()[0]["budget_amount"] == "3"


def test_revoked_assignment_can_reconcile_validated_spend(tmp_path):
    from threading import Event, Thread
    entered, release = Event(), Event()
    def driver(*_):
        entered.set()
        release.wait(5)
        return {"read_only": True}
    owner, args = make(tmp_path / "budget.db", driver)
    thread = Thread(target=lambda: owner.assign(**args))
    # Run the real assignment in a worker so revocation races its in-flight driver.
    thread.start()
    assert entered.wait(5)
    result = owner.recover()[0]
    assert owner.revoke(result["id"])
    release.set()
    thread.join(5)
    receipt = {"assignment_id": result["id"], "task_id": "task", "principal": "p",
               "policy_revision": "rev", "read_only": True, "actual_spend": "2"}
    receipt["outcome"] = "private result"
    assert owner.reconcile(result["id"], owner_lookup=lambda _: receipt).status == "revoked"
    assert owner.reconcile(result["id"], owner_lookup=lambda _: None).status == "revoked"
    assert owner.recover()[0]["state"] == "revoked"
    assert owner.recover()[0]["receipt"] == {"actual_spend": "2"}
    assert owner.recover()[0]["budget_state"] == "completed"
