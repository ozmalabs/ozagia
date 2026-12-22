import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.integrations.ozma._delta import delta_events
from ozagia.integrations.ozma._delta.delta_ledger import Ledger
from ozagia.integrations.ozma._delta.inference_mesh import Mesh
from ozagia.integrations.ozma._delta.inference_routing import _digest
from ozagia.integrations.ozma.inference_calibration import propose
from ozagia.integrations.ozma.inference_decision import KIND
from ozagia.integrations.ozma.inference_review import review
from ozagia.integrations.ozma.inference_rollout import Rollout, initialize
from test_inference_review import trial


def setup_trial(tmp_path):
    owner, graph, _, train, test = trial(tmp_path)
    for run in (train, test):
        for item in run[1].values():
            item["work"] = item["trajectory"]
    proposal = propose(graph, *train)
    digest = _digest(review(graph, proposal, train, test))
    owner.clock = lambda: 1000
    assert initialize(owner, "lab")["generation"] == 0
    private = Ed25519PrivateKey.generate()
    ledger = Ledger(tmp_path / "authority.db")

    def sign(action="promote", generation=0):
        before, after = graph["revision"], proposal["graph"]["revision"]
        if action == "rollback":
            before, after = after, before
        ref = dict(
            expected=before,
            target=after,
            review_digest=digest,
            generation=generation,
            action=action,
            issued_ms=900,
            expires_ms=2000,
        )
        point = ledger.append("inference:lab", KIND, ref)
        return delta_events.envelope(
            dict(scope="inference:lab", kind=KIND, point=point, ref=ref, parents=[]),
            signer="operator",
            private_key=private,
        )

    authority = Rollout(
        owner, "lab", signer="operator", key=private.public_key(), authorize=lambda *_: True
    )
    return authority, (proposal, train, test), sign, graph


def test_separate_signed_rollback_and_replay_protection(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    original = host.owner.usage("lab")
    event = sign()
    promoted = host.promote(*args, event=event)
    assert promoted["generation"] == 1 and host.owner.snapshot("lab") == args[0]["graph"]
    with pytest.raises(ValueError):
        host.rollback(event=event)
    host.owner = Mesh(host.owner.path, clock=lambda: 1000)
    assert host.rollback(event=sign("rollback", 1))["generation"] == 2
    assert host.owner.snapshot("lab") == graph and host.owner.usage("lab") == original
    with pytest.raises(ValueError):
        host.promote(*args, event=event)
    assert [r["action"] for r in host.history()] == ["promote", "rollback"]
    assert "glimmer" not in json.dumps(host.history())
    with pytest.raises(sqlite3.IntegrityError):
        with host.owner._transaction() as db:
            db.execute("DELETE FROM inference_rollouts")


def test_holdout_substitution_cannot_reuse_signed_review(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    event = sign()
    args[2][0][0]["receipt"]["elapsed_ms"] += 1
    with pytest.raises(ValueError, match="does not match"):
        host.promote(*args, event=event)
    assert host.owner.snapshot("lab") == graph and not host.history()


def test_audit_failure_rolls_back_publication_and_generation(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    with host.owner._transaction() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON inference_rollouts BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        host.promote(*args, event=sign())
    assert host.history() == [] and host.owner.snapshot("lab") == graph
    assert initialize(host.owner, "lab")["generation"] == 0


def test_competing_decisions_only_commit_once(tmp_path):
    host, args, sign, _ = setup_trial(tmp_path)
    event = sign()

    def attempt(_):
        try:
            host.promote(*args, event=event)
        except ValueError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    assert len(host.history()) == 1


def test_denied_expired_and_unsettled_orders_block_rollout(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    event = sign()
    host.authorize = lambda *_: 1
    with pytest.raises(PermissionError):
        host.promote(*args, event=event)
    host.authorize = lambda *_: True
    host.owner.clock = lambda: 2000
    with pytest.raises(ValueError):
        host.promote(*args, event=event)
    host.owner.clock = lambda: 1000
    with host.owner._transaction() as db:
        db.execute("UPDATE inference_orders SET actual=NULL WHERE request='r1'")
    with pytest.raises(ValueError, match="unresolved"):
        host.promote(*args, event=event)
    assert host.history() == [] and host.owner.snapshot("lab") == graph


def test_intervening_sdk_write_invalidates_rollback(tmp_path):
    host, args, sign, _ = setup_trial(tmp_path)
    promoted = host.promote(*args, event=sign())
    host.owner.publish(args[0]["graph"], expected=promoted["revision"])
    with pytest.raises(ValueError, match="No current promotion"):
        host.rollback(event=sign("rollback", 1))
