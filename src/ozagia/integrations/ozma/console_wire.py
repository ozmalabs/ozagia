"""Local transport comparison for the reviewed SDK and a disposable console."""
import json
import os
import re
import select
import subprocess
import time
import tempfile
from pathlib import Path

from ozagia.core.consumer_intake import parse
from ozagia.core.migration_delivery import original
from .local_authority import require
from .stream_ci import JSON_MERGED, JSON_TREE

CLIENT = r'''
import {webService} from '@ozma/sdk';
import {Ajv2020} from 'ajv/dist/2020.js';
import {readFileSync} from 'node:fs';
import {createInterface} from 'node:readline';
import assert from 'node:assert/strict';
const input=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const load=name=>JSON.parse(readFileSync('../spec/contracts/'+name+'.json','utf8'));
const ajv=new Ajv2020({strict:false});
const api=webService(load('ozagia-console-web-draft-1'),load('ozagia-console-draft-1'),(s,x)=>ajv.validate(s,x));
async function request(url,method,body){console.log(JSON.stringify({url,method,body}));return JSON.parse((await input.next()).value)}
globalThis.fetch=async(url,init)=>{const r=await request(url,init.method,init.body);return new Response(r.body,{status:r.status,headers:{'content-type':r.type}})};
const options={signal:new AbortController().signal,approvePost:async(name,args)=>{
  assert.ok(name==='submit'||name==='cancel');
  if(name==='submit')assert.deepEqual(args,body);
  else assert.deepEqual(args,{session:start.session});
  return {localOperator:true};
}};
const initial=await api.call('runs',{},options);assert.equal(initial.available,true);assert.equal(initial.runs.length,0);
const body={request:'Measure local console compatibility',idempotency_key:'wire-check-78'};
const start=await api.call('submit',body,options);assert.equal(start.replayed,false);
const replay=await api.call('submit',body,options);assert.equal(replay.replayed,true);assert.equal(start.session,replay.session);
const scope={id:start.session};const view=await api.call('run',scope,options);assert.equal(view.state,'running');
const stream=api.stream('events',scope);const cancelled=await api.call('cancel',{session:start.session},options);assert.equal(cancelled.cancelled,true);
const frames=await request(stream.url,'GET');assert.equal(frames[0][0],'snapshot');assert.equal(frames.at(-1)[0],'end');
for(const [event,data] of frames){
  if(event==='snapshot'){
    const other=data.session==='f'.repeat(32)?'e'.repeat(32):'f'.repeat(32);
    assert.throws(()=>stream.accept(event,JSON.stringify({...data,session:other})));
  }
  stream.accept(event,JSON.stringify(data));
}
assert.throws(()=>stream.accept('end','{}'),/ended/);console.log(JSON.stringify({done:true,frames:frames.length}));process.exit(0);
'''


def route(name, row, session):
    """Allow only this disposable test's six requests, with no caller-supplied endpoint."""
    if name in ('run','events','cancel'):
        require(isinstance(session,str) and re.fullmatch('[a-f0-9]{32}',session))
    path = {'runs':'', 'submit':'/submit', 'run':f'/session?id={session}',
            'cancel':'/cancel', 'events':f'/events?id={session}'}[name]
    expected = dict(method='GET', url='/api/runs'+path)
    if name in ('submit','cancel'):
        body = (dict(session=session) if name=='cancel' else
                dict(request='Measure local console compatibility',idempotency_key='wire-check-78'))
        expected.update(method='POST',body=json.dumps(body,separators=(',',':')))
    require(row==expected)
    return expected


def transfer(pipe, deadline, *, data=None):
    """Keep partial pipe reads and writes inside the same deadline."""
    reading = data is None
    fd = pipe.fileno()
    os.set_blocking(fd,False)
    buf = bytearray() if reading else memoryview(data)
    while True:
        remaining = deadline-time.monotonic()
        require(remaining>0)
        ready = select.select([fd] if reading else [],[] if reading else [fd],[],remaining)
        require(ready[0] or ready[1])
        if reading:
            chunk = os.read(fd,4097-len(buf))
            require(chunk)
            buf.extend(chunk)
            require(len(buf)<=4096)
            if b'\n' in buf:
                require(buf.endswith(b'\n') and buf.count(b'\n')==1)
                return bytes(buf)
        else:
            written = os.write(fd,buf)
            require(written>0)
            buf = buf[written:]
            if not buf:
                return


def compare(sdk, scratch, exchange, guard):
    """Caller owns the capacity slot and supplies an isolated, local-only test transport."""
    guard()
    require(sdk.resolve(strict=True)==sdk and scratch.resolve(strict=True)==scratch and not scratch.is_relative_to(sdk))
    require(original(sdk,'show','-s','--format=%H %T',JSON_MERGED).decode().split()==[JSON_MERGED,JSON_TREE])
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        repo = root/'sdk'
        env = dict(PATH=os.environ['PATH'],HOME=tmp,LANG='C.UTF-8',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALLOW_PROTOCOL='file',GIT_NO_REPLACE_OBJECTS='1',npm_config_cache=str(Path.home()/'.npm'),
                   npm_config_offline='true',npm_config_ignore_scripts='true')

        def run(*cmd,cwd=root):
            guard()
            subprocess.run(cmd,cwd=cwd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60,check=True)

        run('git','init','-q','--template=',repo)
        run('git','fetch','--depth=1','--no-tags',sdk,JSON_MERGED,cwd=repo)
        run('git','checkout','-q','--detach',JSON_MERGED,cwd=repo)
        ts = repo/'typescript'
        run('npm','ci','--offline','--ignore-scripts','--no-audit','--no-fund',cwd=ts)
        run('node_modules/.bin/tsc','-p','tsconfig.json',cwd=ts)
        guard()
        with subprocess.Popen(['node','--input-type=module','-e',CLIENT],cwd=ts,env=dict(PATH=env['PATH'],HOME=tmp),
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0) as node:
            try:
                session = None
                deadline = time.monotonic()+45
                for name in ('runs','submit','submit','run','cancel','events','done'):
                    guard()
                    raw = transfer(node.stdout,deadline)
                    row = parse(raw)
                    if name=='done':
                        require(row==dict(done=True,frames=2))
                        break
                    request = route(name,row,session)
                    guard()
                    response = exchange(name,request)
                    if name=='submit':
                        observed = json.loads(response['body'])['session']
                        require(re.fullmatch('[a-f0-9]{32}',observed) and session in (None,observed))
                        session = observed
                    data = json.dumps(response,allow_nan=False).encode()+b'\n'
                    require(len(data)<=262144)
                    guard()
                    transfer(node.stdin,deadline,data=data)
                require(node.wait(timeout=10)==0)
                guard()
            finally:
                if node.poll() is None:
                    node.kill()
        return dict(sdk=JSON_MERGED,requests=6,frames=2,model='simulated',approval=None,acceptance=None,
                    dispatch_authorized=False,live_handover=False)

