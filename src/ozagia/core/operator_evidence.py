"""Aggregate only reviewed offline outcomes. Never infer live metrics or rollout authority."""

from collections import Counter

from ozagia.core.bootstrap_review import read_record
from ozagia.core.qualification_bundle import GAPS
from ozagia.core.qualification_review import PREFIX
from ozagia.core.work_generation import digest

KINDS = {
    "D7": ("mean-reference-v1", "mean-check-v1"),
    "D10": ("mean-reference-v1", "mean-check-v1"),
    "writes": ("disposition-review-v1", "disposition-check-v1"),
    "D12": ("qualification-bundle-v1", "qualification-bundle-check-v1"),
}
OPEN = [f"Q{i:02d}" for i in range(1, 14)]
LIMITS = [
    "public client/provider interoperability",
    "live lease and delivery metrics",
    "provider deployment and incident runbooks",
]


def summarize(data):
    counts = Counter()
    provisional = 0
    for phase in ("D7", "D10"):
        for case in data[phase]["results"].values():
            if case["status"] not in ("complete", "incomplete", "partial", "unknown", "refused"):
                raise ValueError("unexpected coverage label")
            counts[case["status"]] += 1
            provisional += case.get("final") is False
    writes = Counter(data["writes"]["decisions"].values())
    if not set(writes) <= {"committed", "conflict", "unknown"}:
        raise ValueError("unexpected disposition label")
    return dict(
        scope="offline examples only",
        coverage=dict(counts),
        provisional=provisional,
        write_examples=dict(writes),
        live_metrics=None,
        rollout="blocked",
        open_cases=list(OPEN),
        missing=list(GAPS),
        retry_authorized=False,
        release_authorized=False,
        live_handover=False,
        approval=None,
        dispatch_authorized=False,
    )


def validate(data, checks, report):
    for name in KINDS:
        obs, check = data[name], checks[name]
        if (
            check["verified"] is not True
            or check["acceptance"] is not None
            or any(
                row["approval"] is not None
                or row["dispatch_authorized"] is not False
                or any(
                    row.get(k, False) is not False
                    for k in (
                        "qualified",
                        "ods_qualified",
                        "retry_authorized",
                        "remote_tested",
                        "release_authorized",
                        "live_handover",
                    )
                )
                for row in (obs, check)
            )
        ):
            raise ValueError("unverified or overclaimed evidence")
    for phase in ("D7", "D10"):
        from ozagia.core.measurement_review import verify

        if verify(phase, data[phase]) != checks[phase]:
            raise ValueError("changed measurement")
    decisions = data["writes"]["decisions"]
    for label, names in {
        "committed": ("lost_reply", "after_head_advance", "insert_after", "commit_after"),
        "conflict": ("changed_body", "changed_precondition"),
        "unknown": (
            "other_owner",
            "other_authority",
            "new_generation",
            "insert_before",
            "commit_before",
        ),
    }.items():
        if any(decisions.get(name) != label for name in names):
            raise ValueError("changed write example")
    if (
        len(decisions) != 11
        or data["D12"]["open_cases"] != OPEN
        or checks["D12"]["open_cases"] != OPEN
        or data["D12"]["missing"] != GAPS
        or checks["writes"]["cases"] != 11
        or data["writes"]["scope"] != "SQLite fixture only"
    ):
        raise ValueError("incomplete release evidence")
    expected = dict(
        scope="offline examples only",
        coverage=dict(complete=7, incomplete=1, partial=1, unknown=2, refused=1),
        provisional=2,
        write_examples=dict(committed=4, conflict=2, unknown=5),
        live_metrics=None,
        rollout="blocked",
        open_cases=OPEN,
        missing=GAPS,
        retry_authorized=False,
        release_authorized=False,
        live_handover=False,
        approval=None,
        dispatch_authorized=False,
    )
    if digest(report) != digest(expected):
        raise ValueError("changed or unbounded operator report")
    return dict(
        verified=True,
        scope="offline report consistency",
        release_authorized=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def reconcile(work, refs, key):
    data, checks, parents = {}, {}, {}
    for name, (kind, verifier) in KINDS.items():
        obs, check = refs[name]
        for identity, expected, target in ((obs, kind, data), (check, verifier, checks)):
            row = read_record(work.folder, identity, work.snapshot)
            if row["scope"]["project"] != "ozmaos" or row["scope"]["kind"] != expected:
                raise ValueError("wrong operator input")
            if target is checks and row["scope"]["parents"].get(obs) != parents[obs]:
                raise ValueError("unbound operator input")
            parents[identity] = row["digest"]
            target[name] = row["result"]
    record = read_record(work.folder, key, work.snapshot)
    if (
        record["scope"]["parents"] != parents
        or record["scope"]["kind"] != "operator-summary-v1"
        or record["scope"]["project"] != "ozmaos"
        or len(parents) != 8
    ):
        raise ValueError("changed operator lineage")
    return validate(data, checks, record["result"])


def register(work, entries):
    if not all(
        entries.get(PREFIX + p, {}).get("stage") == "evidence_review" for p in ("D7", "D10", "D12")
    ):
        return
    rows = {p: entries.get(PREFIX + p, {}) for p in ("D7", "D10", "D12")}
    rows["writes"] = entries.get(PREFIX + "D9", {}).get("disposition_review", {})
    if any(
        row.get(k) not in work.results
        for row in rows.values()
        for k in ("observation", "verification")
    ):
        return
    refs = {p: [row["observation"], row["verification"]] for p, row in rows.items()}
    scope = [refs, OPEN, GAPS, LIMITS]
    key = work.add(
        "ozmaos",
        "operator-summary-v1",
        scope,
        lambda: summarize({p: work.results[pair[0]] for p, pair in refs.items()}),
        parents=[k for pair in refs.values() for k in pair],
    )
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "operator-summary-check-v1",
        scope,
        lambda: reconcile(work, refs, key),
        parents=[key],
    )
    if check not in work.results or work.results[check]["verified"] is not True:
        return
    for phase, gaps in [("D11", LIMITS), ("D13", GAPS)]:
        row = entries.get(PREFIX + phase, {})
        if row.get("stage") == "adapter_required" and "qualification_review" in row:
            row.update(
                observation=key,
                verification=check,
                stage="evidence_review",
                scope="offline report only",
                outstanding=list(gaps),
                ods_qualified=False,
                release_authorized=False,
            )
