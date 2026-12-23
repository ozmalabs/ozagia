"""Inspect the complete OzmaOS Rust Core inventory, including cancelled jobs."""

import re
from ozagia.core.work_generation import digest

CASES = (
    "wrong-pin",
    "wrong-identity",
    "revoked-pin",
    "stale-policy",
    "unauthorized-profile",
    "unauthorized-subscription",
    "unavailable-kernel",
    "mapping-no-common-profile",
    "mapping-ready",
)
MATRIX = "Validate complete signed app StatusRead matrix"
MAC = "Native SDK tests (macos)"
WINDOWS = "Native SDK tests (windows)"
COUNTS = {
    "core": 57,
    "Family SDK build conformance (partial)": 10,
    "Core Dashboard Windows Named Pipe build": 8,
    "Prepare shared StatusRead case inputs": 11,
    "Core local conformance checks": 14,
    MAC: 32,
    WINDOWS: 34,
    MATRIX: 6,
    **{f"Signed app StatusRead ({case})": 16 for case in CASES},
}
SKIPS = {MAC: {*range(5, 12), *range(13, 28)}, WINDOWS: {19, 20, 27, 28, 29}}


def require(ok):
    if not ok:
        raise ValueError("unexpected OzmaOS CI inventory")


def inspect(row, *, revision, branch, event, number, attempt):
    url = f"https://github.com/ozmalabs/ozmaos/actions/runs/{number}"
    require(
        re.fullmatch("[0-9a-f]{40}", revision)
        and event in ("push", "pull_request")
        and branch
        and type(number) is int
        and number > 0
        and type(attempt) is int
        and attempt > 0
    )
    require(
        row["headSha"] == revision
        and row["headBranch"] == branch
        and row["event"] == event
        and row["databaseId"] == number
        and row["url"] in (url, f"{url}/attempts/{attempt}")
        and type(row["attempt"]) is int
        and row["attempt"] == attempt
        and row["name"] == "Rust Core"
        and row["workflowDatabaseId"] == 446026362
    )
    jobs = row["jobs"]
    require(len(jobs) == len(COUNTS) and {j["name"] for j in jobs} == COUNTS.keys())
    ids = set()
    failed = []
    total = skipped = 0
    for job in jobs:
        name = job["name"]
        key = job["databaseId"]
        require(
            type(key) is int and key > 0 and key not in ids and job["url"] == f"{url}/job/{key}"
        )
        ids.add(key)
        if job["status"] != "completed" or job["conclusion"] != "success":
            failed.append(
                dict(name=name, job=key, status=job["status"], conclusion=job["conclusion"])
            )
            continue
        steps = job["steps"]
        numbers = [s["number"] for s in steps]
        require(
            len(steps) == COUNTS[name]
            and all(type(n) is int and n > 0 for n in numbers)
            and numbers == sorted(set(numbers))
        )
        case = name.startswith("Signed app StatusRead (")
        allowed = {12} if case else SKIPS.get(name, set())
        require({s["number"] for s in steps if s["conclusion"] == "skipped"} == allowed)
        require(
            all(
                s["status"] == "completed" and s["conclusion"] in ("success", "skipped")
                for s in steps
            )
        )
        labels = {s["number"]: s["name"] for s in steps}
        if case:
            require(
                labels.get(10) == "Run isolated signed app StatusRead case"
                and labels.get(11) == "Upload isolated StatusRead case evidence"
                and labels.get(12) == "Retain incomplete StatusRead case diagnostics"
            )
        if name == MATRIX:
            require(labels.get(4) == "Require every strict StatusRead case report exactly once")
        total += len(steps)
        skipped += len(allowed)
    passed = not failed and row["status"] == "completed" and row["conclusion"] == "success"
    return dict(
        revision=revision,
        run=number,
        attempt=attempt,
        event=event,
        verified=passed,
        jobs=len(ids),
        successful_steps=total - skipped,
        expected_skips=skipped,
        held_jobs=failed,
        capture=digest(row),
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def hosted(revision, coordinates, guard):
    import os
    import subprocess
    import tempfile
    from ozagia.core.consumer_intake import parse

    branch, event, run, attempt = coordinates
    require(
        event in ("push", "pull_request")
        and re.fullmatch("[1-9][0-9]{0,18}", run)
        and re.fullmatch("[1-9][0-9]{0,3}", attempt)
    )
    guard()
    with tempfile.TemporaryDirectory() as tmp:
        raw = subprocess.check_output(
            [
                "gh",
                "run",
                "view",
                run,
                "-R",
                "github.com/ozmalabs/ozmaos",
                "--json",
                "attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId",
            ],
            cwd=tmp,
            timeout=45,
            env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_HOST="github.com"),
        )
    guard()
    return inspect(
        parse(raw),
        revision=revision,
        branch=branch,
        event=event,
        number=int(run),
        attempt=int(attempt),
    )


if __name__ == "__main__":
    import argparse
    import json
    import sys
    from ozagia.core.consumer_intake import parse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("branch")
    parser.add_argument("event", choices=("push", "pull_request"))
    parser.add_argument("number", type=int)
    parser.add_argument("attempt", type=int)
    parser.add_argument(
        "--matrix",
        metavar="CHECKOUT",
        help="read the nine GitHub artifacts and run the pinned development validators",
    )
    args = parser.parse_args()
    matrix = vars(args).pop("matrix")
    row = parse(sys.stdin.buffer.read())
    result = inspect(row, **vars(args))
    if matrix and result["verified"]:
        from .os_matrix import validate

        result["matrix"] = validate(matrix, row, **vars(args))
    print(json.dumps(result, sort_keys=True))
    sys.exit(0 if result["verified"] else 2)
