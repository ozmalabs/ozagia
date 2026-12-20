"""Reconcile Rust queue qualification with the portfolio's explicit prerequisite edges."""

import json
import subprocess

from ozagia.core.connected_fixture import environment
from ozagia.core.work_generation import digest


def observe(graph, queue, runtime, target, scratch):
    cmd = [
        "cargo",
        "run",
        "--quiet",
        "--locked",
        "--offline",
        "--manifest-path",
        "rust/noncore/project-task-journal/Cargo.toml",
        "--example",
        "portfolio_review",
    ]
    return json.loads(
        subprocess.check_output(
            cmd,
            cwd=runtime,
            env=environment(scratch / "review", target),
            input=json.dumps(dict(graph=graph, queue=queue)).encode(),
            timeout=120,
        )
    )


def verify(graph, queue, record):
    tasks = {t["id"]: t for t in graph["tasks"]}
    revisions = {m["id"]: m["revision"] for m in graph["members"]}
    candidates = {t["id"] for t in queue["candidates"]}
    done = {t["id"] for t in queue["verified_done"]}
    snapshot = graph["snapshot_digest"]
    expected = dict(
        snapshot=snapshot,
        revisions=revisions,
        approval=None,
        dispatch_authorized=False,
        decisions={k: "candidate" if k in candidates else "not_eligible" for k in tasks},
    )
    if (
        queue["snapshot_digest"] != snapshot
        or len(tasks) != len(graph["tasks"])
        or len(tasks) > 4096
        or len(revisions) != len(graph["members"])
        or len(done) != len(queue["verified_done"])
        or not done <= tasks.keys()
        or len(candidates) != len(queue["candidates"])
        or not candidates <= tasks.keys()
        or candidates & done
        or queue["ambiguous"]
        or digest(record) != digest(expected)
    ):
        raise ValueError("candidate qualification mismatch")
    needs = {k: set() for k in tasks}
    for edge in graph["edges"]:
        if edge["kind"] == "depends_on":
            needs[edge["from"]].add(edge["to"])
    unresolved = {x["task"] for x in graph["unresolved_dependencies"]}
    reviews = {}
    dependents = {}
    blocked = {row["id"]: set(row["blockers"]) for row in queue["blocked"]}
    for key, task in tasks.items():
        if key != ":".join(task[k] for k in ("project", "plan", "local_id")):
            raise ValueError("changed address")
        if key in candidates:
            if (
                key in unresolved
                or task["blockers"]
                or task["readiness"] != "unknown"
                or task["source_revision_state"] != "current"
                or not needs[key] <= done
                or len(task["needs"]) != len(needs[key])
                or any(
                    token not in needs[key]
                    and f"{task['project']}:{task['plan']}:{token}" not in needs[key]
                    for token in task["needs"]
                )
            ):
                raise ValueError("unresolved candidate")
            for parent in needs[key]:
                row = tasks[parent]
                ci = row["ci"]
                pin = revisions[row["project"]]
                if (
                    row["readiness"] != "verified_done"
                    or row["source_revision_state"] != "current"
                    or ci["state"] != "passed"
                    or ci["revision"] != pin
                    or ci["observed_revision"] != pin
                ):
                    raise ValueError("unbound prerequisite")
            reviews[key] = dict(
                prerequisites=sorted(needs[key]),
                revision=revisions[task["project"]],
                mode="design_only" if task["project"] == "ozmastudio" else "review_only",
            )
        upstream = needs[key] & candidates
        if (
            upstream != set(task["blockers"]) & candidates
            or upstream != blocked.get(key, set()) & candidates
        ):
            raise ValueError("candidate dependency drift")
        if upstream:
            if key in candidates | done or blocked[key] != set(task["blockers"]):
                raise ValueError("missing explicit blocker")
            dependents[key] = dict(
                candidates=sorted(upstream),
                other_blockers=sorted(set(task["blockers"]) - upstream),
                verified_at_import=sorted(needs[key] & done),
            )
    return dict(
        verified=True,
        snapshot=snapshot,
        checked=len(tasks),
        candidates=reviews,
        dependents=dependents,
        scope="queue review only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, graph, queue, parity, pins, runtime, target):
    if parity not in work.results or work.results[parity].get("verified") is not True:
        return
    if not 0 < len(graph["tasks"]) <= 4096:
        raise ValueError("unsupported task count")
    scope = [pins, digest(graph), digest(queue)]
    key = work.add(
        "ozagia-bootstrap",
        "candidate-qualification-v1",
        scope,
        lambda: observe(graph, queue, runtime, target, work.state),
        parents=[parity],
        heavy=True,
    )
    if key not in work.results:
        return
    check = work.add(
        "ozagia-bootstrap",
        "candidate-edge-check-v1",
        scope,
        lambda: verify(graph, queue, work.results[key]),
        parents=[key],
    )
    if check in work.results and work.results[check]["verified"] is True:
        return dict(observation=key, verification=check)


def audit(graph, queue, impl, index, read):
    link = index.get("candidate_review")
    if not link or link != impl.get("candidate_review"):
        raise ValueError("missing candidate review")
    key = link["observation"]
    obs = read(key, "candidate-qualification-v1")
    check = read(link["verification"], "candidate-edge-check-v1")
    if (
        check["scope"]["parents"] != {key: obs["digest"]}
        or digest(verify(graph, queue, obs["result"])) != check["digest"]
    ):
        raise ValueError("stale dependency review")
