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


def transfer(expected, case, scope, receipts, states, balances, history):
    require(
        type(case) is dict
        and set(case) in ({"transfer", "reason"}, {"transfer", "reason", "prefix"})
    )
    controls = case["transfer"]
    reason = case["reason"]
    prefix = case.get("prefix", 0)
    require(
        type(controls) is list and len(controls) == 2 and type(prefix) is int and 0 <= prefix < 128
    )
    require(reason in ("bounds", "unbalanced", "stale") and (reason == "bounds" or prefix == 0))
    limits = expected["balances"]
    require(type(limits) is dict and limits)
    changes = [expected["adjust"][k] for k in controls]
    for delta in changes:
        require(set(delta) <= set(limits) and all(type(n) is int for n in delta.values()))
    conserved = all(sum(d.get(k, 0) for d in changes) == 0 for k in limits)
    require(conserved == (reason != "unbalanced"))
    for limit in limits.values():
        require(
            all(type(limit[k]) is int for k in ("initial", "min", "max"))
            and limit["min"] <= limit["initial"] <= limit["max"]
        )
    outside = False
    for suffix, control, delta in zip(("a", "b"), controls, changes, strict=True):
        item = [*scope[:-1], scope[-1] + "-" + suffix]
        for version in range(1, prefix + 2):
            body = {k: limit["initial"] + version * delta.get(k, 0) for k, limit in limits.items()}
            valid = all(limits[k]["min"] <= v <= limits[k]["max"] for k, v in body.items())
            if version > prefix:
                outside |= not valid
                break
            require(valid)
            state = expected["initial"]
            receipts.append([item, version, "fixture", control, state, state])
            history.append([item, version, body])
            if version == prefix:
                states.append([item, version, state])
                balances.append([item, body])
    if reason == "bounds":
        require(outside)
    return prefix


def reconcile(directory, expected, *, pin):
    root = Path(directory)
    batch = "balances" in expected
    fields = {"app", "revision", "initial", "cases"}
    if batch:
        fields.update(("balances", "adjust"))
    require(
        root.resolve(strict=True) == root and digest(expected) == pin and set(expected) == fields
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
    balances = []
    history = []
    accepted = 0
    steps = 0
    for i, case in enumerate(cases):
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
        if batch:
            version = transfer(expected, case, scope, receipts, states, balances, history)
            count = version + 1
        else:
            require(type(case) is list and 1 <= len(case) <= 128)
            count = len(case)
            state = expected["initial"]
            version = 0
            for step in case:
                require(type(step["accepted"]) is bool)
                if step["accepted"]:
                    version += 1
                    receipts.append(
                        [scope, version, "fixture", step["control"], state, step["state"]]
                    )
                else:
                    require(digest(state) == digest(step["state"]))
                state = step["state"]
            if version:
                states.append([scope, version, state])
        accepted += version
        steps += count
        proof = evidence.payload
        require(
            proof["source"] == proof["evidence_id"] == key
            and proof["freshness"] == "current"
            and proof["method"] == "isolated SQLite replay"
            and proof["detail"] == f"{count} checked steps, {version} persisted transitions"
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
        tables = ["program_receipts", "program_states"]
        if batch:
            tables.extend(("program_balances", "program_balance_history"))
        for table in tables:
            require(
                db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
                == ("table",)
            )
        observed = [
            [parse(s), v, a, c, parse(b), parse(e)]
            for s, v, a, c, b, e in db.execute(
                "SELECT scope,version,actor,command,before_state,after_state FROM program_receipts LIMIT 16385"
            )
        ]
        final = [
            [parse(s), v, parse(e)]
            for s, v, e in db.execute("SELECT scope,version,state FROM program_states LIMIT 129")
        ]
        comparisons = [(observed, receipts), (final, states)]
        if batch:
            comparisons.append(
                (
                    [
                        [parse(s), parse(b)]
                        for s, b in db.execute("SELECT scope,body FROM program_balances LIMIT 129")
                    ],
                    balances,
                )
            )
            comparisons.append(
                (
                    [
                        [parse(s), v, parse(b)]
                        for s, v, b in db.execute(
                            "SELECT scope,version,body FROM program_balance_history LIMIT 16385"
                        )
                    ],
                    history,
                )
            )
        for actual, wanted in comparisons:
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
        rejected=steps - accepted,
        journal=sha256(raw).hexdigest(),
        expectations=pin,
        scope="isolated SDK transition qualification",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )
