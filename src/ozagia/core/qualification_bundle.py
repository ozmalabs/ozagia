"""Assemble partial D12 evidence without inferring provider or release qualification."""

from ozagia.core.bootstrap_review import read_record
from ozagia.core.plan_evidence import PINS
from ozagia.core.qualification_review import PREFIX, EXPECTED
from ozagia.core.sdk_evidence import CURRENT
from ozagia.core.work_generation import digest

TASK = PREFIX + "D12"
OS = PINS["ozmaos"][1]
TYPES = {
    "D1–D2": ("roadmap-comparison-v1", "roadmap-check-v1"),
    "D4": ("sqlite-reopen-v1", "sqlite-reopen-check-v1"),
    "insert": ("sqlite-cut-v1", "sqlite-cut-check-v1"),
    "commit": ("sqlite-cut-v1", "sqlite-cut-check-v1"),
    "shared": ("rust-storage-v1", "rust-storage-check-v1"),
    **{p: ("rust-storage-v1", "rust-slice-check-v1") for p in ("D3", "D5", "D8")},
    **{p: ("mean-reference-v1", "mean-check-v1") for p in ("D7", "D10")},
}
GAPS = [
    "pinned reference hosts and policy revision",
    "native, ODS and remote measurements",
    "resource budgets and recovery lag",
    "backup, restore and downgrade drill",
    "owner qualification",
]


def collect(entries):
    refs = {}
    for label in TYPES:
        d4 = entries.get(PREFIX + "D4", {})
        if label in ("insert", "commit"):
            row = d4.get("sqlite_cuts", {}).get(label, {})
        elif label == "shared":
            row = d4.get("shared_vectors", {})
        else:
            row = entries.get(PREFIX + label, {})
        if not row.get("verification") or not row.get("observation"):
            return None
        refs[label] = {k: row[k] for k in ("observation", "verification")}
    return refs


def assemble(snapshot, refs, results, matrix):
    ids = sorted({key for pair in refs.values() for key in pair.values()})
    return dict(
        snapshot=snapshot,
        task=TASK,
        revisions={"ozmaos": OS, "ozma-sdk": CURRENT},
        references=refs,
        digests={k: digest(results[k]) for k in ids},
        open_cases=sorted(results[matrix]),
        unique_observations=len({p["observation"] for p in refs.values()}),
        missing=GAPS,
        scope="offline reference evidence only",
        qualified=False,
        approval=None,
        dispatch_authorized=False,
    )


def verify(folder, snapshot, key, matrix, review, requirement):
    def read(k, kind):
        row = read_record(folder, k, snapshot)
        if row["scope"]["project"] != "ozmaos" or row["scope"]["kind"] != kind:
            raise ValueError("wrong qualification record")
        return row

    parent = read(key, "qualification-bundle-v1")
    bundle = parent["result"]
    refs = bundle["references"]
    if (
        refs.keys() != TYPES.keys()
        or bundle["task"] != TASK
        or bundle["snapshot"] != snapshot
        or bundle["revisions"] != {"ozmaos": OS, "ozma-sdk": CURRENT}
        or bundle["qualified"] is not False
        or bundle["approval"] is not None
        or bundle["dispatch_authorized"] is not False
        or bundle["missing"] != GAPS
        or bundle["scope"] != "offline reference evidence only"
    ):
        raise ValueError("invalid qualification claim")
    cases = read(matrix, "qualification-matrix-v1")
    mapping = read(review, "qualification-review-v1")
    task = read(requirement, "requirement-check-v1")
    expected = [f"Q{i:02d}" for i in range(1, len(EXPECTED) + 1)]
    if (
        task["result"]["task"] != TASK
        or task["result"]["revision"] != OS
        or mapping["scope"]["parents"].get(matrix) != cases["digest"]
        or mapping["result"]["verified"] is not True
        or mapping["result"]["qualified"] != []
        or sorted(cases["result"]) != expected
        or bundle["open_cases"] != expected
        or any(row["qualified"] is not False for row in cases["result"].values())
    ):
        raise ValueError("unbound qualification inventory")
    pins = {}
    for label, (kind, verifier) in TYPES.items():
        pair = refs[label]
        obs = read(pair["observation"], kind)
        check = read(pair["verification"], verifier)
        result = check["result"]
        data = obs["result"]
        if label not in ("D1–D2", "D7", "D10") and data["revision"] != OS:
            raise ValueError("wrong OS revision")
        if (
            check["scope"]["parents"].get(pair["observation"]) != obs["digest"]
            or result["verified"] is not True
            or any(
                x["approval"] is not None or x["dispatch_authorized"] is not False
                for x in (data, result)
            )
            or result.get("acceptance") is not None
            or result.get("ods_qualified", False) is not False
            or result.get("bridge_qualified", False) is not False
        ):
            raise ValueError("unverified reference")
        if label in ("D3", "D4", "D5", "D8") and pair != mapping["result"]["related_only"].get(
            label
        ):
            raise ValueError("wrong matrix reference")
        if label in ("D7", "D10") and (
            data["phase"] != label or data["revision"] != CURRENT or result["mismatches"] != []
        ):
            raise ValueError("wrong synthetic reference")
        if label in ("insert", "commit") and result["cut"] != label:
            raise ValueError("wrong recovery cut")
        if label == "D1–D2" and (data["current"] != CURRENT or result["qualified"] != []):
            raise ValueError("wrong SDK comparison")
        if label in ("D3", "D5", "D8") and pair["observation"] != refs["shared"]["observation"]:
            raise ValueError("split shared run")
        pins[pair["observation"]] = obs["digest"]
        pins[pair["verification"]] = check["digest"]
    if (
        bundle["unique_observations"] != 7
        or len(pins) != 17
        or pins != bundle["digests"]
        or parent["scope"]["parents"]
        != {**pins, matrix: cases["digest"], review: mapping["digest"], requirement: task["digest"]}
    ):
        raise ValueError("changed bundle lineage")
    return dict(
        verified=True,
        unique_observations=7,
        checks=10,
        open_cases=expected,
        qualified=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, entries):
    row = entries.get(TASK, {})
    refs = collect(entries)
    if not refs or row.get("stage") != "adapter_required" or "qualification_review" not in row:
        return
    matrix = row["qualification_review"]["matrix"]
    review = row["qualification_review"]["verification"]
    parents = sorted(
        {key for pair in refs.values() for key in pair.values()} | {matrix, review, row["check"]}
    )
    if not all(k in work.results for k in parents):
        return
    scope = [TASK, refs, GAPS]
    key = work.add(
        "ozmaos",
        "qualification-bundle-v1",
        scope,
        lambda: assemble(work.snapshot, refs, work.results, matrix),
        parents=parents,
    )
    row.update(observation=key, stage="bundle_" + work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "qualification-bundle-check-v1",
        scope,
        lambda: verify(work.folder, work.snapshot, key, matrix, review, row["check"]),
        parents=[key],
    )
    row.update(verification=check, stage="verification_" + work.records[check]["status"])
    if check in work.results and work.results[check]["verified"] is True:
        row.update(stage="evidence_review", outstanding=GAPS, ods_qualified=False)
