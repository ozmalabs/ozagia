from contextlib import closing
from hashlib import sha256
import json
import sqlite3

import pytest
from ozagia.core.sdk_qualification import OutcomeStore, digest, reconcile


@pytest.mark.parametrize(
    "fault",
    ["none", "missing", "extra", "wrong_actor", "before", "final", "pin", "torn", "rejected"],
)
def test_qualification_receipts(tmp_path, fault):
    initial = {"held": False}
    final = {"held": True}
    case = [
        dict(control="ship", accepted=False, state=initial),
        dict(control="reserve", accepted=True, state=final),
    ]
    rev = "a" * 64
    item = "case-0"
    intent = "qualification"
    expected = dict(app="orders", revision=rev, initial=initial, cases=[case])
    store = OutcomeStore(tmp_path)
    store.submit_intent("qualification", intent_id=intent, context_refs=[rev])
    store.add_work(intent, "scenario", work_id=item)
    store.start_attempt(intent, item, attempt_id=item, worker_ref="local-sqlite", baseline_ref=rev)
    store.record_evidence(
        intent,
        source=item,
        method="isolated SQLite replay",
        evidence_id=item,
        artifact_digest=sha256(json.dumps(case, sort_keys=True).encode()).hexdigest(),
        detail="2 checked steps, 1 persisted transitions",
    )
    refs = list(store.materialize().evidence)
    store.finish_attempt(
        intent, item, "succeeded", evidence_refs=refs, require_current_evidence=True
    )
    store.record_outcome(intent, evidence_refs=refs, summary="one")
    scope = json.dumps(["fixture", "orders", rev, item])
    path = tmp_path / "fixture.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE program_receipts(scope,version,actor,command,before_state,after_state)"
        )
        db.execute("CREATE TABLE program_states(scope,version,state)")
        db.execute(
            "INSERT INTO program_states VALUES(?,?,?)",
            (scope, 1, json.dumps(initial if fault == "final" else final)),
        )
        for _ in range({"missing": 0, "extra": 2}.get(fault, 1)):
            db.execute(
                "INSERT INTO program_receipts VALUES(?,?,?,?,?,?)",
                (
                    scope,
                    1,
                    "other" if fault == "wrong_actor" else "fixture",
                    "reserve",
                    json.dumps(final if fault == "before" else initial),
                    json.dumps(final),
                ),
            )
    if fault == "torn":
        store.journal.write_bytes(store.journal.read_bytes() + b"{")
    if fault == "rejected":
        case[0]["state"] = final
    pin = "b" * 64 if fault == "pin" else digest(expected)
    if fault != "none":
        with pytest.raises(ValueError):
            reconcile(tmp_path, expected, pin=pin)
        return
    report = reconcile(tmp_path, expected, pin=pin)
    assert report["receipts"] == report["rejected"] == 1 and not report["dispatch_authorized"]
