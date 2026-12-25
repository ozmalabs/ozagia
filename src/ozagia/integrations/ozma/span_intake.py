"""Read SDK #79's actual tracking selection through both experimental Span readers."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from ozagia.core import bootstrap_review
from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_intake, portfolio_event, sdk_events, sdk_portfolio_readers
from .catalog_follow import once
from .local_authority import require
from .sdk_premerge import capacity_slot
from .stream_ci import JSON_MERGED

HEAD = '237a877eadee9b0a2d86981b875c8ea6ef1f5a2a'
MERGED = '3d1fc269b2361c9c6b358d0385707282c3c2cc27'
TREE = 'f9df3be22ebdd826d948f229d55f0f84fbcc9e57'
CAPTURE = 'dc712778b46c78fc6f38dd4df63f8a7009b82647c191eba42d1789c3edab5ab7'


def hosted(folder,read):
    raw = read(folder/'ci.json')
    require(sha256(raw).hexdigest()==CAPTURE)
    rows = parse(raw)
    require(len(rows)==len({r['id'] for r in rows})==11)
    totals = {}
    for summary in rows:
        raw = read(folder/(str(summary['id'])+'.json'))
        require(sha256(raw).hexdigest()==summary['capture'])
        capture = parse(raw)
        run, page = capture['run'],capture['jobs']
        event = summary['event']
        revision,branch = {'pull_request':(HEAD,'draft/ozmaspan'),'push':(MERGED,'main')}[event]
        require(run['id']==summary['id'] and run['workflow_id']==summary['workflow'] and run['event']==event
                and run['head_sha']==summary['sha']==revision and run['head_branch']==branch and run['run_attempt']==1
                and run['repository']['full_name']==run['head_repository']['full_name']=='ozmalabs/ozma-sdk'
                and run['status']=='completed' and run['conclusion']=='success')
        require(len(page['jobs'])==page['total_count']==summary['jobs'])
        steps = []
        for job in page['jobs']:
            require(job['run_id']==run['id'] and job['head_sha']==revision and job['conclusion']=='success')
            steps.extend(job['steps'])
        skipped = [s['name'] for s in steps if s['conclusion']!='success']
        require(skipped==(['Check snapshot version'] if run['workflow_id']==438942443 else [])
                and all(s['conclusion'] in ('success','skipped') for s in steps))
        require(len(steps)-len(skipped)==summary['success'] and len(skipped)==summary['skipped'])
        count = totals.setdefault(event,dict(runs=0,jobs=0,passed=0,skipped=0))
        for name,n in zip(count,(1,len(page['jobs']),summary['success'],len(skipped)),strict=True):
            count[name]+=n
    return totals


def selection(lines, snapshot, pin, observed):
    found = None
    for line in lines:
        if pin.encode() not in line:
            continue
        row = parse(line)
        if pin not in row['selected']:
            continue
        require(found is None and row['snapshot']==snapshot and row['selected'].count(pin)==1
                and row['dispatch_authorized'] is False and type(row['now_ms']) is int and row['now_ms']>0)
        found = row['now_ms']*1000000
    require(found is not None)
    return dict(schema='org.ozma.span/1',source='ozagia',epoch=snapshot,id=pin,occurrence=pin,attempt='selection1',
                graph=dict(owner='ozagia',id='portfolio-selection',revision=snapshot),edge='sdk-tracking-observation-v1',
                direction='forward',purpose='selection',phase='completed',basis='observed',actor='watcher',
                time_ns=str(found),observed_ns=str(observed),coverage='partial',predecessors=[])


PYTHON = '''import json,sys
sys.path.insert(0,'python')
from ozma_sdk.span import validate_json,SpanError
raw=sys.stdin.read();row=validate_json(raw)
for item in [dict(row,time_ns='0'),dict(row,approval=True),dict(row,predecessors=['/'.join(row[k] for k in ('source','epoch','id'))])]:
    try:validate_json(json.dumps(item))
    except SpanError:continue
    raise ValueError('invalid observation accepted')
print(json.dumps(row))'''
NODE = '''import {validateSpanCaptureJson,emitSpan,spanKey} from '@ozma/sdk';
import {readFileSync} from 'node:fs';import assert from 'node:assert/strict';
const row=JSON.parse(readFileSync(0,'utf8'));
const check=rows=>validateSpanCaptureJson(JSON.stringify(rows));
assert.deepEqual(check([row,row]),[row]);
for(const change of [{time_ns:'0'},{approval:true},{predecessors:[spanKey(row)]}])assert.throws(()=>check([{...row,...change}]));
assert.throws(()=>check([row,{...row,attempt:'different'}]),/conflicting key/);
console.log(emitSpan(check([row])[0]));'''


def readers(sdk,output,row,guard):
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        env = dict(PATH=os.environ['PATH'],HOME=tmp,LANG='C.UTF-8',npm_config_offline='true',
                   npm_config_cache=str(Path.home()/'.npm'),GIT_ALLOW_PROTOCOL='file',GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM='1',GIT_NO_REPLACE_OBJECTS='1')
        repo = Path(tmp)/'sdk'

        def run(cwd,*cmd):
            guard()
            result = subprocess.check_output(cmd,cwd=cwd,env=env,input=json.dumps(row).encode(),timeout=75,stderr=subprocess.PIPE)
            guard()
            return result

        run(tmp,'git','init','-q','--template=',repo)
        run(repo,'git','fetch','--depth=1','--no-tags',sdk,MERGED)
        run(repo,'git','checkout','--detach','-q',MERGED)
        ts = repo/'typescript'
        run(ts,'npm','ci','--offline','--ignore-scripts','--no-fund','--no-audit')
        run(ts,'node_modules/.bin/tsc','-p','tsconfig.json')
        require(parse(run(repo,'/usr/bin/python3','-IB','-c',PYTHON))==row)
        require(parse(run(ts,'node','--input-type=module','-e',NODE))==row)
        return dict(observation=row,python_rejections=3,typescript_rejections=4,retransmissions_collapsed=1,
                    approval=None,acceptance=None,dispatch_authorized=False,live_handover=False)


def intake(folder,output,controls,lock):
    sdk = folder/'sdk'
    dirs = {d:d.lstat() for d in (folder,output,controls,controls.parent,sdk)}
    fixed = {p:stamp(p) for p in (lock,controls/'event-status.json',controls/'stream-events.jsonl')}

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)

    def read(path):
        fixed.setdefault(path,stamp(path))
        guard()
        raw = load(path)
        guard()
        return raw

    guard()
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (controls,folder)))
    with sdk_events.owner(output),capacity_slot(lock,output,controls,True),sdk_events.dependent_owner(sdk) as check:
        def current():
            check(guard)
            require(original(sdk,'show','-s','--format=%H %P %T','HEAD').decode().split()==[MERGED,JSON_MERGED,TREE]
                    and original(sdk,'rev-parse',HEAD+'^{tree}').decode().strip()==TREE)

        current()
        queue,report = bootstrap_review.read_pair(controls)
        status = json.loads(read(controls/'event-status.json'),object_pairs_hook=unique)
        portfolio_event.confirm_watcher(controls,status)
        ranked = sdk_portfolio_readers.select(controls.parent,current)
        key = queue['sdk_tip']['record']
        record = bootstrap_review.read_record(controls/('generated-'+queue['snapshot']),key,queue['snapshot'])
        request = delivery_intake.validate(queue,status,ranked,MERGED,record)
        ci = hosted(folder,read)
        binding = [request,ci,CAPTURE,digest([queue,report]),digest(Path(__file__).read_text())]
        journal = controls/'stream-events.jsonl'
        current()
        with os.fdopen(os.open(journal,os.O_RDONLY|os.O_NOFOLLOW),'rb') as lines:
            require(os.path.samestat(os.fstat(lines.fileno()),journal.lstat()))
            event = selection(lines,queue['snapshot'],key,time.time_ns())
        current()
        path,pin = once(output,'span',binding,lambda:readers(sdk,output,event,current),current)
        saved = parse(read(path))
        require(saved['observation']==dict(event,observed_ns=saved['observation']['observed_ns'])
                and saved['approval'] is saved['acceptance'] is None and saved['dispatch_authorized'] is saved['live_handover'] is False)
        require(bootstrap_review.read_pair(controls)==(queue,report))
        current()
        return dict(saved,receipt=pin,ci=ci,priority=ranked['ranked'][0],sdk=MERGED)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','output','controls','lock'):
        parser.add_argument('--'+name,required=True,type=lambda x:Path(x).absolute())
    print(json.dumps(intake(**vars(parser.parse_args())),sort_keys=True))
