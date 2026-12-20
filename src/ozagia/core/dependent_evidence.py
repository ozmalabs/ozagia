"""Read-only evidence joins for blocked dependents. No acceptance or execution effects."""

from hashlib import sha256
import json
import re

from ozagia.core.bootstrap_review import read_record
from ozagia.core.work_generation import digest


def require(condition):
    if not condition:
        raise ValueError("unbound dependent evidence")


def suite(state, link, task, revision, snapshot):
    require(re.fullmatch(r"[a-f0-9]{64}\.json", link["record"]) and link["acceptance"] is None)
    path = state / link["record"]
    require(not path.is_symlink() and path.is_file())
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == link["sha256"])
    row = json.loads(raw)
    ev = row["evidence"]
    out = ev["result"]
    require(
        all(
            x["snapshot"] == snapshot
            and x["task"] == task
            and x["dispatch_authorized"] is False
            and x["status"] == row["status"]
            for x in (row, ev)
        )
        and ev["revision"] == revision
        and ev["approval"] is None
        and digest(ev["inputs"]) == link["inputs"]
        and row["status"] in ("suite_passed", "suite_reused")
        and ev["executed"] is link["executed"]
        and ev["executed"] is (row["status"] == "suite_passed")
        and not out["errors"]
        and not out["failures"]
        and type(out["count"]) is int
        and out["count"] == link["tests"] > 0
        and out.get("excluded", []) == link["excluded"]
    )
    if "tests" in out:
        require(
            len(set(out["tests"])) == len(out["tests"]) == out["count"] and not out["failed_tests"]
        )
    else:
        require(ev.get("scope_digest") and ev.get("source_sha256"))
    return dict(link, status=row["status"])


def join(state, snapshot, task, source, entry, review, read):
    candidate = review["candidates"][task]
    revision = candidate["revision"]
    checked = read(entry["check"], "requirement-check-v1")["result"]
    require(
        checked["task"] == task
        and checked["revision"] == revision
        and checked["source"] == source["source"]
        and checked["line"] == source["line"]
        and checked["approval"] is None
        and checked["dispatch_authorized"] is False
    )
    stage = entry["stage"]
    evidence = dict(
        task=task,
        revision=revision,
        stage=stage,
        owner=source["owner"],
        ci=source["ci"]["state"],
        prerequisite_checks=candidate["prerequisites"],
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )
    if candidate["mode"] == "design_only":
        require(
            stage == "design_only"
            and not any(k in entry for k in ("proposal", "suite_evidence", "verification"))
        )
    if "suite_evidence" in entry:
        evidence["suite"] = suite(state, entry["suite_evidence"], task, revision, snapshot)
    if stage == "review_required":
        prop = read(entry["proposal"], "implementation-v1")
        check = read(entry["verification"], "independent-check-v1")
        require(
            prop["scope"]["parents"].get(entry["check"]) == digest(checked)
            and check["scope"]["parents"].get(entry["proposal"]) == prop["digest"]
            and check["result"]["verified"] is True
            and prop["result"]["approval"] is None
            and all(
                x["result"].get("acceptance") is None
                and x["result"].get("dispatch_authorized", False) is False
                for x in (prop, check)
            )
        )
        evidence.update(
            proposal=entry["proposal"],
            verification=entry["verification"],
            scope=check["result"]["scope"],
        )
        if task == "ozma-sdk:meta:G07":
            evidence["missing_consumers"] = {
                x["consumer"]: x["consumer_revision"]
                for x in prop["result"]["requests"]
                if x["state"] == "unknown"
            }
    return evidence


def parents(entry):
    return [entry["check"]] + (
        [entry["proposal"], entry["verification"]] if entry["stage"] == "review_required" else []
    )


def register(work, graph, impl):
    key = impl["candidate_review"]["verification"]
    review = work.results[key]
    tasks = {x["id"]: x for x in graph["tasks"]}
    entries = impl["requirements"]
    links = {}

    def read(identity, kind):
        row = read_record(work.folder, identity, work.snapshot)
        require(row["scope"]["kind"] == kind and row["result"] == work.results[identity])
        return row

    for task in sorted(review["candidates"]):
        entry = entries.get(task)
        if not entry or entry["stage"] not in (
            "review_required",
            "evidence_review",
            "dependency_review",
            "design_only",
            "adapter_required",
        ):
            continue
        if not all(k in work.results for k in parents(entry)):
            continue
        inputs = [task, entry["stage"], entry.get("suite_evidence")]
        links[task] = work.add(
            tasks[task]["project"],
            "dependent-evidence-v1",
            inputs,
            lambda t=task, e=entry: join(work.state, work.snapshot, t, tasks[t], e, review, read),
            parents=[key, *parents(entry)],
        )
    if links.keys() != review["candidates"].keys() or not all(
        k in work.results for k in links.values()
    ):
        return
    return dict(
        candidates=links,
        dependents={
            task: {p: links[p] for p in row["candidates"]}
            for task, row in review["dependents"].items()
        },
    )


def audit(state, graph, latest, impl, queue, read):
    links = queue.get("dependent_evidence")
    require(links and links == impl.get("dependent_evidence"))
    key = queue["candidate_review"]["verification"]
    review = read(key, "candidate-edge-check-v1")["result"]
    tasks = {t["id"]: t for t in graph["tasks"]}
    ids = links["candidates"]
    require(
        ids.keys() == review["candidates"].keys() == latest["candidates"].keys()
        and len(set(ids.values())) == len(ids)
    )
    for task, identity in ids.items():
        row = read(identity, "dependent-evidence-v1")
        entry = impl["requirements"][task]
        current = latest["candidates"][task]
        require(
            row["scope"]["project"] == tasks[task]["project"]
            and set(row["scope"]["parents"]) == {key, *parents(entry)}
        )
        expected = join(state, latest["snapshot"], task, tasks[task], entry, review, read)
        require(digest(expected) == row["digest"])
        if current["disposition"] in ("suite_passed", "suite_reused") or "suite" in expected:
            link = expected["suite"]
            require(
                link["record"] == current["record"]
                and link["coverage"] == current.get("coverage")
                and link["status"] == current["disposition"]
                and link["remaining"] == current["plan"]["gaps"]
            )
        if "missing_consumers" in expected:
            require(expected["missing_consumers"] == queue["missing_consumer_evidence"])
    require(links["dependents"].keys() == review["dependents"].keys())
    for task, row in review["dependents"].items():
        require(links["dependents"][task] == {p: ids[p] for p in row["candidates"]})
