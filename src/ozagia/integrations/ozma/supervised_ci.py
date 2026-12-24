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


def staged_plan(previous,stage,pr,runs):
    """Resolve metadata for a staged head against an already reviewed workflow inventory."""
    require(previous['repository']==REPO and previous['base_branch']=='dev/supervised-execution'
            and previous['event']=='pull_request' and previous['workflow_id']==418823229
            and previous['path']=='.github/workflows/ci.yml' and digest(previous['jobs'])==JOBS)
    require(stage['published'] is False and stage['approval'] is stage['acceptance'] is None
            and stage['dispatch_authorized'] is False and type(stage['tests']) is int and stage['tests']>0)
    require(pr['state']=='open' and pr['draft'] is False and pr['merged'] is False
            and type(pr['number']) is int and pr['number']>0)
    head=stage['head']
    require(pr['head']['repo']['full_name']==pr['base']['repo']['full_name']==REPO
            and pr['head']['sha']==head and pr['base']['ref']==previous['base_branch']
            and re.fullmatch('dev/[a-zA-Z0-9_.-]+',pr['head']['ref']) and pr['head']['ref']!=previous['base_branch'])
    require(all(re.fullmatch('[a-f0-9]{40}',value) for value in (head,pr['base']['sha'],stage['tree'],stage['base'])))
    require(runs['total_count']==1 and len(runs['workflow_runs'])==1)
    row=runs['workflow_runs'][0]
    require(type(row['id']) is int and row['id']>0 and type(row['run_attempt']) is int and row['run_attempt']==1
            and row['head_sha']==head and row['head_branch']==pr['head']['ref'] and row['event']=='pull_request'
            and row['workflow_id']==previous['workflow_id'] and row['path']==previous['path']
            and row['repository']['full_name']==REPO and row['head_repository']['full_name']==REPO)
    return dict(previous,revision=head,branch=pr['head']['ref'],base_revision=pr['base']['sha'],
                pull_request=pr['number'],run_id=row['id'],attempt=1)


def discover_staged(template,pin,checkout,report,first_pin,number,destination,controls):
    from .sdk_self_check import pinned_report
    from .portfolio_handoff import retain
    from .sdk_events import owner
    from ozagia.core.migration_delivery import original
    from ozagia.core.consumer_intake import stamp
    template,checkout,destination,controls=[Path(p).absolute() for p in (template,checkout,destination,controls)]
    require(type(number) is int and number>0 and re.fullmatch('[a-f0-9]{64}',first_pin))
    folder=destination.parent
    source=checkout/'.git/ozagia-stage.json'
    report=Path(report).absolute()
    dirs=(template.parent,checkout,checkout/'.git',checkout.parent,folder,controls,controls.parent,report.parent)
    require(destination.name.endswith('.json') and destination not in (template,source,report)
            and not folder.is_relative_to(controls) and not folder.is_relative_to(report.parent)
            and not folder.is_relative_to(checkout.parent))
    identities={d:d.lstat() for d in dirs}
    require(all(d.resolve(strict=True)==d for d in dirs))
    require(folder!=checkout and checkout not in folder.parents and folder not in (controls,checkout.parent))
    previous=parse(load(template))
    stage=parse(load(source))
    require(stage['report']==first_pin and digest(previous)==pin)
    def stable():
        for d,info in identities.items():
            require(d.resolve(strict=True)==d and os.path.samestat(d.lstat(),info)
                    and not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(folder.stat().st_uid==os.geteuid() and not folder.stat().st_mode&0o077)
        require(parse(load(template))==previous and parse(load(source))==stage)
        require(original(checkout,'show','-s','--format=%H %P %T','HEAD').decode().split()==
                [stage['head'],stage['base'],stage['tree']])
        require(not original(checkout,'remote') and original(checkout,'rev-parse','--abbrev-ref','HEAD')==b'HEAD\n')
        require(not original(checkout,'--no-optional-locks','-c','core.fsmonitor=false','status','--porcelain','--untracked-files=all'))
    raw,guard=pinned_report(report,first_pin,stable)
    evidence=parse(raw)
    proof=evidence['overview_integration']
    transfer=evidence['overview_transfer']
    require(proof['status']=='matched' and transfer['vacant'] is True and transfer['effects']==3
            and transfer['transitions']==6 and transfer['revision']==proof['revision']==stage['head']
            and transfer['tree']==proof['tree']==stage['tree'] and transfer['ledger']==stage['ledger']
            and transfer['scope']==stage['scope'] and all(proof[k]==stage[k] for k in ('inventory','tests','base')))
    def fetch(route):
        guard()
        with tempfile.TemporaryDirectory() as tmp:
            env={k:os.environ[k] for k in ('HOME','PATH','XDG_CONFIG_HOME','GH_CONFIG_DIR','GITHUB_TOKEN','GH_TOKEN')
                 if k in os.environ}
            env.update(GH_PROMPT_DISABLED='1',GH_NO_UPDATE_NOTIFIER='1')
            return parse(subprocess.check_output(['gh','api','--hostname','github.com','repos/'+REPO+'/'+route],
                                                 cwd=tmp,env=env,timeout=45))
    with owner(folder):
        guard()
        require(re.fullmatch('[a-f0-9]{40}',stage['head']))
        route='pulls/'+str(number)
        pr=fetch(route)
        require(pr['number']==number)
        runs=fetch('actions/workflows/418823229/runs?event=pull_request&per_page=2&head_sha='+stage['head'])
        plan=staged_plan(previous,stage,pr,runs)
        require(staged_plan(previous,stage,fetch(route),runs)==plan)
        require(plan['base_revision']==evidence['ozagia']['base'])
        require(original(checkout,'merge-base',plan['base_revision'],stage['base']).decode().strip()==plan['base_revision'])
        require(not original(checkout,'diff','--name-only',plan['base_revision'],stage['head'],'--','.github/workflows'))
        guard()
        raw=json.dumps(plan,sort_keys=True).encode()
        if stamp(destination) is None:
            retain(folder,destination.name,raw,guard)
        require(load(destination)==raw)
        guard()
        return dict(plan=plan,proposed_pin=digest(plan),status='review_required',approval=None,
                    acceptance=None,dispatch_authorized=False)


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
    parser.add_argument('--discover-staged',nargs=6,metavar=('CHECKOUT','REPORT','FIRST_PIN','PR','DESTINATION','CONTROLS'))
    args = parser.parse_args()
    if args.discover_staged:
        if args.save or args.merged:
            parser.error('discovery produces a proposal only')
        checkout,report,first,number,destination,controls=args.discover_staged
        print(json.dumps(discover_staged(args.plan,args.pin,checkout,report,first,int(number),destination,controls),sort_keys=True))
        raise SystemExit(0)
    result = hosted(args.plan, args.pin, merged=args.merged, save=args.save)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(
        0 if result.get("ready_for_review") or result.get("integration") == "matched" else 2
    )
