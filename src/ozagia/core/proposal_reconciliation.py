"""Replay the reviewed portfolio's patches in memory against immutable source blobs."""

from hashlib import sha256
from pathlib import Path
import re

from ozagia.core.bootstrap_review import read_record
from ozagia.core.work_generation import digest

PLAN = "ozagia:ozagia-ui-001"
DOC = "docs/ui/implementation-dag.md"
RENAME = "ozma-sdk-coherence:sdk-coherence-01:C0"
MEDIA = "ozma-media:media-fulfilment:"
FILES = {
    "Phase0": "test_routing/test_formats.py",
    "Phase2": "controller/test_media_contracts.py",
    "Phase4": "controller/test_delivery_offers.py",
    "Phase6": "controller/test_media_workflow.py",
    "Phase8": "controller/test_media_delivery.py",
}
EVIDENCE = {"ozma-controller:parity:INV-1", "ozma-sdk:meta:G07", "ozma-sdk:meta:G08"}
TASKS = (
    {PLAN + ":" + t for t in "G3 D7 G4 I0k I0m O2 I0o I0s I1 I5".split()}
    | {RENAME}
    | {MEDIA + t for t in FILES}
    | EVIDENCE
)


def replay(text, patch, path, plan=False):
    lines = text.splitlines(True)
    diff = patch.splitlines(True)
    if diff[:2] != [
        "--- " + ("a/" if plan else "") + path + "\n",
        "+++ " + ("b/" if plan else "") + path + "\n",
    ]:
        raise ValueError("wrong patch target")
    out = []
    cursor = 0
    i = 2
    while i < len(diff):
        header = re.fullmatch(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", diff[i])
        if not header:
            raise ValueError("unexpected hunk")
        start, old, end, new = map(int, header.groups())
        if not cursor < start <= len(lines) or not old or not new:
            raise ValueError("overlapping hunk")
        out.extend(lines[cursor : start - 1])
        cursor = start - 1
        i += 1
        if len(out) != end - 1:
            raise ValueError("shifted target")
        while i < len(diff) and not diff[i].startswith("@@ "):
            op, body = diff[i][0], diff[i][1:]
            i += 1
            if op not in " +-":
                raise ValueError("unexpected operation")
            if op != "+":
                if cursor >= len(lines) or lines[cursor] != body:
                    raise ValueError("stale patch context")
                cursor += 1
            if op != "-":
                out.append(body)
        if cursor != start - 1 + old or len(out) != end - 1 + new:
            raise ValueError("wrong hunk length")
    result = "".join(out + lines[cursor:])
    if result == text:
        raise ValueError("empty change")
    return result


def fingerprint(text):
    return sha256(text.encode()).hexdigest()


def reconcile(work, refs, batch, members, git):
    def read(key, project, kind):
        row = read_record(work.folder, key, work.snapshot)
        scope = row["scope"]
        data = row["result"]
        if (
            scope["project"] != project
            or scope["kind"] != kind
            or data.get("approval") is not None
            or any(
                data.get(k, False) is not False
                for k in ("dispatch_authorized", "live_handover", "release_authorized")
            )
        ):
            raise ValueError("unexpected proposal authority or project")
        return row

    if set(refs) != TASKS:
        raise ValueError("incomplete review inventory")
    combined = read(batch, "ozagia", "combined-ranges-v1")
    bundle = combined["result"]
    plan = bundle["plans"][PLAN]
    pins = {}
    edits = {}
    edges = []
    files = {}
    links = {}
    for task, (requirement, proposal, verification) in sorted(refs.items()):
        project, _, phase = task.split(":")
        member = members[project]
        revision = member["revision"]
        req = read(requirement, project, "requirement-check-v1")
        anchor = req["result"]
        kind, check = ("implementation-v1", "independent-check-v1")
        if task.startswith(MEDIA):
            kind, check = {
                "Phase2": ("media-minimum-test-v1", "media-counterexamples-v1"),
                "Phase8": ("endpoint-repair-v1", "endpoint-verifier-v1"),
            }.get(phase, ("numeric-repair-v1", "numeric-verifier-v1"))
        prop = read(proposal, project, kind)
        test = read(verification, project, check)
        p = prop["result"]
        if (
            anchor["task"] != task
            or anchor["revision"] != revision
            or test["result"]["verified"] is not True
            or test["scope"]["parents"].get(proposal) != prop["digest"]
            or p["approval"] is not None
            or (
                not task.startswith(MEDIA)
                and prop["scope"]["parents"].get(requirement) != req["digest"]
            )
        ):
            raise ValueError("unbound proposal")
        links[task] = dict(revision=revision, proposal=proposal, verification=verification)
        if task in EVIDENCE:
            continue
        is_plan = project == "ozagia"
        path = (
            DOC
            if is_plan
            else "conformance/suites/core/test_schema_migrations.py"
            if task == RENAME
            else "tests/unit/" + FILES[phase]
        )
        source = git(Path(member["root"]), "show", revision + ":" + path).decode()
        if p["base"] != fingerprint(source) or p.get("source" if is_plan else "file") != path:
            raise ValueError("wrong proposal base")
        if task == RENAME:
            if (
                source.count(p["old"]) != 1
                or source.replace(p["old"], p["new"]) != p["candidate"]
                or fingerprint(p["candidate"]) != p["sha256"]
            ):
                raise ValueError("changed migration rename")
            candidate = p["candidate"]
        else:
            if p["task"] != task or p["revision"] != revision:
                raise ValueError("wrong task")
            candidate = replay(source, p["diff"], path, is_plan)
            if is_plan:
                lines = source.splitlines(True)
                line = p["line"]
                if line != anchor["line"] or line in edits:
                    raise ValueError("conflicting plan edit")
                lines[line - 1] = edits[line] = p["replacement"]
                if "".join(lines) != candidate:
                    raise ValueError("extra plan edit")
                pins.update({proposal: prop["digest"], verification: test["digest"]})
                edges.extend([task, t] for t in test["result"]["targets"])
                continue
            if (
                p["snapshot"] != work.snapshot
                or candidate != p["candidate"]
                or not 1 <= len(p["attempts"]) <= 3
                or fingerprint(candidate) != p["attempts"][-1]["sha256"]
            ):
                raise ValueError("wrong repair candidate")
        files[path] = fingerprint(candidate)
    member = members["ozagia"]
    source = git(Path(member["root"]), "show", member["revision"] + ":" + DOC).decode()
    lines = source.splitlines(True)
    for n, value in edits.items():
        lines[n - 1] = value
    merged = "".join(lines)
    if (
        combined["scope"]["parents"] != pins
        or bundle["verified"] is not True
        or set(bundle["plans"]) != {PLAN}
        or sorted(bundle["proposed_edges"]) != sorted(edges)
        or plan["path"] != DOC
        or plan["revision"] != member["revision"]
        or plan["base"] != fingerprint(source)
        or plan["candidate_sha256"] != fingerprint(merged)
        or replay(source, plan["diff"], DOC, True) != merged
    ):
        raise ValueError("combined plan drift")
    files[DOC] = fingerprint(merged)
    return dict(
        verified=True,
        links=links,
        files=files,
        evidence_only=sorted(EVIDENCE),
        plan_edits=len(edits),
        proposed_edges=len(edges),
        scope="pinned proposal consistency only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, stages, graph, git):
    refs = {
        task: [row["check"], row["proposal"], row["verification"]]
        for task, row in stages["requirements"].items()
        if row["stage"] == "review_required"
    }
    batch = stages.get("combined_ranges")
    if set(refs) != TASKS or batch not in work.results:
        return
    parents = [batch] + [k for triple in refs.values() for k in triple]
    if not all(k in work.results for k in parents):
        return
    members = {m["id"]: m for m in graph["members"]}
    key = work.add(
        "ozagia",
        "proposal-reconciliation-v1",
        [refs, digest(Path(__file__).read_text())],
        lambda: reconcile(work, refs, batch, members, git),
        parents=parents,
    )
    if key in work.results and work.results[key]["verified"] is True:
        stages["proposal_reconciliation"] = key
