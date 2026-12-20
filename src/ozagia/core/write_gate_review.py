"""Trace the graph write gate to pinned plan rows without assigning authority."""

from hashlib import sha256
from pathlib import Path

from ozagia.core.work_generation import digest

PREFIX = "ozagia:ozagia-ui-001:"
REV = "1cfe6adfc81e6405b35d9d700b011cc634e09fac"
SOURCE = "docs/ui/implementation-dag.md"
PLAN = "49686da6aa50af3770e3fb6dc5a840d3b003dc4b9f3948f290d27ee59ad5501b"
EXPECTED = {
    "G0": [],
    "R1": ["G0"],
    "R2": ["G0"],
    "D1": ["G0", "R1", "R2"],
    "D5": ["R1"],
    "D6": ["D5"],
    "G2": ["D1", "D5", "D6"],
}
LINES = {"G0": 150, "R1": 151, "R2": 152, "D1": 157, "D5": 162, "D6": 163, "G2": 165}


def source(member, git):
    (plan,) = [p for p in member["plans"] if p["id"] == "ozagia-ui-001"]
    if member["id"] != "ozagia" or member["revision"] != REV or plan["digest"] != PLAN:
        raise ValueError("unreviewed migration plan")
    raw = git(Path(member["root"]), "show", REV + ":" + SOURCE)
    if sha256(raw).hexdigest() != PLAN:
        raise ValueError("changed migration plan")
    return raw.decode().splitlines()


def trace(graph, lines):
    rows = {}
    pending = [PREFIX + "G2"]
    while pending:
        key = pending.pop()
        if key in rows:
            continue
        if not key.startswith(PREFIX) or key[len(PREFIX) :] not in EXPECTED:
            raise ValueError("unexpected dependency")
        (task,) = [t for t in graph["tasks"] if t["id"] == key]
        local = task["local_id"]
        if (
            key != PREFIX + local
            or task["project"] != "ozagia"
            or task["plan"] != "ozagia-ui-001"
            or task["source"] != SOURCE
            or task["source_revision_state"] != "current"
            or task["line"] != LINES[local]
        ):
            raise ValueError("unbound task")
        cells = [c.strip() for c in lines[task["line"] - 1].strip("|").split("|")]
        if (
            len(cells) != 6
            or cells[:3] != ["**" + local + "**", task["status"], task["summary"]]
            or cells[4] != (", ".join(task["needs"]) or "—")
        ):
            raise ValueError("plan row mismatch")
        targets = [
            e["to"] for e in graph["edges"] if e["kind"] == "depends_on" and e["from"] == key
        ]
        if sorted(targets) != sorted(PREFIX + x for x in task["needs"]):
            raise ValueError("dependency mismatch")
        rows[key] = dict(
            line=task["line"],
            status=task["status"],
            summary=task["summary"],
            proof_text=cells[3],
            dependencies=sorted(targets),
            ci=dict(task["ci"]),
            readiness=task["readiness"],
            owner=task["owner"],
        )
        pending.extend(targets)
    return dict(
        snapshot=graph["snapshot_digest"],
        revision=REV,
        source=SOURCE,
        plan_digest=PLAN,
        direction=lines[120],
        direction_line=121,
        rows=rows,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def verify(graph, lines, record):
    if (
        record["snapshot"] != graph["snapshot_digest"]
        or record["revision"] != REV
        or record["source"] != SOURCE
        or record["plan_digest"] != PLAN
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
        or record["live_handover"] is not False
        or record["direction_line"] != 121
        or lines[120] != record["direction"]
        or not lines[120].startswith("Migrate Ozagia entirely to Rust in dependency order.")
        or not lines[120].endswith(
            "Keep legacy Python as a compatibility implementation only until each Rust subsystem passes parity, security, test, packaging and rollback gates."
        )
        or set(record["rows"]) != {PREFIX + k for k in EXPECTED}
    ):
        raise ValueError("unbound direction or gate")
    missing = []
    for local, needs in EXPECTED.items():
        key = PREFIX + local
        row = record["rows"][key]
        (task,) = [t for t in graph["tasks"] if t["id"] == key]
        if (
            row["dependencies"] != sorted(PREFIX + x for x in needs)
            or task["needs"] != needs
            or row["line"] != LINES[local]
            or any(
                row[k] != task[k] for k in ("line", "readiness", "status", "summary", "ci", "owner")
            )
            or not lines[LINES[local] - 1].startswith(
                f"| **{local}** | {row['status']} | {row['summary']} | {row['proof_text']} | {', '.join(needs) or '—'} |"
            )
        ):
            raise ValueError("changed prerequisite evidence")
        if row["ci"]["state"] == "unknown":
            missing.append(key)
    return dict(
        verified=True,
        scope="documented migration direction and prerequisite references only",
        gate=PREFIX + "G2",
        direct=[PREFIX + x for x in EXPECTED["G2"]],
        missing_ci=missing,
        acceptance=None,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, graph, members, git, rows):
    entry = rows.get(PREFIX + "G0")
    member = members.get("ozagia")
    if not entry or entry["stage"] != "adapter_required" or not member or member["revision"] != REV:
        return
    scope = [REV, PLAN, digest(EXPECTED)]
    key = work.add(
        "ozagia",
        "write-gate-trace-v1",
        scope,
        lambda: trace(graph, source(member, git)),
        parents=[entry["check"]],
    )
    entry.update(observation=key, stage="trace_" + work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        "ozagia",
        "write-gate-check-v1",
        scope,
        lambda: verify(graph, source(member, git), work.results[key]),
        parents=[key],
    )
    entry.update(verification=check, stage="verification_" + work.records[check]["status"])
    if check in work.results and work.results[check]["verified"] is True:
        entry.update(
            stage="evidence_review",
            write_gate=work.results[check]["gate"],
            missing_ci=work.results[check]["missing_ci"],
        )
