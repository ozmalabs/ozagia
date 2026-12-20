"""Index qualification obligations separately from related reference evidence."""

from hashlib import sha256
import re

from ozagia.core.bootstrap_review import read_record
from ozagia.core.plan_evidence import project_files
from ozagia.core.work_generation import digest

SOURCE = "docs/ozmads-implementation-plan.md"
PREFIX = "ozmaos:ozmads:"
EXPECTED = (
    "D1–D2",
    "D3",
    "D3 D10",
    "D4",
    "D5",
    "D6 D9",
    "D7",
    "D8",
    "D9",
    "D10",
    "D10",
    "D11",
    "D12 D13",
)
KINDS = {
    "D3": "rust-slice-check-v1",
    "D4": "sqlite-reopen-check-v1",
    "D5": "rust-slice-check-v1",
    "D8": "rust-slice-check-v1",
}


def matrix(raw, criteria):
    if sha256(raw).hexdigest() != criteria["digest"]:
        raise ValueError("changed qualification plan")
    lines = raw.decode().splitlines()
    (start,) = [i for i, line in enumerate(lines) if line == "## Qualification matrix"]
    table = lines[start + 2 :]
    if table[:2] != ["| ID | Test or fault | Required observation | Gate |", "|---|---|---|---|"]:
        raise ValueError("changed qualification columns")
    rows = {}
    for line_no, line in enumerate(table[2:], start + 5):
        if not line:
            break
        key, fault, observation, gate = line.removeprefix("| ").removesuffix(" |").split(" | ")
        if key != f"Q{len(rows) + 1:02d}" or not fault or not observation:
            raise ValueError("missing qualification row")
        labels = gate.split(", ") if gate != "D12–D13" else ["D12", "D13"]
        tasks = [PREFIX + ("D1–D2" if label == "D2" else label) for label in labels]
        if any(t not in criteria["sections"] for t in tasks):
            raise ValueError("unbound qualification target")
        rows[key] = dict(
            line=line_no, fault=fault, required=observation, gate=gate, tasks=tasks, qualified=False
        )
    if len(rows) != 13:
        raise ValueError("incomplete qualification matrix")
    return rows


def verify(raw, rows):
    lines = raw.decode().splitlines()
    actual = [i for i, line in enumerate(lines, 1) if re.match(r"^\| Q\d+ \|", line)]
    if len(actual) != len(EXPECTED) or len(rows) != len(EXPECTED):
        raise ValueError("unexpected matrix inventory")
    by_task = {}
    for i, (line, labels) in enumerate(zip(actual, EXPECTED, strict=True), 1):
        key = f"Q{i:02d}"
        row = rows[key]
        targets = [PREFIX + label for label in labels.split()]
        gate = {1: "D2", 13: "D12–D13"}.get(i, labels.replace(" ", ", "))
        if (
            row["line"] != line
            or row["tasks"] != targets
            or row["qualified"] is not False
            or row["gate"] != gate
            or lines[line - 1] != f"| {key} | {row['fault']} | {row['required']} | {gate} |"
        ):
            raise ValueError("changed qualification mapping")
        for task in targets:
            by_task.setdefault(task, []).append(key)
    return by_task


def reconcile(work, member, git, key, criteria, refs):
    def read(k, kind):
        row = read_record(work.folder, k, work.snapshot)
        if (
            row["scope"]["project"] != "ozmaos"
            or row["scope"]["kind"] != kind
            or row["digest"] != digest(work.results[k])
        ):
            raise ValueError("unbound qualification evidence")
        return row

    plan = read(criteria, "plan-criteria-v1")["result"]
    raw = project_files(member, [SOURCE], git)[SOURCE]
    if sha256(raw).hexdigest() != plan["digest"] or plan["revision"] != member["revision"]:
        raise ValueError("changed plan pin")
    inventory = read(key, "qualification-matrix-v1")
    if inventory["scope"]["parents"] != {criteria: digest(plan)}:
        raise ValueError("changed matrix parent")
    mapping = verify(raw, inventory["result"])
    for phase, ref in refs.items():
        row = read(ref["verification"], KINDS[phase])
        observation = read(
            ref["observation"], "sqlite-reopen-v1" if phase == "D4" else "rust-storage-v1"
        )
        result = row["result"]
        if (
            result["verified"] is not True
            or result["approval"] is not None
            or result["dispatch_authorized"] is not False
            or result["acceptance"] is not None
            or row["scope"]["parents"].get(ref["observation"]) != observation["digest"]
            or observation["result"]["revision"] != member["revision"]
        ):
            raise ValueError("invalid reference evidence")
        if phase != "D4":
            from ozagia.core.rust_storage_review import EXTRA, PREFIX as rust_prefix

            if (
                set(result["tests"]) != {rust_prefix + t for t in EXTRA[phase]}
                or result["ods_qualified"] is not False
            ):
                raise ValueError("wrong reference suite")
        elif result["bridge_qualified"] is not False:
            raise ValueError("unexpected bridge credit")
    return dict(
        verified=True,
        by_task=mapping,
        related_only=refs,
        qualified=[],
        approval=None,
        dispatch_authorized=False,
    )


def register(work, member, git, job, stages):
    parent = job["criteria"]
    if parent not in work.results:
        return
    scope = [member["revision"], SOURCE, EXPECTED]
    key = work.add(
        "ozmaos",
        "qualification-matrix-v1",
        scope,
        lambda: matrix(project_files(member, [SOURCE], git)[SOURCE], work.results[parent]),
        parents=[parent],
    )
    job["matrix"] = key
    if key not in work.results:
        return
    entries = stages["requirements"]
    refs = {}
    for phase in KINDS:
        entry = entries.get(PREFIX + phase, {})
        if entry.get("stage") != "evidence_review" or entry.get("verification") not in work.results:
            continue
        refs[phase] = {field: entry[field] for field in ("observation", "verification")}
    check = work.add(
        "ozmaos",
        "qualification-review-v1",
        [scope, refs],
        lambda: reconcile(work, member, git, key, parent, refs),
        parents=[key, parent, *[v["verification"] for v in refs.values()]],
    )
    job["matrix_check"] = check
    if check in work.results:
        for task, ids in work.results[check]["by_task"].items():
            if task in entries:
                entries[task]["qualification_review"] = dict(
                    matrix=key, verification=check, open_cases=ids, qualified=False
                )
