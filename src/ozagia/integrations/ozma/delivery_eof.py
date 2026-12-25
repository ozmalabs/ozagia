"""Repair one new Python file's extra final LF in a disposable, remote-free checkout."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from ozagia.edit import txn
from . import overview_transfer, sdk_events
from .catalog_follow import once
from .delivery_submission import changes
from .local_authority import require
from .sdk_premerge import capacity_slot


def git(repo,*args,code=0):
    proc = subprocess.run(['git','-c','core.hooksPath=/dev/null',*args],cwd=repo,timeout=10,
        env=dict(PATH='/usr/bin:/bin',HOME='/nonexistent',LC_ALL='C',GIT_ALLOW_PROTOCOL='file',
                 GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',GIT_NO_REPLACE_OBJECTS='1'),
        capture_output=True)
    require(proc.returncode==code)
    return proc.stdout


def candidate(raw,diagnostic):
    match = re.fullmatch(rb'(src/ozagia/integrations/ozma/[a-z0-9_]+\.py):([1-9][0-9]{0,5}): new blank line at EOF\.\n',diagnostic)
    require(match and 3<=len(raw)<=65536 and raw.endswith(b'\n\n') and raw[-3:]!=b'\n\n\n'
            and b'\r' not in raw and b'\0' not in raw and raw.count(b'\n')==int(match[2]))
    path = match[1].decode()
    before, after = raw.decode(), raw[:-1].decode()
    # Compare syntax trees, including type comments, without executing the file.
    import ast
    require(ast.dump(ast.parse(before,type_comments=True))==ast.dump(ast.parse(after,type_comments=True)))
    return path,after


def worker(folder, controls, actor):
    repo = folder/'checkout'
    start = parse(load(folder/'repair.start'))
    base,source,path,blob,epoch,parent = start
    require(actor in ('producer','checker') and parent==os.getppid() and folder.resolve(strict=True)==folder)
    require(folder.stat().st_uid==os.geteuid() and not folder.stat().st_mode&0o077)
    require(all(re.fullmatch('[0-9a-f]{40}',v) for v in (base,source)))
    require(re.fullmatch('src/ozagia/integrations/ozma/[a-z0-9_]+[.]py',path))
    require(os.environ.get('OZAGIA_STATE_DIR')==str(folder/'state'))
    key = digest(start)

    def stopped():
        return (os.getppid()!=parent or parse(load(folder/'repair.start'))!=start or
                any(os.path.lexists(d/n) for d in (controls,controls.parent,folder,folder.parent,repo,repo/'.ozagia')
                    for n in ('STOP','PAUSE')))

    def apply(generation,revision):
        require(generation==revision==1 and not stopped() and not git(repo,'remote'))
        require(git(repo,'rev-parse','HEAD').decode().strip()==source)
        raw = git(repo,'show',source+':'+path)
        require(sha256(raw).hexdigest()==blob)
        observations = []
        if actor=='producer':
            require(not git(repo,'status','--porcelain'))
            name,text = candidate(raw,git(repo,'diff','--check',base,source,code=2))
            require(name==path)
            for before,after in ((raw,text),(raw[:-1],raw.decode()),(raw,text)):
                src = txn.read_source(repo,path,suffixes=('.py',),max_bytes=65536,error_cls=ValueError)
                require(src.raw==before and not stopped() and time.time_ns()//1000000+12000<lease['expiresAt'])
                backup = txn.write_source(repo,src,after,error_cls=ValueError)
                require(Path(backup).read_bytes()==before and src.path.read_bytes()==after.encode())
                observations.append(sha256(src.path.read_bytes()).hexdigest())
                if after==raw.decode():
                    require(not git(repo,'diff','--name-only'))
            require(not stopped() and time.time_ns()//1000000+11000<lease['expiresAt'])
            git(repo,'add','--',path)
        else:
            require(git(repo,'diff','--cached','--name-only',source)==(path+'\n').encode())
            require(git(repo,'show',':'+path)+b'\n'==raw and not git(repo,'diff','--cached','--check',base))
            require(not git(repo,'ls-files','--others','--exclude-standard'))
        require(not git(repo,'diff','--name-only') and not stopped())
        return dict(pid=os.getpid(),tree=git(repo,'write-tree').decode().strip(),role=actor,observations=observations)

    with sdk_events.dependent_owner(repo):
        leases = overview_transfer.participant(folder,key,epoch,actor,stopped)
        lease = leases.acquire(overview_transfer.ROLES[actor],60000,request_id='claim.'+actor)
        try:
            result = leases.fenced(lease,'stage' if actor=='producer' else 'compare',apply)
            require(not stopped() and time.time_ns()//1000000<lease['expiresAt'])
        finally:
            leases.release(lease,request_id='release.'+actor)
        return result


def repair(root,base,source,path,folder,controls,lock):
    require(all(re.fullmatch('[0-9a-f]{40}',x) for x in (base,source)))
    require(re.fullmatch('src/ozagia/integrations/ozma/[a-z0-9_]+[.]py',path))
    dirs = {d:d.lstat() for d in (root,folder,folder.parent,controls,controls.parent)}
    capacity = stamp(lock)
    repo = folder/'checkout'

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
        require(capacity and stamp(lock)==capacity and folder.stat().st_uid==os.geteuid() and not folder.stat().st_mode&0o077)
        require(not any(os.path.lexists(d/n) for d in (*dirs,repo,repo/'.ozagia',root/'.ozagia') for n in ('STOP','PAUSE')))

    guard()
    require(not any(folder.is_relative_to(d) or d.is_relative_to(folder) for d in (root,controls)))
    with sdk_events.owner(folder),capacity_slot(lock,folder,controls,True):
        guard()
        require(git(root,'merge-base',base,source).decode().strip()==base)
        paths = git(root,'diff','--name-only',base,source).decode().splitlines()
        require(path in changes(['REPO_SHAPE.md',*paths]))
        require(not git(root,'ls-tree',base,'--',path) and git(root,'ls-tree',source,'--',path).startswith(b'100644 blob '))
        raw = git(root,'show',source+':'+path)
        require(candidate(raw,git(root,'diff','--check',base,source,code=2))[0]==path)
        changed = sha256(raw[:-1]).hexdigest()
        expected = [changed,sha256(raw).hexdigest(),changed]
        binding = [base,source,path,sha256(raw).hexdigest()]
        if os.path.lexists(folder/'repair.start'):
            saved = parse(load(folder/'repair.start'))
            require(saved[:4]==binding and len(saved)==6)
            binding = saved
        else:
            require(not any(folder.iterdir()))
            binding.extend([time.time_ns()//1000000,os.getpid()])

        def run():
            guard()
            git(folder,'init','-q','--template=',repo)
            git(repo,'fetch','--no-tags',root,source)
            git(repo,'checkout','-q','--detach',source)
            results = []
            for actor in ('producer','checker'):
                guard()
                out = subprocess.check_output([sys.executable,'-IB','-m','ozagia.integrations.ozma.delivery_eof',
                    '--folder',folder,'--controls',controls,'--actor',actor],timeout=90,
                    env=dict(PATH='/usr/bin:/bin',HOME=str(folder),OZAGIA_STATE_DIR=str(folder/'state')))
                results.append(parse(out))
            require(results[0]['observations']==expected and results[1]['observations']==[])
            return dict(producer=results[0],checker=results[1],rollback='restored',approval=None,acceptance=None,
                        dispatch_authorized=False,publication_authorized=False)

        result,pin = once(folder,'repair',binding,run,guard)
        row = parse(load(result))
        require(row['producer']['observations']==expected and row['checker']['observations']==[])
        require(row['producer']['role']=='producer' and row['checker']['role']=='checker' and row['rollback']=='restored')
        require(row['producer']['pid']!=row['checker']['pid'] and row['producer']['tree']==row['checker']['tree']
                and row['approval'] is row['acceptance'] is None and row['dispatch_authorized'] is row['publication_authorized'] is False)
        tree = row['checker']['tree']
        require(repo.resolve(strict=True)==repo and not git(repo,'remote') and git(repo,'rev-parse','HEAD').decode().strip()==source)
        require(git(repo,'diff','--cached','--name-only',tree)==b'' and not git(repo,'diff','--name-only'))
        require(re.fullmatch('[0-9a-f]{40}',tree) and git(repo,'diff','--name-only',source,tree)==(path+'\n').encode())
        require(git(repo,'show',tree+':'+path)==raw[:-1] and not git(repo,'diff','--check',base,tree))
        db = folder/'roles.sqlite'
        require(db.resolve(strict=True)==db and not any(os.path.lexists(folder/n) for n in ('roles.sqlite-wal','roles.sqlite-journal')))
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True)) as conn:
            entries = [json.loads(r) for r, in conn.execute('SELECT ref FROM delta_ledger ORDER BY seq')]
            require(conn.execute('SELECT role,generation,lease FROM role_current ORDER BY role').fetchall()==[('review',1,None),('writer',1,None)])
        require([(r['agent'],r['role'],r['action']) for r in entries]==[(a,b,c) for a,b in [('producer','writer'),('checker','review')] for c in ('acquire','release')])
        for first,last in zip(entries[::2],entries[1::2]):
            lease = first['result']
            require(lease['graph']==digest(binding) and lease['epoch']==binding[4] and lease['holder']['agent']==first['agent']
                    and last['result']==dict(action='release',id=lease['id'],revision=1))
        guard()
        return dict(row,receipt=pin,ledger=digest(entries),vacant=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','controls','root','lock'):
        parser.add_argument('--'+name,type=lambda p:Path(p).absolute())
    for name in ('actor','base','source','path'):
        parser.add_argument('--'+name)
    args = vars(parser.parse_args())
    actor = args.pop('actor')
    print(json.dumps(worker(args['folder'],args['controls'],actor) if actor else repair(**args),sort_keys=True))
