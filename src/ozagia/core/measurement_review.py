"""Disposable reference queries for the pinned per-sample mean example."""

from hashlib import sha256
from pathlib import Path
import sqlite3

from ozagia.core.sdk_evidence import CURRENT
from ozagia.core.work_generation import digest

PROFILE = "spec/prose/profiles/ozmads.md"
PIN = "122bbc247a66801cc6d09ea941c84f4426995bc424fea34dc61413cbcdb0af07"
PREFIX = "ozmaos:ozmads:"
# Seconds from 10:00 UTC. Exact duplicate event IDs are replayed once.
ROWS = ((1, "a", 0, 40), (2, "b", 600, 42), (3, "b", 3599, 44))
CASES = {
    "D7": {
        "interval": dict(rows=ROWS + ((4, "b", 3600, 100), (5, "a", -1, 10))),
        "replay": dict(rows=ROWS + (ROWS[0],)),
        "null": dict(rows=ROWS + ((4, "a", 240, None),)),
        "empty": dict(rows=()),
        "all_missing": dict(rows=((1, "a", 1, None),)),
        "silence": dict(rows=ROWS, closed=False),
    },
    "D10": {
        "unequal_partitions": dict(rows=ROWS),
        "required_offline": dict(rows=ROWS, required=("a", "b", "other")),
        "partial_allowed": dict(rows=ROWS, required=("a", "b", "other"), partial=True),
        "outside_scope": dict(rows=ROWS + ((4, "other", 2, 900),)),
        "unknown_membership": dict(rows=ROWS, known=False),
        "no_pushdown": dict(rows=ROWS, pushdown=False),
    },
}
SQL = """SELECT part, sum(value), count(value), count(*)-count(value)
FROM samples WHERE part IN ('a','b') AND t>=0 AND t<3600 GROUP BY part"""


def query(*, rows, closed=True, required=("a", "b"), partial=False, known=True, pushdown=True):
    # Only the fixed fixture menu calls this helper. No provider or input SQL.
    if not pushdown:
        return {"status": "refused"}
    if not known:
        return {"status": "unknown"}
    if required not in (("a", "b"), ("a", "b", "other")):
        raise ValueError("unsupported fixture population")
    # Only a and b have supplied partition evidence, even for an empty page.
    missing = bool(set(required) - {"a", "b"})
    if missing and not partial:
        return {"status": "incomplete"}
    if len(rows) > 16:
        raise ValueError("fixture limit")
    distinct = {}
    for row in rows:
        if distinct.setdefault(row[0], row) != row:
            raise ValueError("conflicting measurement replay")
    db = sqlite3.connect(":memory:")
    try:
        db.execute(
            "CREATE TABLE samples(id INTEGER PRIMARY KEY, part TEXT, t INTEGER, value INTEGER)"
        )
        db.executemany("INSERT INTO samples VALUES (?,?,?,?)", distinct.values())
        groups = db.execute(SQL).fetchall()
    finally:
        db.close()
    count = sum(g[2] for g in groups)
    total = sum(g[1] or 0 for g in groups)
    return dict(
        status="partial" if missing else "complete" if closed else "unknown",
        final=closed and not missing,
        mean=total / count if count else None,
        valid=count,
        nulls=sum(g[3] for g in groups),
    )


def observe(sdk, git, phase):
    raw = git(Path(sdk["root"]), "show", CURRENT + ":" + PROFILE)
    if sdk["revision"] != CURRENT or sha256(raw).hexdigest() != PIN:
        raise ValueError("changed data profile")
    return dict(
        phase=phase,
        profile=PIN,
        revision=CURRENT,
        sqlite=sqlite3.sqlite_version,
        results={name: query(**case) for name, case in CASES[phase].items()},
        scope="synthetic reference only",
        approval=None,
        dispatch_authorized=False,
    )


def verify(phase, record):
    complete = dict(status="complete", final=True, mean=42.0, valid=3, nulls=0)
    empty = dict(complete, mean=None, valid=0)
    expected = {
        "D7": dict(
            interval=complete,
            replay=complete,
            null=dict(complete, nulls=1),
            empty=empty,
            all_missing=dict(empty, nulls=1),
            silence=dict(complete, status="unknown", final=False),
        ),
        "D10": dict(
            unequal_partitions=complete,
            required_offline={"status": "incomplete"},
            partial_allowed=dict(complete, status="partial", final=False),
            outside_scope=complete,
            unknown_membership={"status": "unknown"},
            no_pushdown={"status": "refused"},
        ),
    }[phase]
    if (
        record["phase"] != phase
        or record["revision"] != CURRENT
        or record["profile"] != PIN
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
        or record["scope"] != "synthetic reference only"
    ):
        raise ValueError("unbound measurement review")
    mismatches = sorted(
        k
        for k in set(expected) | set(record["results"])
        if k not in expected
        or k not in record["results"]
        or digest(expected[k]) != digest(record["results"][k])
    )
    return dict(
        verified=not mismatches,
        mismatches=mismatches,
        cases=len(expected),
        ods_qualified=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, entries, sdk, git):
    for phase, cases in CASES.items():
        row = entries.get(PREFIX + phase, {})
        if row.get("stage") != "adapter_required" or "qualification_review" not in row:
            continue
        review = row["qualification_review"]
        scope = [
            phase,
            CURRENT,
            PIN,
            cases,
            SQL,
            sqlite3.sqlite_version,
            sha256(Path(__file__).read_bytes()).hexdigest(),
        ]
        key = work.add(
            "ozmaos",
            "mean-reference-v1",
            scope,
            lambda p=phase: observe(sdk, git, p),
            heavy=True,
            parents=[
                row["check"],
                row["criteria"],
                review["verification"],
                entries[PREFIX + "D1–D2"]["verification"],
            ],
        )
        row.update(observation=key, stage="reference_" + work.records[key]["status"])
        if key not in work.results:
            continue
        check = work.add(
            "ozmaos",
            "mean-check-v1",
            scope,
            lambda p=phase, k=key: verify(p, work.results[k]),
            parents=[key],
        )
        row.update(verification=check, stage="verification_" + work.records[check]["status"])
        if check in work.results:
            row.update(
                stage="evidence_review"
                if work.results[check]["verified"]
                else "verification_failed",
                scope="synthetic reference only",
                ods_qualified=False,
                outstanding=review["open_cases"],
            )
