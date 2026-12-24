"""Capture the four live SDK checks for a pinned open storage PR. Read only."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.consumer_intake import LIMIT, load, parse
from ozagia.core.project_backup import _publish_no_replace
from ozagia.core import sdk_tracking_ci
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from .local_authority import require
from .sdk_branch_inventory import inventory
from .sdk_history_check import TARGET


def github(*args):
    with tempfile.TemporaryDirectory() as tmp:
        return parse(subprocess.check_output(['gh', *args, '-R','github.com/ozmalabs/ozma-sdk'],
            cwd=tmp, env=dict(os.environ,GH_PROMPT_DISABLED='1'), timeout=45))


def capture(root, number, base, head, tree, controls, *, merged=None, before=None, checkpoint=None):
    root, controls = Path(root).absolute(), Path(controls).absolute()
    require(type(number) is int and number>0 and all(re.fullmatch('[a-f0-9]{40}',s) for s in (base,head,tree)))
    require((merged is None and before is None) or (isinstance(merged,str) and re.fullmatch('[a-f0-9]{40}',merged)
            and merged not in (base,head) and before is not None))
    identities = {d:d.lstat() for d in (root,controls)}

    def guard():
        if checkpoint is not None:
            checkpoint()
        for d,info in identities.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
        require(not any(os.path.lexists(d/k) for d in (root,root.parent,root/'.ozagia',controls) for k in ('STOP','PAUSE')))
        require(git(root,'show','-s','--format=%H %P %T',head).decode().split()==[head,base,tree])
        require(git(root,'diff','--no-renames','--name-only','-z',base,head)==TARGET.encode()+b'\0')
        if merged:
            require(git(root,'show','-s','--format=%H %P %T',merged).decode().split()==[merged,base,tree])

    def pr():
        guard()
        fields='number,headRefName,baseRefName,headRefOid,baseRefOid,state,isCrossRepository,'
        row = github('pr','view',str(number),'--json',fields+('mergeCommit' if merged else 'mergeStateStatus'))
        require(row['number']==number and row['isCrossRepository'] is False
                and row['headRefOid']==head and row['baseRefOid']==base and row['baseRefName']=='main'
                and re.fullmatch('dev/[a-zA-Z0-9_.-]+',row['headRefName']))
        if merged:
            require(row['state']=='MERGED' and row['mergeCommit']['oid']==merged)
        else:
            require(row['state']=='OPEN' and row['mergeStateStatus']=='CLEAN')
        return row

    first = pr()
    guard()
    if merged:
        prior, pin = before
        require(digest(prior)==pin)
        checked=inventory(prior,head,first['headRefName'])
        discovered=sdk_tracking_ci.discover_revision(merged,guard)
        require(discovered['status']=='review_required' and set(discovered['runs'])==set(sdk_tracking_ci.ROLE_RUNS))
        ids=list(discovered['runs'].values())
        require(set(ids).isdisjoint(checked['runs']))
    else:
        runs = github('run','list','--commit',head,'--limit','5','--json','databaseId')
        require(type(runs) is list and len(runs)==4)
        ids = [r['databaseId'] for r in runs]
        require(all(type(i) is int and i>0 for i in ids) and len(set(ids))==4)
    rows = []
    for i in sorted(ids):
        guard()
        row = github('run','view',str(i),'--json','attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId')
        require(row['databaseId']==i)
        rows.append(row)
    if merged:
        require(sdk_tracking_ci.discover_revision(merged,guard)==discovered)
        plan=dict(schema='org.ozagia.sdk-ci-review/1',revision=merged,capture=digest(rows),runs=discovered['runs'])
        result=dict(status='review_required',plan=plan,proposed_pin=digest(plan),branch_checks=checked,verified=False)
    else:
        result = inventory(rows,head,first['headRefName'])
    require(pr()==first)
    guard()
    return dict(result,pr=first,capture=digest(rows),rows=rows,approval=None,acceptance=None,dispatch_authorized=False)


def retain(folder, lock, **options):
    folder,lock=Path(folder).absolute(),Path(lock).absolute()
    identity=folder.lstat()
    with lock.open('rb') as capacity:
        fcntl.flock(capacity,fcntl.LOCK_EX|fcntl.LOCK_NB)

        def checkpoint():
            require(not any(os.path.lexists(Path(options['controls'])/n) for n in ('STOP','PAUSE')))
            require(os.path.samestat(lock.lstat(),os.fstat(capacity.fileno())))
            require(folder.resolve(strict=True)==folder and os.path.samestat(identity,folder.lstat())
                    and identity.st_uid==os.geteuid() and not folder.stat().st_mode & 0o077)
            require(not any(os.path.lexists(folder/n) for n in ('STOP','PAUSE')))

        checkpoint()
        row=capture(**options,checkpoint=checkpoint)
        raw=json.dumps(row.pop('rows'),sort_keys=True,allow_nan=False).encode()
        require(len(raw)<=LIMIT and digest(parse(raw))==row['capture'])
        target=folder/(row['capture']+'-runs.json')
        checkpoint()
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            pending=Path(tmp)/'runs'
            with pending.open('xb') as out:
                os.fchmod(out.fileno(),0o600)
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            checkpoint()
            if not os.path.lexists(target):
                _publish_no_replace(pending,target)
            require(load(target)==raw and not target.lstat().st_mode & 0o077)
            fd=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        checkpoint()
        return dict(row,run_file=target.name)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('number',type=int)
    for name in ('base','head','tree','controls','folder','lock'):
        parser.add_argument(name)
    parser.add_argument('--merged',nargs=3,metavar=('REVISION','BRANCH_CAPTURE','BRANCH_PIN'))
    options=vars(parser.parse_args())
    if options['merged']:
        revision,path,pin=options['merged']
        options.update(merged=revision,before=(parse(load(Path(path))),pin))
    print(json.dumps(retain(**options),sort_keys=True))
