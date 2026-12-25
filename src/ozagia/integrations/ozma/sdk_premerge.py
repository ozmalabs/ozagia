"""Capture the live SDK checks for a pinned storage or interaction PR. Read only."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time

from ozagia.core.consumer_intake import LIMIT, load, parse
from ozagia.core.project_backup import _publish_no_replace
from ozagia.core import sdk_tracking_ci
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from .local_authority import require
from .sdk_branch_inventory import inventory
from .sdk_history_check import change_paths
from .sdk_history_check import TARGET as TARGET


def github(*args):
    with tempfile.TemporaryDirectory() as tmp:
        return parse(subprocess.check_output(['gh', *args, '-R','github.com/ozmalabs/ozma-sdk'],
            cwd=tmp, env=dict(os.environ,GH_PROMPT_DISABLED='1'), timeout=45))


def reviewed_paths(base, head, tree, interaction):
    if interaction == 'json-response':
        from . import stream_ci
        require((base, head, tree) == (stream_ci.QUERY_MERGED, stream_ci.JSON_HEAD, stream_ci.JSON_TREE))
        return b'typescript/src/web-service.ts\0typescript/test/web-service.test.ts\0'
    if interaction == 'stream-query':
        from . import stream_ci
        require((base, head, tree) == (stream_ci.MERGED, stream_ci.QUERY_HEAD, stream_ci.QUERY_TREE))
        return b'typescript/src/web-service.ts\0typescript/test/web-service.test.ts\0'
    if interaction == 'stream-subject':
        require((base, head, tree) == ('1b2a03ff7bb1cbb579761e2cf21c21a42157cf26',
                                      '5bf6b75c24fb45e7c832536e293e61f0b123bde0',
                                      'c03ddd2aaef9d761d973554467c81d5b00d1482c'))
        return b'typescript/src/web-service.ts\0typescript/test/web-service.test.ts\0'
    if interaction == 'decoded-snapshot':
        require((base, head, tree) == ('c0c8636cd927a49347de0bc691f25a369d14a201',
                                      '4476d531bc751d4cc18937d6592dc0d2bdc76a9d',
                                      'a76a4ac44c07f49d8744c309706c71b333cb05b5'))
        return b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/ozagia.rs\0'
    if interaction == 'web-subject':
        require((base, head, tree) == ('1052cb7241d7934eb8a0612f1c85417f9ffd4aac',
                                      'da66098f46f1144d684844269a2c2fc3c39daac1',
                                      'babe157d2958a1555ec1cec58bd30b0c57b5ee73'))
        return b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/ozagia.rs\0'
    require(type(interaction) is bool)
    if not interaction:
        return change_paths(base, tree)
    require((base, head, tree) == ('cd8ac6cdf83321c35fdd50e0b4814a4b1fc162cb',
                                  '0405f4c70e772e468f4c56bac903be5e5575c40b',
                                  '5c10fa3d7f38001853c041c062e4e96e55074894'))
    return b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/hosts.rs\0'


def capture(root, number, base, head, tree, controls, *, merged=None, before=None, checkpoint=None, interaction=False):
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
        require(git(root,'diff','--no-renames','--name-only','-z',base,head)==reviewed_paths(base,head,tree,interaction))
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
    stream = interaction in ('stream-subject', 'stream-query', 'json-response')
    if stream:
        from . import stream_ci
        pair = {'stream-query': (77, stream_ci.QUERY_BRANCH), 'stream-subject': (76, stream_ci.BRANCH),
                'json-response': (78, stream_ci.JSON_BRANCH)}[interaction]
        require((number, first['headRefName']) == pair)
    def discover():
        if not stream:
            return sdk_tracking_ci.discover_revision(merged,guard)
        runs = github('run','list','--commit',merged,'--branch','main','--event','push','--limit','5',
                      '--json','name,databaseId')
        require(len(runs) == 3 and {r['name'] for r in runs} == set(stream_ci.JOBS))
        return dict(status='review_required', runs={r['name']: r['databaseId'] for r in runs})
    check = stream_ci.inventory if stream else inventory
    if merged:
        prior, pin = before
        require(digest(prior)==pin)
        checked=check(prior,head,first['headRefName'])
        discovered=discover()
        require(discovered['status']=='review_required' and set(discovered['runs'])==set(stream_ci.JOBS if stream else sdk_tracking_ci.ROLE_RUNS))
        ids=list(discovered['runs'].values())
        require(set(ids).isdisjoint(checked['runs']))
    else:
        runs = github('run','list','--commit',head,'--limit','5','--json','databaseId')
        require(type(runs) is list and len(runs)==(3 if stream else 4))
        ids = [r['databaseId'] for r in runs]
        require(all(type(i) is int and i>0 for i in ids) and len(set(ids))==len(runs))
    rows = []
    for i in sorted(ids):
        guard()
        row = github('run','view',str(i),'--json','attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId')
        require(row['databaseId']==i)
        rows.append(row)
    if merged:
        require(discover()==discovered)
        plan=dict(schema='org.ozagia.sdk-ci-review/1',revision=merged,capture=digest(rows),runs=discovered['runs'])
        if stream:
            stream_ci.inspect(rows, merged, plan, digest(plan))
        result=dict(status='review_required',plan=plan,proposed_pin=digest(plan),branch_checks=checked,verified=False)
    else:
        result = check(rows,head,first['headRefName'])
    require(pr()==first)
    guard()
    return dict(result,pr=first,capture=digest(rows),rows=rows,approval=None,acceptance=None,dispatch_authorized=False)


@contextmanager
def capacity_slot(lock, folder, controls, wait):
    info=lock.lstat()
    if not wait:
        with lock.open('rb') as capacity:
            fcntl.flock(capacity,fcntl.LOCK_EX|fcntl.LOCK_NB)
            require(os.path.samestat(info,os.fstat(capacity.fileno())))
            yield info
        return
    from .sdk_events import _capacity
    deadline=time.monotonic()+300
    dirs={folder,controls}
    identities={d:d.lstat() for d in dirs}
    with subprocess.Popen(['setpriv','--pdeathsig','TERM','--','inotifywait','-m','-e',
                           'create,moved_to,moved_from,delete,move_self,delete_self','--format','%e','--',*sorted(dirs)],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                          env={'PATH':'/usr/bin','LC_ALL':'C'}) as monitor:
        try:
            for _ in range(2):
                require(select.select([monitor.stderr],[],[],10)[0])
                line=monitor.stderr.readline()
            require(line.strip()==b'Watches established.')
            def current():
                require(all(os.path.samestat(d.lstat(),i) for d,i in identities.items()))
                require(not any(os.path.lexists(d/n) for d in dirs for n in ('STOP','PAUSE')))
                if time.monotonic()>=deadline:
                    raise TimeoutError('shared capacity unavailable after 300 seconds')
            while True:
                current()
                with _capacity((lock,info),monitor.stdout,deadline=deadline) as acquired:
                    current()
                    if acquired:
                        monitor.terminate()
                        yield info
                        return
                require(monitor.stdout.readline())
        finally:
            if monitor.poll() is None:
                monitor.terminate()


def retain(folder, lock, *, wait_capacity=False, guard=None, **options):
    folder,lock=Path(folder).absolute(),Path(lock).absolute()
    identity=folder.lstat()
    with capacity_slot(lock,folder,Path(options['controls']).absolute(),wait_capacity) as info:

        def checkpoint():
            if guard is not None:
                guard()
            require(not any(os.path.lexists(Path(options['controls'])/n) for n in ('STOP','PAUSE')))
            require(os.path.samestat(lock.lstat(),info))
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
    parser.add_argument('--wait-capacity',action='store_true',help='wait at most five minutes while monitoring controls')
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument('--interaction',action='store_true',help='require the exact reviewed Rust interaction replay change')
    profile.add_argument('--json-response',dest='interaction',action='store_const',const='json-response')
    profile.add_argument('--stream-query',dest='interaction',action='store_const',const='stream-query',
                         help='require the reviewed TypeScript query snapshot fix')
    profile.add_argument('--stream-subject',dest='interaction',action='store_const',const='stream-subject',
                         help='require the reviewed TypeScript stream subject fix')
    profile.add_argument('--decoded-snapshot',dest='interaction',action='store_const',const='decoded-snapshot',
                         help='require the reviewed Rust route snapshot comparison')
    profile.add_argument('--web-subject',dest='interaction',action='store_const',const='web-subject',
                         help='require the reviewed Rust web subject comparison')
    options=vars(parser.parse_args())
    if options['merged']:
        revision,path,pin=options['merged']
        options.update(merged=revision,before=(parse(load(Path(path))),pin))
    print(json.dumps(retain(**options),sort_keys=True))
