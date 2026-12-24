"""Offline comparison of reviewed SDK storage pull requests and main push captures."""

import argparse
import json
import os
from pathlib import Path
import re

from ozagia.core import consumer_intake as inputs, sdk_tracking_ci as ci
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from .local_authority import require

TARGET = "conformance/suites/core/test_storage_supplement.py"


def compare(root, manifest, pin):
    root = Path(root).resolve(strict=True)
    manifest = Path(manifest).absolute()
    require(manifest.resolve(strict=True) == manifest)
    folder = manifest.parent
    saved = {}

    def guard():
        require(
            not any(
                os.path.lexists(d / n)
                for d in (root, root / ".ozagia", folder)
                for n in ("STOP", "PAUSE")
            )
        )

    def load(path):
        guard()
        raw = inputs.load(path)
        require(raw and len(raw) <= 1048576 and path not in saved)
        saved[path] = raw
        return inputs.parse(raw)

    data = load(manifest)
    require(digest(data) == pin and data["schema"] in (
        "org.ozagia.sdk-storage-history/1", "org.ozagia.sdk-storage-history/2"
    ))
    paired = data["schema"] == "org.ozagia.sdk-storage-history/2"
    rows = data["rows"]
    require(type(rows) is list and 0 < len(rows) <= 32)
    previous = None
    results = []
    runs = set()
    numbers = set()
    for row in rows:
        guard()
        rev = row["mergeCommit"]["oid"]
        base = row["baseRefOid"]
        number = row["number"]
        require(
            all(
                type(x) is str and re.fullmatch("[0-9a-f]{40}", x)
                for x in (rev, base, row["headRefOid"], row["headTree"])
            )
        )
        require(
            row["state"] == "MERGED"
            and row["baseRefName"] == "main"
            and type(number) is int
            and number > 0
            and number not in numbers
        )
        require(previous is None or previous == base)
        require(
            git(root, "show", "-s", "--format=%P %T", rev).decode().split()
            == [base, row["headTree"]]
        )
        require(
            git(
                root,
                "diff",
                "--no-renames",
                "--ignore-submodules=none",
                "--name-only",
                "-z",
                base,
                rev,
            )
            == TARGET.encode() + b"\0"
        )
        require(git(root, "ls-tree", rev, "--", TARGET).startswith(b"100644 blob "))
        plan = load(folder / f"sdk-{rev[:8]}-review.json")
        capture = load(folder / f"sdk-{rev[:8]}-ci.json")
        require(set(plan["runs"]) == set(ci.ROLE_RUNS))
        evidence = ci.inspect(capture, tracking=rev, plan=plan, pin=row["review_pin"])
        require(evidence["verified"] is True and runs.isdisjoint(evidence["runs"]))
        runs.update(evidence["runs"])
        extra = {}
        if paired:
            from .sdk_branch_inventory import inventory

            require(git(root, 'show', '-s', '--format=%H %P %T', row['headRefOid']).decode().split()
                    == [row['headRefOid'], base, row['headTree']])
            capture = load(folder / f"sdk{number}-premerge.json")
            require(digest(capture) == row['branch_pin'])
            checks = inventory(capture, row['headRefOid'], row['headRefName'])
            require(runs.isdisjoint(checks['runs']))
            runs.update(checks['runs'])
            extra['branch_checks'] = checks
        numbers.add(number)
        previous = rev
        results.append(
            dict(
                number=number, base=base, head=row["headRefOid"], tree=row["headTree"], ci=evidence, **extra
            )
        )
    for path, raw in saved.items():
        require(path.resolve(strict=True) == path and inputs.load(path) == raw)
    guard()
    return dict(
        scope="historical SDK storage integrations only",
        manifest=pin,
        deliveries=results,
        runs=len(runs),
        jobs=sum(x["ci"]["jobs"] + x.get('branch_checks', {}).get('jobs', 0) for x in results),
        steps=sum(x["ci"]["steps"] + x.get('branch_checks', {}).get('steps', 0) for x in results),
        approval=None,
        acceptance=None,
        live_handover=False,
        dispatch_authorized=False,
    )


def extend(root, manifest, pin, proposed, review_pin, branch, destination, guard):
    """Append one independently pinned merged capture without changing prior evidence."""
    import tempfile
    from ozagia.core.project_backup import _publish_no_replace
    from .portfolio_handoff import retain

    manifest,proposed,branch,destination=[Path(f).absolute() for f in (manifest,proposed,branch,destination)]
    parent=destination.parent
    sources={}
    def read(path):
        guard()
        require(path.resolve(strict=True)==path)
        raw=inputs.load(path)
        require(raw and sources.setdefault(path,raw)==raw)
        return inputs.parse(raw)
    def stable():
        guard()
        require(not any(os.path.lexists(d/n) for d in directories for n in ('STOP','PAUSE')))
        for d,info in directories.items():
            require(d.resolve(strict=True)==d and os.path.samestat(d.lstat(),info))
        require(parent.stat().st_uid==os.geteuid() and not parent.stat().st_mode&0o077)
    directories={d:d.lstat() for d in (manifest.parent,proposed.parent,branch.parent,parent)}
    stable()
    require(not os.path.lexists(destination))
    history=read(manifest)
    require(digest(history)==pin and history['schema']=='org.ozagia.sdk-storage-history/2')
    previous=compare(root,manifest,pin)
    capture=read(proposed)
    plan=capture['plan']
    revision=plan['revision']
    ci.reviewed_input(plan,review_pin,revision)
    require(capture['status']=='review_required' and capture['verified'] is False
            and capture['proposed_pin']==review_pin and capture['approval'] is None
            and capture['acceptance'] is None and capture['dispatch_authorized'] is False)
    require(capture['run_file']==plan['capture']+'-runs.json' and capture['capture']==plan['capture'])
    runs=read(proposed.parent/capture['run_file'])
    pr=capture['pr']
    require(pr['state']=='MERGED' and pr['mergeCommit']['oid']==revision and pr['isCrossRepository'] is False
            and pr['baseRefName']=='main' and pr['baseRefOid']==previous['deliveries'][-1]['ci']['revision']
            and type(pr['number']) is int and pr['number']>0)
    before=read(branch)
    from .sdk_branch_inventory import inventory
    require(inventory(before,pr['headRefOid'],pr['headRefName'])==capture['branch_checks'])
    require(ci.inspect(runs,tracking=revision,plan=plan,pin=review_pin)['verified'] is True)
    tree=git(root,'rev-parse',revision+'^{tree}').decode().strip()
    row={k:pr[k] for k in ('baseRefName','baseRefOid','headRefOid','mergeCommit','number','state','headRefName')}
    row.update(headTree=tree,review_pin=review_pin,branch_pin=digest(before))
    rows=history['rows']+[row]
    require(len(rows)<=32)
    with tempfile.TemporaryDirectory(dir=parent) as stage:
        pending=Path(stage)/'history'
        pending.mkdir(mode=0o700)
        for old in previous['deliveries']:
            prefix='sdk-'+old['ci']['revision'][:8]
            for name in (prefix+'-review.json',prefix+'-ci.json','sdk'+str(old['number'])+'-premerge.json'):
                path=manifest.parent/name
                read(path)
                retain(pending,name,sources[path],stable)
        updated=dict(history,rows=rows)
        new_pin=digest(updated)
        prefix='sdk-'+revision[:8]
        for name,value in ((prefix+'-review.json',plan),(prefix+'-ci.json',runs),
                           ('sdk'+str(pr['number'])+'-premerge.json',before),('history.json',updated)):
            retain(pending,name,json.dumps(value,sort_keys=True).encode(),stable)
        result=compare(root,pending/'history.json',new_pin)
        require(result['deliveries'][:-1]==previous['deliveries'])
        retain(pending,'report.json',json.dumps(result,sort_keys=True).encode(),stable)
        stable()
        require(all(path.resolve(strict=True)==path and inputs.load(path)==raw for path,raw in sources.items()))
        stable()
        _publish_no_replace(pending,destination)
        fd=os.open(parent,os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    stable()
    require(compare(root,destination/'history.json',new_pin)==result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pin")
    parser.add_argument('--extend',nargs=4,metavar=('PROPOSED','REVIEW_PIN','BRANCH_CAPTURE','DESTINATION'))
    parser.add_argument('--controls',type=Path)
    args = parser.parse_args()
    if args.extend:
        if not args.controls:
            parser.error('--extend requires --controls')
        controls=args.controls.absolute()
        info=controls.lstat()
        def guard():
            require(controls.resolve(strict=True)==controls and controls.is_dir() and os.path.samestat(info,controls.lstat()))
            require(not any(os.path.lexists(d/n) for d in (controls,controls.parent,args.checkout,args.checkout/'.ozagia')
                            for n in ('STOP','PAUSE')))
        result=extend(args.checkout,args.manifest,args.pin,*args.extend,guard)
    else:
        result=compare(args.checkout,args.manifest,args.pin)
    print(json.dumps(result,sort_keys=True))
