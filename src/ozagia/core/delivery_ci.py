"""Reconcile a reviewed GitHub capture offline. No network, grants or CI receipts."""

from hashlib import sha256
from pathlib import Path

from ozagia.core.consumer_intake import InputChanged, load, parse
from ozagia.core.migration_delivery import COMMIT, KIND as DELIVERY, V76
from ozagia.core.work_generation import digest

NAME = "sdk-migration-ci.json"
KIND = "delivery-ci-v1"
PIN = "306c85babe404d271d1d8096b1554802370ff4d30fb7aeddda6c9b2d13be48d2"
RUNS = {
    "Core draft conformance": (
        440446556,
        50617209946,
        {
            "semantic-vectors": 16,
            "python-minimum": 10,
            "application-bindings": 7,
            "ozagia-repository-context": 11,
            "ozagia-instruction-map": 10,
        },
    ),
    "Protocol compatibility": (443561846, 50617209944, {"buf": 7}),
    "Controller HTTP snapshot": (445076985, 50617209977, {"validate": 8}),
}


def require(ok):
    if not ok:
        raise ValueError("unbound SDK workflow capture")


def inspect(rows):
    return inspect_commit(rows, COMMIT, RUNS)


def inspect_commit(rows, commit, runs, *, expected_skips=()):
    require(len(rows) == len(runs) and {r["name"] for r in rows} == runs.keys())
    jobs = set()
    total = 0
    failures = []
    skipped = []
    for run in rows:
        workflow, number, expected = runs[run["name"]]
        url = f"https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}"
        require(
            run["headSha"] == commit
            and run["headBranch"] == "main"
            and run["event"] == "push"
            and run["url"] == url
            and run["databaseId"] == number
            and run["workflowDatabaseId"] == workflow
            and type(run["attempt"]) is int
            and run["attempt"] == 1
            and len(run["jobs"]) == len(expected)
            and {j["name"] for j in run["jobs"]} == expected.keys()
        )
        if run["status"] != "completed" or run["conclusion"] != "success":
            failures.append(run["name"])
        for job in run["jobs"]:
            key = job["databaseId"]
            steps = job["steps"]
            numbers = [s["number"] for s in steps]
            require(
                type(key) is int
                and key > 0
                and key not in jobs
                and job["url"] == f"{url}/job/{key}"
                and len(steps) == expected[job["name"]]
                and all(type(n) is int and n > 0 for n in numbers)
                and sorted(set(numbers)) == numbers
            )
            if job["name"] == "semantic-vectors":
                require(
                    sum(
                        s["name"]
                        == "Run python3 -m unittest discover -s conformance/suites/core -v"
                        for s in steps
                    )
                    == 1
                )
            failed = job['status'] != 'completed' or job['conclusion'] != 'success'
            for step in steps:
                if step['status'] == 'completed' and step['conclusion'] == 'skipped' and expected_skips:
                    skipped.append((number, job['name'], step['number'], step['name']))
                elif step['status'] != 'completed' or step['conclusion'] != 'success':
                    failed = True
            if failed:
                failures.append(run["name"] + ":" + job["name"])
            jobs.add(key)
            total += len(steps)
    require(sorted(skipped) == sorted(expected_skips))
    return dict(
        runs=sorted(x[1] for x in runs.values()),
        jobs=len(jobs),
        steps=total,
        failures=sorted(failures),
        verified=not failures,
    )


def capture(state):
    base = dict(
        commit=COMMIT,
        scope="reviewed capture only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
        verified=False,
    )
    try:
        raw = load(state / NAME)
        if raw is None:
            return dict(base, status="awaiting_capture")
        base["sha256"] = sha256(raw).hexdigest()
        if base["sha256"] != PIN:
            return dict(base, status="unreviewed_capture")
        result = inspect(parse(raw))
        return dict(base, status="observed" if result["verified"] else "failed", **result)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return dict(base, status="invalid_capture")


def register(work, stages):
    if work.snapshot != V76 or "migration_delivery" not in stages:
        return
    parent = stages["migration_delivery"]["record"]
    delivery = work.results[parent]
    require(delivery["commit"] == COMMIT and delivery["verified"] is True)
    report = capture(work.state)
    key = work.add(
        "ozma-sdk-coherence",
        KIND,
        [report, digest(Path(__file__).read_text())],
        lambda: report,
        parents=[parent],
    )
    if key in work.results:
        stages["delivery_ci"] = dict(work.results[key], record=key)


def audit(state, graph, impl, queue, read):
    link = queue.get("delivery_ci")
    require(link == impl.get("delivery_ci"))
    if graph["snapshot_digest"] != V76:
        require(link is None)
        return
    require(isinstance(link, dict))
    parent = queue["migration_delivery"]["record"]
    row = read(link["record"], KIND)
    require(
        row["scope"]["parents"] == {parent: read(parent, DELIVERY)["digest"]}
        and row["scope"]["inputs"] == digest([row["result"], digest(Path(__file__).read_text())])
        and digest(link) == digest(dict(row["result"], record=link["record"]))
    )
    if digest(row["result"]) != digest(capture(state)):
        raise InputChanged("reassess SDK workflow capture")
