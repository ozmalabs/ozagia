"""Reconcile a reviewed UI plan delivery with its original portfolio proposals."""

import graphlib
from hashlib import sha256
from pathlib import Path

from ozagia.core.connected_fixture import HANDOVER, V76 as V76
from ozagia.core.migration_delivery import original
from ozagia.core.portfolio import _parse_plan
from ozagia.core.proposal_reconciliation import DOC, PLAN, replay
from ozagia.core.work_generation import digest

BASE = "0898902e610659ccb074d8ca5fc6805b24b73c29"
COMMIT = "c06f2c3df386a1c9798ef7ccf6e63131bab1e54c"
TREE = "34619bcbe0385fee796e058169f0b365d7093f52"
PIN = "1cfe6adfc81e6405b35d9d700b011cc634e09fac"
FIX = "69f773ff4821e7b109e7bc27df45c4e29ac62527"
KIND = "ui-plan-delivery-v1"
RESTORED = {"B-bridge", "I0o", "O3-auth-residual", "O3-view-route"}


def require(ok):
    if not ok:
        raise ValueError("unbound UI plan delivery")


def parse(text):
    return _parse_plan("ozagia", dict(id="ozagia-ui-001", path=DOC), text)


def edges(tasks):
    ids = {t["id"] for t in tasks}
    require(len(ids) == len(tasks))
    sorter = graphlib.TopologicalSorter()
    result = set()
    for row in tasks:
        targets = [PLAN + ":" + name for name in row["needs"] if PLAN + ":" + name in ids]
        require(len(targets) == len(set(targets)))
        sorter.add(row["id"], *targets)
        result.update((row["id"], target) for target in targets)
    sorter.prepare()
    return result


def reconstruct(parent, pre_fix, pinned, candidate):
    """Carry only exact anchored corrections and reviewed edits across the fork."""
    before, rejected = parse(parent)
    lines = parent.splitlines(True)
    baseline = pinned.splitlines(True)
    fixes = {
        i for i, (a, b) in enumerate(zip(pre_fix.splitlines(True), baseline, strict=True)) if a != b
    }
    require(len(fixes) == 4 and fixes == {r["line"] - 1 for r in rejected})
    prior = pre_fix.splitlines(True)
    for n in fixes:
        require(n < len(lines) and lines[n] == prior[n])
        lines[n] = baseline[n]
    restored, bad = parse("".join(lines))
    require(
        not bad and {t["local_id"] for t in restored} - {t["local_id"] for t in before} == RESTORED
    )
    changes = 0
    for n, (old, new) in enumerate(zip(baseline, candidate.splitlines(True), strict=True)):
        if old == new:
            continue
        left, right = old.split("|"), new.split("|")
        require(
            n < len(lines)
            and lines[n] == old
            and len(left) == len(right) == 8
            and left[:5] == right[:5]
            and left[6:] == right[6:]
        )
        lines[n] = new
        changes += 1
    require(changes == 10)
    text = "".join(lines)
    final, bad = parse(text)
    require(not bad and len(restored) == len(final) == 58)
    old_edges, new_edges = edges(restored), edges(final)
    require(old_edges <= new_edges and len(old_edges) == 82 and len(new_edges) == 122)
    return text, sorted(new_edges - old_edges)


def inspect(member, batch, proof):
    require(
        member["id"] == "ozagia"
        and member["revision"] == PIN
        and member["observed"]["head"] == PIN
        and member["observed"]["state"] == "clean"
        and batch["verified"] is proof["verified"] is True
        and batch["approval"] is proof["approval"] is proof["acceptance"] is None
        and batch["dispatch_authorized"] is proof["dispatch_authorized"] is False
        and set(batch["plans"]) == {PLAN}
    )
    plan = batch["plans"][PLAN]
    require(plan["path"] == DOC and plan["revision"] == PIN and plan["project"] == "ozagia")
    root = Path(member["root"])
    require(
        original(root, "show", "-s", "--format=%P %T", COMMIT).split()
        == [BASE.encode(), TREE.encode()]
    )
    require(
        original(
            root,
            "diff-tree",
            "--no-commit-id",
            "--name-status",
            "-r",
            "--no-renames",
            "-z",
            BASE,
            COMMIT,
        )
        == b"M\0" + DOC.encode() + b"\0"
    )

    def blob(rev):
        return original(root, "show", rev + ":" + DOC).decode()

    pinned = blob(PIN)
    require(pinned == blob(FIX) and sha256(pinned.encode()).hexdigest() == plan["base"])
    candidate = replay(pinned, plan["diff"], DOC, True)
    require(
        sha256(candidate.encode()).hexdigest() == plan["candidate_sha256"] == proof["files"][DOC]
    )
    text, added = reconstruct(blob(BASE), blob(FIX + "^"), pinned, candidate)
    require(
        text == blob(COMMIT)
        and [list(x) for x in added] == sorted(batch["proposed_edges"])
        and proof["plan_edits"] == 10
        and proof["proposed_edges"] == len(added)
    )
    return dict(
        commit=COMMIT,
        parent=BASE,
        tree=TREE,
        content=sha256(text.encode()).hexdigest(),
        restored=sorted(RESTORED),
        tasks=58,
        edges=122,
        added=len(added),
        verified=True,
        scope="supervised branch only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, stages, member):
    parents = [stages.get("combined_ranges"), stages.get("proposal_reconciliation")]
    if work.snapshot not in HANDOVER or not all(k in work.results for k in parents):
        return
    key = work.add(
        "ozagia",
        KIND,
        [COMMIT, TREE, digest(Path(__file__).read_text())],
        lambda: inspect(member, *(work.results[k] for k in parents)),
        parents=parents,
    )
    if key in work.results:
        stages["plan_delivery"] = dict(work.results[key], record=key)


def audit(graph, impl, queue, read):
    link = queue.get("plan_delivery")
    require(link == impl.get("plan_delivery"))
    if graph["snapshot_digest"] not in HANDOVER:
        require(link is None)
        return
    require(isinstance(link, dict))
    record = read(link["record"], KIND)
    a, b = impl["combined_ranges"], impl["proposal_reconciliation"]
    batch, proof = read(a, "combined-ranges-v1"), read(b, "proposal-reconciliation-v1")
    require(
        record["scope"]["parents"] == {a: batch["digest"], b: proof["digest"]}
        and proof["scope"]["parents"][a] == batch["digest"]
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozagia"]
    result = inspect(member, batch["result"], proof["result"])
    require(
        digest(result) == record["digest"]
        and digest(link) == digest(dict(result, record=link["record"]))
    )
