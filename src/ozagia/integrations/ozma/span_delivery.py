"""Import the separately authored Span squash without claiming local authorship."""
from hashlib import sha256
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import span_revision as span
from .local_authority import require
from .stream_ci import JSON_MERGED

PLAN = '880a5bac523ac557a58a45ba6ca4cffc71ac5e75998d777fd40576db0ac2253c'
MAIN = '1d4458e8dfad5b88f779d87b1e2aac01b5f894c66d7869efcc13323d86951968'
BRANCH = '56f2b47ad9689c4d28f95b28789168d25a63f6ef259d14db9c7e8730a6573480'
EVIDENCE = '90eb2f493c151f30571b97331045cffca3932e222193932e38e1c72993d367fa'
PROPOSAL = 'db594a7004c6db1a8c56dc904437b3cece2b86137c78627198ccf7a2bd6ed0c1'


def inventory(rows,main):
    pin = MAIN if main else BRANCH
    require(digest(rows)==pin)
    revision = span.MERGED if main else span.HEAD
    jobs = []
    for run in rows:
        require(run['event']==('push' if main else 'pull_request') and run['headSha']==revision
                and run['headBranch']==('main' if main else 'draft/ozmaspan') and run['attempt']==1
                and run['status']=='completed' and run['conclusion']=='success')
        jobs.extend(run['jobs'])
    require(len(jobs)==len({j['databaseId'] for j in jobs})==(10 if main else 9))
    require(all(j['status']=='completed' and j['conclusion']=='success' for j in jobs))
    steps = [s for j in jobs for s in j['steps']]
    require([s['name'] for s in steps if s['conclusion']=='skipped']==['Check snapshot version'])
    passed = sum(s['conclusion']=='success' for s in steps)
    require(passed==len(steps)-1==(99 if main else 91))
    return dict(revision=revision,runs=[r['databaseId'] for r in rows],capture=pin,steps=passed,
                skipped=1,verified=True,jobs=len(jobs))


def compare(root,folder,captures,evidence_pin,branch_pin,plan_pin,guard):
    require((evidence_pin,branch_pin,plan_pin)==(EVIDENCE,BRANCH,PLAN))
    dirs = {d:d.lstat() for d in (root,folder,captures)}
    fixed = {}

    def stable():
        guard()
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(f/n) for f in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))

    def read(p):
        fixed[p]=stamp(p)
        stable()
        value=load(p)
        stable()
        return value

    proposal = parse(read(captures/'proposed.json'))
    require(digest(proposal)==PROPOSAL and digest(proposal['plan'])==PLAN and proposal['pr']['number']==79)
    span.verify(original,root,original(root,'show','-s','--format=%H %P %T',span.MERGED).decode().split())
    require(original(root,'rev-parse',span.HEAD+'^{tree}').decode().strip()==span.TREE
            and original(root,'merge-base',JSON_MERGED,span.HEAD).decode().strip()==JSON_MERGED)
    branch = inventory(parse(read(captures/'premerge.json')),False)
    main = inventory(parse(read(captures/(MAIN+'-runs.json'))),True)
    require(main['runs']==proposal['plan']['runs'] and set(main['runs']).isdisjoint(branch['runs']))
    raw = read(folder/'audit.json')
    require(sha256(raw).hexdigest()==EVIDENCE)
    audit = parse(raw)
    require(audit['revision']==span.MERGED and audit['selections']==15 and audit['status']=='matched')
    report = read(folder/'dependents.json')
    require(sha256(report).hexdigest()=='2de8b3add00aa823ef0b7af25b4f0aeb44fb83bcf76154083e897b8704805c31')
    event = parse(report)
    require(event['revision']==span.MERGED and event['consumer']['audit']['vacant'] is True and event['status']=='passed')
    tests = read(folder/'tests.json')
    require(sha256(tests).hexdigest()=='5ee90d096da6b7d22396801a45057932c96f4712debacf804bc6e703859ad37b')
    python = read(folder/'python.log')
    ts = read(folder/'typescript-interop.log')
    require(sha256(python).hexdigest()==parse(tests)['results']['python']['log'] and b'Ran 9 tests' in python
            and python.rstrip().endswith(b'OK') and b'# pass 6' in ts and b'# skipped 0' in ts
            and sha256(ts).hexdigest()=='47ac8fee021609cbd54fd96398846f9a2227b198916c171afaee04eef210c93d')
    stable()
    return dict(status='matched',task='span',base=JSON_MERGED,head=span.HEAD,tree=span.TREE,merged=span.MERGED,
                branch=branch,main=main,python=9,typescript=6,external_fixture='synthetic',provider='local-mock',
                vacant=True,prior_audit=EVIDENCE,authorship='external',live_handover=False,approval=None,
                acceptance=None,dispatch_authorized=False)


def append(root,prior,inputs,guard):
    folder,captures,*pins = inputs
    result = compare(root,Path(folder),Path(captures),*pins,guard)
    require(prior['merged']==JSON_MERGED and prior['task']=='json-response')
    row = prior
    for task in ('json-response','stream-query','stream-subject','decoded-snapshot','web-subject','C2'):
        require(row['task']==task and row['status']=='matched' and row['vacant'] is True
                and set(row['main']['runs']+row['branch']['runs']).isdisjoint(result['main']['runs']+result['branch']['runs']))
        row = row['predecessor']
    return dict(result,predecessor=prior,history=prior['history'])
