"""Verify a single SDK plan range without changing live prerequisite decisions."""

from hashlib import sha256
import json
from pathlib import Path

from ozagia.core import dependency_evidence, implementation
from ozagia.core.connected_fixture import HANDOVER
from ozagia.core.migration_delivery import BASE, original
from ozagia.core.portfolio import _parse_plan
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import digest

PROJECT = "ozma-sdk-coherence"
PLAN = "interface-intent"
PREFIX = PROJECT + ":" + PLAN + ":"
TASK = PREFIX + "IQ"
DOC = "docs/interface-intent-plan.md"
SOURCE = "764eb4d1732c388805d885dd53d98fc390037bccae267511346610718f8682f1"
PRODUCT = "6c9adbe074112bf3b66a68cf3d26266ec3a42d967b436eb36e493d1b167dd3dd"
KIND = "intent-range-proposal-v1"
CHECK = "intent-range-verification-v1"
LIMITS = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def require(ok):
    if not ok:
        raise ValueError("unbound interface intent review")


def propose(member, checked):
    require(
        member["revision"] == BASE
        and checked["task"] == TASK
        and checked["source"] == DOC
        and checked["line"] == 43
        and checked["revision"] == BASE
    )
    return implementation.propose_ranges(checked, member, original, column=2)


def verify(member, graph, proposal):
    require(
        member["revision"] == BASE
        and proposal["task"] == TASK
        and proposal["approval"] is None
        and proposal["base"] == SOURCE
        and proposal["changes"] == {"I3–I5": ["I3", "I4", "I5"]}
    )
    index = {t["id"]: t for t in graph["tasks"]}
    require(len(index) == len(graph["tasks"]))
    edges = {k: [] for k in index}
    for e in graph["edges"]:
        if e["kind"] == "depends_on":
            edges[e["from"]].append(e["to"])
    check = implementation.verify_ranges(proposal, member, original, index, edges, column=2)
    require(check["verified"] and edges[TASK] == [PREFIX + "T3"])
    raw = original(Path(member["root"]), "cat-file", "blob", BASE + ":" + DOC)
    lines = raw.decode().splitlines(True)
    require(
        len(lines[42].split("|")) == 6 and lines[42].startswith("| IQ | I3–I5, T3, Q1/Q2 readers |")
    )
    lines[42] = proposal["replacement"]
    text = "".join(lines)
    require(sha256(text.encode()).hexdigest() == PRODUCT)
    rows, rejected = _parse_plan(PROJECT, dict(id=PLAN, path=DOC), text)
    require(
        not rejected
        and len(rows) == 12
        and {r["id"] for r in rows} == {k for k in index if k.startswith(PREFIX)}
    )
    for row in rows:
        expected = index[row["id"]]
        needs = (
            ["I3", "I4", "I5", "T3", "Q1/Q2 readers"] if row["id"] == TASK else expected["needs"]
        )
        require(
            row["needs"] == needs
            and all(row[k] == expected[k] for k in ("owner", "summary", "line", "status"))
        )
    return dict(
        status="review_required",
        task=TASK,
        product=PRODUCT,
        targets=check["targets"],
        retained=["T3", "Q1/Q2 readers"],
        scope="private plan reimport only",
        **LIMITS,
    )


def scope():
    return [SOURCE, PRODUCT, digest(Path(__file__).read_text())]


def register(work, stages, member, graph):
    if work.snapshot not in HANDOVER or TASK not in stages["requirements"]:
        return
    parent = stages["requirements"][TASK]["check"]
    if parent not in work.results:
        return
    key = work.add(
        PROJECT, KIND, scope(), lambda: propose(member, work.results[parent]), parents=[parent]
    )
    if key not in work.results:
        return
    check = work.add(
        PROJECT, CHECK, scope(), lambda: verify(member, graph, work.results[key]), parents=[key]
    )
    if check in work.results:
        stages["intent_review"] = dict(proposal=key, verification=check, **work.results[check])


def audit(state, graph, impl, queue, read):
    link = queue.get("intent_review")
    if graph["snapshot_digest"] not in HANDOVER:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("intent_review")))
    parent = impl["requirements"][TASK]["check"]
    a, b = link["proposal"], link["verification"]
    checked = read(parent, "requirement-check-v1")
    row, check = read(a, KIND), read(b, CHECK)
    require(
        row["scope"]["parents"] == {parent: checked["digest"]}
        and check["scope"]["parents"] == {a: row["digest"]}
        and all(
            r["scope"]["project"] == PROJECT and r["scope"]["inputs"] == digest(scope())
            for r in (row, check)
        )
    )
    (member,) = [m for m in graph["members"] if m["id"] == PROJECT]
    require(digest(propose(member, checked["result"])) == row["digest"])
    result = verify(member, graph, row["result"])
    require(
        digest(result) == check["digest"]
        and digest(link) == digest(dict(proposal=a, verification=b, **result))
    )
    report = json.loads(_read(state, "dependency-evidence.json"), object_pairs_hook=_unique)
    projects = {t["project"] for t in graph["tasks"] if t.get("unknown_dependencies")}
    projects.update(
        e["to"].split(":")[0]
        for e in graph["edges"]
        if e["kind"] == "impacts" and e.get("state") == "unresolved"
    )
    members = [m for m in graph["members"] if m["id"] in projects]
    rows = []
    impacts = []
    for key, m in zip(report["records"], members, strict=True):
        item = read(key, "dependency-evidence-v1")
        require(
            item["scope"]["project"] == m["id"]
            and item["scope"]["inputs"] == digest(m["revision"])
            and item["scope"]["parents"] == {}
            and item["digest"] == digest(dependency_evidence.trace(m, graph, original))
        )
        rows.extend(item["result"]["prerequisites"])
        impacts.extend(item["result"]["impacts"])
    expected = dict(
        snapshot=graph['snapshot_digest'],
        records=report["records"],
        prerequisites=rows,
        impacts=impacts,
        approval=None,
        dispatch_authorized=False,
    )
    require(len(rows) == 73 and len(impacts) == 1 and digest(expected) == digest(report))
    return digest(expected)
