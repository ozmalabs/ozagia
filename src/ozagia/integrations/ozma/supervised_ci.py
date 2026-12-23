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


def verify(plan, guard, fetch):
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
        require(
            pr["state"] == "open" and pr["draft"] is False and pr["number"] == plan["pull_request"]
        )
        for side, prefix in [("head", ""), ("base", "base_")]:
            require(
                pr[side]["repo"]["full_name"] == REPO
                and pr[side]["sha"] == plan[prefix + "revision"]
                and pr[side]["ref"] == plan[prefix + "branch"]
            )
        return pr["mergeable_state"]

    check()
    route = "actions/runs/" + str(plan["run_id"])
    run = get(route)
    page = get(route + "/attempts/1/jobs?per_page=100")
    result = reconcile(plan, run, page)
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
    return dict(
        result,
        merge_state=state,
        ready_for_review=result["passed"] and state == "clean",
        acceptance=None,
    )


def hosted(path, pin):
    path = Path(path).absolute()

    def guard():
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

        def fetch(route):
            return parse(
                subprocess.check_output(
                    ["gh", "api", "--hostname", "github.com", route],
                    cwd=tmp,
                    timeout=45,
                    env=env,
                )
            )

        return verify(guard(), guard, fetch)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("pin")
    args = parser.parse_args()
    result = hosted(args.plan, args.pin)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if result["ready_for_review"] else 2)
