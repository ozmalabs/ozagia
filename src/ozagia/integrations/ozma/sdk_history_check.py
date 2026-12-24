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

def change_paths(base, tree):
    """Only the reviewed simultaneous-page repair also changes the reference model."""
    paths = TARGET.encode() + b'\0'
    if (base, tree) == ('7397bc64bef9321492d5c49f4bfadf282f29450d',
                        '950e79acc57d979088fa4bf911345a8444faf472'):
        paths += b'tools/storage_reference.py\0'
    return paths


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
            == change_paths(base, row['headTree'])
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


def deliver(root,manifest,pin,controls,reservation,completed_pin):
    """Relay an independently pinned paired delivery to its exact private candidate."""
    from hashlib import sha256
    from .portfolio_handoff import retain
    from .sdk_events import owner

    folder=Path(reservation).absolute()
    inbox=folder/'inbox'
    work=folder/'work'
    results=work/'results'
    manifest=Path(manifest).absolute()
    controls=Path(controls).absolute()
    directories=(folder,inbox,work,results,folder/'operations',work/'sdk',controls,controls.parent,
                 manifest.parent,Path(root).absolute())
    ids={d:d.lstat() for d in directories}
    def guard():
        for d,info in ids.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        for d in (folder,inbox,work,folder/'operations'):
            require(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077)
    guard()
    with owner(inbox):
        report=compare(root,manifest,pin)
        last=report['deliveries'][-1]
        head=last['head']
        require(re.fullmatch('[0-9a-f]{40}',head) and last['branch_checks']['revision']==head)
        data=inputs.parse(inputs.load(manifest))
        require(digest(data)==pin and data['schema']=='org.ozagia.sdk-storage-history/2')
        review=data['rows'][-1]['review_pin']
        prefix=manifest.parent/('sdk-'+last['ci']['revision'][:8])
        plan=prefix.with_name(prefix.name+'-review.json')
        runs=prefix.with_name(prefix.name+'-ci.json')
        raw=inputs.load(plan)
        require(digest(inputs.parse(raw))==review)
        notice=json.dumps(dict(candidate=head,pin=review),sort_keys=True).encode()
        def check():
            guard()
            payload=inputs.load(results/'comparison.json')
            require(sha256(payload).hexdigest()==completed_pin)
            summary=inputs.parse(payload)
            require(summary['status']=='review_required' and summary['candidate']==head
                    and summary['sdk'] is None and summary['sdk_capture'] is None)
            from .sdk_self_check import pinned_report
            first,stable=pinned_report(results/'first.json',summary['first_pin'],guard)
            prepared=inputs.parse(first)['prepared']
            require((prepared['candidate'],prepared['base'],prepared['tree'])==(head,last['base'],last['tree']))
            require(inputs.load(plan)==raw and digest(inputs.parse(inputs.load(manifest)))==pin)
            live=ci.reconcile(controls,runs,plan_path=plan,pin=review)
            require(live['verified'] is True and live['review_digest']==review
                    and all(live[k]==v for k,v in last['ci'].items()))
            stable()
            guard()
        check()
        target=inbox/(head+'.plan.json')
        marker=inbox/(head+'.review.json')
        reused=os.path.lexists(marker)
        if not os.path.lexists(target):
            require(not reused)
            retain(inbox,target.name,raw,check)
        def ready():
            check()
            require(inputs.load(target)==raw)
        ready()
        if not reused:
            retain(inbox,marker.name,notice,ready)
        require(inputs.parse(inputs.load(marker))==inputs.parse(notice))
        ready()
        return dict(candidate=head,review=review,reused=reused,revision=last['ci']['revision'],
                    approval=None,acceptance=None,dispatch_authorized=False)


def await_history(root,manifest,pin,controls,reservation,completed_pin,lock,*,timeout=1800):
    """A separately reviewed history may arrive after the private supervisor parks."""
    from .sdk_premerge import capacity_slot

    manifest,controls,folder,lock=[Path(p).absolute() for p in (manifest,controls,reservation,lock)]
    require(manifest.name=='history.json' and re.fullmatch('[0-9a-f]{64}',pin)
            and re.fullmatch('[0-9a-f]{64}',completed_pin))
    parent=manifest.parent.parent
    dirs={parent,controls,controls.parent,folder,folder/'inbox',folder/'operations',folder/'work',
          folder/'work/results',folder/'work/sdk',Path(root).absolute()}
    guard,capacity_id=wait_inventory(manifest,dirs,lock,timeout)
    with capacity_slot(lock,folder/'inbox',controls,True) as info:
        guard()
        require(os.path.samestat(capacity_id,info))
        return deliver(root,manifest,pin,controls,folder,completed_pin)



def wait_inventory(manifest,dirs,lock,timeout):
    """Subscribe before checking the directory. The caller verifies its independent pin."""
    import select
    import subprocess
    import time
    parent=manifest.parent.parent
    require(manifest.name=='history.json' and parent in dirs and 0<timeout<=3600)
    deadline=time.monotonic()+timeout
    ids={d:d.lstat() for d in dirs}
    capacity_id=lock.lstat()
    def guard():
        for d,info in ids.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(parent.stat().st_uid==os.geteuid() and not parent.stat().st_mode&0o077)
        require(lock.resolve(strict=True)==lock and os.path.samestat(capacity_id,lock.lstat()))
    guard()
    with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                           'create,moved_to,move_self,delete_self,attrib,delete,moved_from','--format','%e','--',*dirs],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                          env={'PATH':'/usr/bin','LC_ALL':'C'}) as monitor:
        try:
            for _ in range(2):
                require(select.select([monitor.stderr],[],[],10)[0])
                line=monitor.stderr.readline()
            require(line.strip()==b'Watches established.')
            while True:
                guard()
                if time.monotonic()>=deadline:
                    raise TimeoutError('reviewed history unavailable')
                if os.path.lexists(manifest.parent):
                    break
                if not select.select([monitor.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                    guard()
                    raise TimeoutError('reviewed history unavailable')
                require(monitor.stdout.readline())
        finally:
            monitor.terminate()
    require(manifest.parent.resolve(strict=True)==manifest.parent and manifest.parent.is_dir())
    ids[manifest.parent]=manifest.parent.lstat()
    guard()
    return guard,capacity_id

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pin")
    parser.add_argument('--extend',nargs=4,metavar=('PROPOSED','REVIEW_PIN','BRANCH_CAPTURE','DESTINATION'))
    parser.add_argument('--controls',type=Path)
    parser.add_argument('--deliver',nargs=2,metavar=('RESERVATION','COMPLETED_PIN'))
    parser.add_argument('--await-history',type=Path,metavar='CAPACITY_LOCK')
    args = parser.parse_args()
    if args.await_history and not args.deliver:
        parser.error('--await-history requires --deliver')
    if args.deliver:
        if args.extend or not args.controls:
            parser.error('--deliver requires --controls and a separately pinned existing history')
        if args.await_history:
            result=await_history(args.checkout,args.manifest,args.pin,args.controls,*args.deliver,args.await_history)
        else:
            result=deliver(args.checkout,args.manifest,args.pin,args.controls,*args.deliver)
    elif args.extend:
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
