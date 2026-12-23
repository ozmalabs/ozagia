"""Read back one reviewed Ozagia supervised PR and its exact GitHub CI attempt."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.consumer_intake import parse, load
from ozagia.core.work_generation import digest
from ozagia.integrations.github_ci import reconcile
from .local_authority import require

REPO = "ozmalabs/ozagia"
JOBS = "f02cd7ae9e3a0af29b4603b69fad7b3925580f19ce19ae91a16d7fec7399201f"


def verify(plan, guard, fetch, *, prior=None):
    require(
        plan["repository"] == REPO
        and plan["event"] == "pull_request"
        and plan["base_branch"] == "dev/supervised-execution"
    )
    require(
        plan["path"] == ".github/workflows/ci.yml"
        and plan["workflow_id"] == 418823229
        and digest(plan["jobs"]) == JOBS
    )
    require(
        all(type(plan[k]) is int and plan[k] > 0 for k in ("pull_request", "run_id", "attempt"))
        and plan["attempt"] == 1
    )
    require(all(re.fullmatch("[a-f0-9]{40}", plan[k]) for k in ("revision", "base_revision")))
    require(
        re.fullmatch("dev/[a-zA-Z0-9_.-]+", plan["branch"])
        and plan["branch"] != plan["base_branch"]
    )

    def get(path):
        guard()
        value = fetch("repos/" + REPO + "/" + path)
        guard()
        return value

    def check():
        pr = get("pulls/" + str(plan["pull_request"]))
        require(pr["draft"] is False and pr["number"] == plan["pull_request"])
        if prior is None:
            require(pr["state"] == "open")
        else:
            require(
                pr["state"] == "closed"
                and pr["merged"] is True
                and re.fullmatch("[a-f0-9]{40}", pr["merge_commit_sha"])
            )
        for side, prefix in [("head", ""), ("base", "base_")]:
            require(
                pr[side]["repo"]["full_name"] == REPO
                and pr[side]["sha"] == plan[prefix + "revision"]
                and pr[side]["ref"] == plan[prefix + "branch"]
            )
        return pr["mergeable_state"] if prior is None else pr["merge_commit_sha"]

    first = check()
    route = "actions/runs/" + str(plan["run_id"])
    run = get(route)
    page = get(route + "/attempts/1/jobs?per_page=100")
    if prior is None:
        result = reconcile(plan, run, page)
    else:
        saved, jobs, pin = prior
        result = reconcile(plan, saved, jobs)
        require(
            result["passed"] and result["capture_digest"] == pin and digest(page) == digest(jobs)
        )
        # GitHub may drop the PR association after merge. Never invent the link.
        require(
            run["pull_requests"] in ([], saved["pull_requests"])
            and digest(dict(run, pull_requests=[])) == digest(dict(saved, pull_requests=[]))
        )
        merge = get("git/commits/" + first)
        head = get("git/commits/" + plan["revision"])
        require(merge["sha"] == first and head["sha"] == plan["revision"])
        require([p["sha"] for p in merge["parents"]] == [plan["base_revision"], plan["revision"]])
        tree = head["tree"]["sha"]
        require(re.fullmatch("[a-f0-9]{40}", tree) and merge["tree"]["sha"] == tree)
    latest = get(route)
    require(
        all(
            run[k] == latest[k]
            for k in (
                "id",
                "head_sha",
                "workflow_id",
                "run_attempt",
                "status",
                "conclusion",
                "updated_at",
            )
        )
    )
    state = check()
    if prior is not None:
        require(state == first)
        return dict(
            result,
            merge=first,
            tree=tree,
            integration="matched",
            acceptance=None,
            live_handover=False,
        )
    return dict(
        result,
        merge_state=state,
        ready_for_review=result["passed"] and state == "clean",
        acceptance=None,
    )


def hosted(path, pin, *, merged=None, save=False, checkpoint=None):
    path = Path(path).absolute()
    captures = {}

    def guard():
        if checkpoint is not None:
            checkpoint()
        require(
            path.resolve(strict=True) == path
            and not any(
                os.path.lexists(d / n)
                for d in (path.parent, Path.cwd(), Path.cwd() / ".ozagia")
                for n in ("STOP", "PAUSE")
            )
        )
        plan = parse(load(path) or b"")
        require(digest(plan) == pin)
        for source, raw in captures.items():
            require(source.resolve(strict=True) == source and load(source) == raw)
        return plan

    with tempfile.TemporaryDirectory() as tmp:
        allowed = (
            "PATH",
            "HOME",
            "XDG_CONFIG_HOME",
            "GH_CONFIG_DIR",
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "DBUS_SESSION_BUS_ADDRESS",
            "XDG_RUNTIME_DIR",
        )
        env = {k: os.environ[k] for k in allowed if k in os.environ}
        env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")

        observed = []

        def fetch(route):
            value = parse(
                subprocess.check_output(
                    ["gh", "api", "--hostname", "github.com", route],
                    cwd=tmp,
                    timeout=45,
                    env=env,
                )
            )

            if "/actions/runs/" in route:
                observed.append(value)
            return value

        plan = guard()
        require(not save or not merged)
        prior = None
        if merged:
            run, jobs, checksum = merged

            def read(source):
                source = Path(source).absolute()
                require(source.parent == path.parent and source not in captures and source != path)
                captures[source] = load(source)
                return parse(captures[source] or b"")

            prior = read(run), read(jobs), checksum
            require(digest(prior[:2]) == checksum)
        result = verify(plan, guard, fetch, prior=prior)
        if save:
            folder = path.parent
            require(folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)
            prefix = "" if result["ready_for_review"] else "held-"
            for kind, value in zip(("run", "jobs"), observed[:2], strict=True):
                guard()
                dest = folder / (prefix + result["capture_digest"] + "-" + kind + ".json")
                raw = json.dumps(value, sort_keys=True, allow_nan=False).encode()
                if not os.path.lexists(dest):
                    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
                        f.write(raw)
                        f.flush()
                        os.fsync(f.fileno())
                    try:
                        os.link(f.name, dest)
                    finally:
                        os.unlink(f.name)
                require(load(dest) == raw)
                captures[dest] = raw
                result[kind + "_file"] = dest.name
            guard()
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("pin")
    parser.add_argument("--merged", nargs=3, metavar=("RUN", "JOBS", "CAPTURE_PIN"))
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = hosted(args.plan, args.pin, merged=args.merged, save=args.save)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(
        0 if result.get("ready_for_review") or result.get("integration") == "matched" else 2
    )
