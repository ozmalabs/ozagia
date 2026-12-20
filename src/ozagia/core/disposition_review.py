"""Read-only reconciliation of the SQLite exit fixtures; never retry a write."""

from hashlib import sha256
from pathlib import Path

from ozagia.core.bootstrap_review import read_record
from ozagia.core.measurement_review import PROFILE, PIN
from ozagia.core.qualification_review import PREFIX
from ozagia.core.sdk_evidence import CURRENT
from ozagia.core.sqlite_recovery import expected, expected_cut
from ozagia.core.work_generation import digest

ORIGINAL = ("sqlite-reference", 1)


def disposition(snapshot, request, *, authority=ORIGINAL):
    if (
        authority != ORIGINAL
        or type(authority[1]) is not int
        or snapshot.get("integrity") != [["ok"]]
    ):
        return "unknown"
    owner, item, key, prior, payload = request
    if type(prior) is not int or type(payload) is not bytes:
        return "unknown"
    receipts = [r for r in snapshot["receipts"] if r[0] == owner and r[2] == key]
    if len(receipts) != 1:
        return "unknown"
    receipt = receipts[0]
    _, target, _, base, revision, checksum, size = receipt
    rows = [r for r in snapshot["revisions"] if r[:3] == [owner, target, revision]]
    if (
        len(rows) != 1
        or type(revision) is not int
        or type(base) is not int
        or type(size) is not int
    ):
        return "unknown"
    if type(rows[0][2]) is not int or revision <= base or base < 0:
        return "unknown"
    raw = bytes.fromhex(rows[0][3])
    if len(raw) != size or sha256(raw).hexdigest() != checksum or rows[0][4] != checksum:
        return "unknown"
    if (target, base, raw) != (item, prior, payload):
        return "conflict"
    return "committed"


def inspect(evidence):
    original = ("vector-owner", "vector-note", "vector-put-1", 0, b"alpha")
    second = ("vector-owner", "vector-note", "next", 1, b"next")
    before = evidence["lost"]["before"]
    decisions = {
        "lost_reply": disposition(before, original),
        "after_head_advance": disposition(evidence["lost"]["after"], original),
        "changed_body": disposition(before, (*original[:-1], b"bravo")),
        "changed_precondition": disposition(before, (*original[:3], 1, b"alpha")),
        "other_owner": disposition(before, ("other", *original[1:])),
        "other_authority": disposition(before, original, authority=("other", 1)),
        "new_generation": disposition(before, original, authority=("sqlite-reference", 2)),
    }
    for cut in ("insert", "commit"):
        for point in ("before", "after"):
            decisions[cut + "_" + point] = disposition(evidence[cut][point], second)
    return dict(
        decisions=decisions,
        profile=PIN,
        scope="SQLite fixture only",
        retry_authorized=False,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def verify(work, refs, report, sdk, git):
    if (
        sdk["revision"] != CURRENT
        or sha256(git(Path(sdk["root"]), "show", CURRENT + ":" + PROFILE)).hexdigest() != PIN
    ):
        raise ValueError("changed disposition profile")
    for name in ("lost", "insert", "commit"):
        pair = refs[name]
        row = read_record(work.folder, pair["observation"], work.snapshot)
        check = read_record(work.folder, pair["verification"], work.snapshot)
        kind = "sqlite-reopen" if name == "lost" else "sqlite-cut"
        fixture = expected() if name == "lost" else expected_cut(name)
        if (
            row["scope"]["kind"] != kind + "-v1"
            or check["scope"]["kind"] != kind + "-check-v1"
            or any(x["scope"]["project"] != "ozmaos" for x in (row, check))
            or check["scope"]["parents"].get(pair["observation"]) != row["digest"]
            or check["result"]["verified"] is not True
            or check["result"]["bridge_qualified"] is not False
            or digest(row["result"]["evidence"]) != digest(fixture)
        ):
            raise ValueError("changed recovery evidence")
    required = dict(
        lost_reply="committed",
        after_head_advance="committed",
        changed_body="conflict",
        changed_precondition="conflict",
        other_owner="unknown",
        other_authority="unknown",
        new_generation="unknown",
        insert_before="unknown",
        commit_before="unknown",
        insert_after="committed",
        commit_after="committed",
    )
    if (
        report["decisions"] != required
        or report["profile"] != PIN
        or report["scope"] != "SQLite fixture only"
        or report["approval"] is not None
        or any(
            report[k] is not False
            for k in ("dispatch_authorized", "live_handover", "retry_authorized")
        )
    ):
        raise ValueError("unsupported disposition")
    return dict(
        verified=True,
        cases=len(required),
        ods_qualified=False,
        remote_tested=False,
        retry_authorized=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, entries, sdk, git):
    d4 = entries.get(PREFIX + "D4", {})
    if d4.get("stage") != "evidence_review" or not d4.get("sqlite_cuts"):
        return
    refs = {
        name: {k: row[k] for k in ("observation", "verification")}
        for name, row in {"lost": d4, **d4["sqlite_cuts"]}.items()
    }
    parents = [key for pair in refs.values() for key in pair.values()]
    if not all(key in work.results for key in parents):
        return
    scope = [refs, CURRENT, PIN, sha256(Path(__file__).read_bytes()).hexdigest()]
    key = work.add(
        "ozmaos",
        "disposition-review-v1",
        scope,
        lambda: inspect({n: work.results[p["observation"]]["evidence"] for n, p in refs.items()}),
        parents=parents,
    )
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "disposition-check-v1",
        scope,
        lambda: verify(work, refs, work.results[key], sdk, git),
        parents=[key, *parents],
    )
    if check not in work.results or work.results[check]["verified"] is not True:
        return
    for phase in ("D6", "D9"):
        row = entries.get(PREFIX + phase, {})
        if (
            row.get("stage") in ("adapter_required", "evidence_review")
            and "qualification_review" in row
        ):
            row["disposition_review"] = dict(
                observation=key,
                verification=check,
                scope="SQLite fixture only",
                outstanding=row["qualification_review"]["open_cases"],
                ods_qualified=False,
            )
