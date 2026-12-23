"""Reconcile isolated SDK transition scenarios with journal evidence and stored receipts."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.work_generation import digest
from ozagia.core import consumer_intake


def parse(value):
    require(type(value) is str)
    return consumer_intake.parse(value.encode())


def require(ok):
    if not ok:
        raise ValueError("inconsistent SDK qualification")


def reconcile(directory, expected, *, pin):
    root = Path(directory)
    require(
        root.resolve(strict=True) == root
        and digest(expected) == pin
        and set(expected) == {"app", "revision", "initial", "cases"}
    )
    store = OutcomeStore(root)
    path = root / "fixture.sqlite"
    for file in (path, store.journal):
        require(file.resolve(strict=True) == file and file.is_file() and file.stat().st_nlink == 1)
    require(
        store.journal.stat().st_size <= 64 * 1024 * 1024 and path.stat().st_size <= 64 * 1024 * 1024
    )
    raw = store.journal.read_bytes()
    require(raw.endswith(b"\n"))
    records = store.materialize().records
    cases = expected["cases"]
    require(type(cases) is list and 1 <= len(cases) <= 64 and len(records) == 4 * len(cases) + 2)
    require(all(r.intent_id == "qualification" for r in records))
    require(
        records[0].event == "intent.submitted"
        and records[0].payload["context_refs"] == [expected["revision"]]
    )
    refs = []
    receipts = []
    states = []
    steps = 0
    for i, case in enumerate(cases):
        require(type(case) is list and 1 <= len(case) <= 128)
        key = f"case-{i}"
        work = records[1 + i]
        require(work.event == "work.added" and work.payload["work_id"] == key)
        offset = 1 + len(cases) + 3 * i
        start, evidence, finish = records[offset : offset + 3]
        require(
            [start.event, evidence.event, finish.event]
            == ["attempt.started", "evidence.recorded", "attempt.finished"]
        )
        require(
            all(
                row.payload["work_id"] == row.payload["attempt_id"] == key
                for row in [start, finish]
            )
        )
        require(
            start.payload["baseline_ref"] == expected["revision"]
            and finish.payload["outcome"] == "succeeded"
        )
        require(finish.payload["evidence_refs"] == [evidence.record_id])
        refs.append(evidence.record_id)
        scope = ["fixture", expected["app"], expected["revision"], key]
        state = expected["initial"]
        version = 0
        for step in case:
            steps += 1
            require(type(step["accepted"]) is bool)
            if step["accepted"]:
                version += 1
                receipts.append([scope, version, "fixture", step["control"], state, step["state"]])
            else:
                require(digest(state) == digest(step["state"]))
            state = step["state"]
        if version:
            states.append([scope, version, state])
        proof = evidence.payload
        require(
            proof["source"] == proof["evidence_id"] == key
            and proof["freshness"] == "current"
            and proof["method"] == "isolated SQLite replay"
            and proof["detail"] == f"{len(case)} checked steps, {version} persisted transitions"
            and proof["artifact_digest"]
            == sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
        )
    outcome = records[-1]
    require(
        outcome.event == "outcome.recorded"
        and outcome.payload["status"] == "satisfied"
        and outcome.payload["evidence_refs"] == refs
    )
    stat = path.stat()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
        version_before = db.execute("PRAGMA data_version").fetchone()
        db.execute("BEGIN")
        for table in ("program_receipts", "program_states"):
            require(
                db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
                == ("table",)
            )
        observed = [
            [parse(s), v, a, c, parse(b), parse(e)]
            for s, v, a, c, b, e in db.execute(
                "SELECT scope,version,actor,command,before_state,after_state FROM program_receipts LIMIT 8193"
            )
        ]
        final = [
            [parse(s), v, parse(e)]
            for s, v, e in db.execute("SELECT scope,version,state FROM program_states LIMIT 65")
        ]
        for actual, wanted in [(observed, receipts), (final, states)]:
            require(sorted(map(digest, actual)) == sorted(map(digest, wanted)))
        db.rollback()
        require(version_before == db.execute("PRAGMA data_version").fetchone())
    after = path.stat()
    require(
        (stat.st_dev, stat.st_ino, stat.st_mtime_ns)
        == (after.st_dev, after.st_ino, after.st_mtime_ns)
    )
    require(store.journal.read_bytes() == raw and digest(expected) == pin)
    return dict(
        app=expected["app"],
        revision=expected["revision"],
        cases=len(cases),
        steps=steps,
        receipts=len(receipts),
        rejected=steps - len(receipts),
        journal=sha256(raw).hexdigest(),
        expectations=pin,
        scope="isolated SDK transition qualification",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )
