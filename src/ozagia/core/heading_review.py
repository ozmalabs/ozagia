"""Compare plan heading references with imported tasks, without changing scheduling."""

from graphlib import TopologicalSorter
import re

from ozagia.core.plan_evidence import PINS, inspect_sections


def expand(token):
    match = re.fullmatch(r"D(\d{1,2})(?:–D(\d{1,2}))?", token)
    if not match:
        raise ValueError("unsupported phase reference")
    start, end = int(match[1]), int(match[2] or match[1])
    if end < start or end - start > 16:
        raise ValueError("invalid phase range")
    return [f"D{i}" for i in range(start, end + 1)]


def trace(tasks, criteria):
    targets = {}
    for task in tasks:
        for label in expand(task["local_id"]):
            if label in targets:
                raise ValueError("ambiguous phase")
            targets[label] = task
    rows = {}
    for task in tasks:
        key = task["id"]
        section = criteria["sections"][key]
        heading = section["heading"]
        prefix = "### " + task["local_id"] + " — "
        if (
            section["task"] != key
            or section["source"] != task["source"]
            or heading != prefix + task["summary"]
            or task["project"] != "ozmaos"
            or task["plan"] != "ozmads"
            or task["needs"]
        ):
            raise ValueError("changed phase inventory")
        match = re.fullmatch(r".+ \(([^();]+); (.+)\)", task["summary"])
        if not match:
            raise ValueError("unsupported heading")
        owner, phrase = match.groups()
        refs = []
        if phrase != "first":
            for part in re.split(r"[,;] ", phrase):
                ref = re.fullmatch(r"(integrate )?(D\d+(?:–D\d+)?)( for alpha)?", part)
                if not ref or (ref[1] and ref[3]):
                    raise ValueError("unknown qualifier")
                for label in expand(ref[2]):
                    target = targets.get(label)
                    if not target or target["id"] == key:
                        raise ValueError("missing or self reference")
                    refs.append(
                        dict(
                            phrase=part,
                            label=label,
                            target=target["id"],
                            line=target["line"],
                            grouped=target["local_id"] != label,
                            qualifier="integration" if ref[1] else "alpha" if ref[3] else "plain",
                        )
                    )
        rows[key] = dict(
            line=task["line"],
            heading=heading,
            owner_hint=owner,
            references=refs,
            resolved=False,
            acceptance=None,
        )
    return dict(
        rows=rows,
        revision=criteria["revision"],
        digest=criteria["digest"],
        applied=False,
        approval=None,
        dispatch_authorized=False,
    )


# Independently transcribed from the reviewed revision. A grouped target is not a separate task.
EXPECTED = {
    "D0": "",
    "D1–D2": "D0",
    "D3": "D2",
    "D4": "D3",
    "D5": "D3 D4:alpha",
    "D6": "D5",
    "D7": "D2 D3",
    "D8": "D5 D7",
    "D9": "D3 D5 D8:integration",
    "D10": "D6 D7 D8 D9",
    "D11": "D10",
    "D12": "D10 D11",
    "D13": "D12",
}


def verify(member, tasks, git, report):
    fresh = inspect_sections(member, tasks, git)
    rows = report["rows"]
    if (
        member["revision"] != PINS["ozmaos"][1]
        or report["revision"] != member["revision"]
        or report["digest"] != fresh["digest"]
        or rows.keys() != fresh["sections"].keys()
        or report["applied"] is not False
        or report["approval"] is not None
        or report["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound phase report")
    index = {t["local_id"]: t for t in tasks}
    if index.keys() != EXPECTED.keys():
        raise ValueError("unexpected phase set")
    graph = {}
    for local, expected in EXPECTED.items():
        task = index[local]
        key = task["id"]
        row = rows[key]
        heading = fresh["sections"][key]["heading"]
        refs = row["references"]
        if (
            row["heading"] != heading
            or row["line"] != task["line"]
            or row["resolved"] is not False
            or row["acceptance"] is not None
            or len(refs) != len(expected.split())
            or "(" + row["owner_hint"] + "; " not in heading
        ):
            raise ValueError("changed phase evidence")
        graph[key] = []
        for ref, token in zip(refs, expected.split(), strict=True):
            label, _, qualifier = token.partition(":")
            target = index["D1–D2" if label == "D2" else label]
            if (
                ref["label"] != label
                or ref["qualifier"] != (qualifier or "plain")
                or ref["target"] != target["id"]
                or ref["line"] != target["line"]
                or ref["grouped"] is not (label == "D2")
                or ref["phrase"]
                != (
                    "D6–D9"
                    if local == "D10"
                    else {"alpha": "D4 for alpha", "integration": "integrate D8"}.get(
                        qualifier, label
                    )
                )
                or ref["phrase"] not in heading
            ):
                raise ValueError("changed prerequisite")
            graph[key].append(target["id"])
    order = list(TopologicalSorter(graph).static_order())
    return dict(
        verified=True,
        reference_count=sum(map(len, graph.values())),
        review_order=order,
        applied=False,
        approval=None,
        dispatch_authorized=False,
    )


def register(work, graph, git, criteria, stages):
    if criteria not in work.results:
        return
    (member,) = [m for m in graph["members"] if m["id"] == "ozmaos"]
    tasks = [t for t in graph["tasks"] if t["project"] == "ozmaos" and t["plan"] == "ozmads"]
    scope = [member["revision"], EXPECTED]
    key = work.add(
        "ozmaos",
        "heading-references-v1",
        scope,
        lambda: trace(tasks, work.results[criteria]),
        parents=[criteria],
    )
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "heading-check-v1",
        scope,
        lambda: verify(member, tasks, git, work.results[key]),
        parents=[key],
    )
    if check not in work.results or work.results[check]["verified"] is not True:
        return
    for task, row in work.results[key]["rows"].items():
        entry = stages["requirements"].get(task)
        if entry and entry.get("criteria") == criteria and row["references"]:
            entry["heading_review"] = dict(record=key, verification=check, **row)
