from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment


def setup(path, driver):
    policy = resolve_policy((IntentRule("locality", "host_only", "mandatory", Provenance("explicit", "test")),))
    catalog = CatalogSnapshot("c1", (Deployment("local/test", True, True, ("answer",)),))
    authority = Authority("tester", "task-1", "p1", True, True, True)
    return LocalAssignmentOwner(path, driver), authority, policy, catalog


def test_opt_in_authority_and_evidence_fail_closed(tmp_path):
    calls = []
    owner, auth, policy, catalog = setup(tmp_path / "a.db", lambda *args: calls.append(args) or {"read_only": True})
    assert owner.assign(authority=auth, task="question", policy=policy, catalog=catalog,
                        capability="answer", max_cost=0, ttl=10).status == "blocked"
    assert owner.assign(authority=None, task="question", policy=policy, catalog=catalog,
                        capability="answer", max_cost=0, ttl=10, enabled=True).status == "blocked"
    assert owner.assign(authority=auth, task="question", policy=policy, catalog=None,
                        capability="answer", max_cost=0, ttl=10, enabled=True).status == "blocked"
    assert calls == []


def test_durable_reservation_receipt_and_restart_recovery(tmp_path):
    db = tmp_path / "a.db"
    owner, auth, policy, catalog = setup(db, lambda resource, task: {"read_only": True, "outcome": "ok", "evidence": "local-test"})
    result = owner.assign(authority=auth, task="question", policy=policy, catalog=catalog,
                          capability="answer", max_cost=0, ttl=10, enabled=True)
    assert result.status == "completed" and result.receipt["deployment"] == "local/test"
    restarted, *_ = setup(db, lambda *_: (_ for _ in ()).throw(AssertionError("must not replay")))
    records = restarted.recover()
    assert records[0]["state"] == "completed" and records[0]["receipt"] == result.receipt


def test_lost_ack_is_unknown_and_not_replayed(tmp_path):
    owner, auth, policy, catalog = setup(tmp_path / "a.db", lambda *_: (_ for _ in ()).throw(TimeoutError()))
    result = owner.assign(authority=auth, task="question", policy=policy, catalog=catalog,
                          capability="answer", max_cost=0, ttl=10, enabled=True)
    assert result.status == "unknown"
    assert owner.recover()[0]["state"] == "reserved"


def test_revocation_and_bounds_block(tmp_path):
    calls = []
    owner, auth, policy, catalog = setup(tmp_path / "a.db", lambda *args: calls.append(args) or {"read_only": True})
    revoked = Authority(**{**auth.__dict__, "revoked": True})
    for a, cost, task in ((revoked, 0, "question"), (auth, 1, "question"), (auth, 0, "change")):
        assert owner.assign(authority=a, task=task, policy=policy, catalog=catalog,
                            capability="answer", max_cost=cost, ttl=10, enabled=True).status == "blocked"
    assert calls == []
