"""One local engineering run: trigger, private integration, dependents, independent reopen."""
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core.consumer_intake import load,parse,stamp
from ozagia.core.work_generation import digest
from . import delivery_event,delivery_group,delivery_joint,delivery_os,sdk_events
from .local_authority import require
from .portfolio_handoff import retain


def run(inputs,event,state,previous,submission,output):
    expected = delivery_event.subject(inputs)
    request = parse(load(inputs['template']))
    controls,lock = Path(request['controls']),Path(request['lock'])
    folder = inputs['journal']/expected['key']
    operation = folder/'work/delivery/operation'
    roots = (state,event.parent,previous,inputs['journal'],inputs['output'],inputs['hosted'],inputs['incoming'],
             inputs['objects'],inputs['ci_template'].parent,inputs['notice'].parent,controls)
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in roots))
    dirs = {d:d.lstat() for d in (*roots,controls.parent,output,output.parent)}
    fixed = {p:stamp(p) for p in (inputs['template'],inputs['ci_template'],inputs['incoming']/'proposed.json',
                                 previous/'reconciled.json',lock)}
    start,end = output/'started.json',output/'completed.json'
    local,joint,system = (output/n for n in ('local','joint','os'))
    cmd = [sys.executable,'-IB','-m','ozagia.integrations.ozma.delivery_local','--previous',str(previous),
           '--previous-submission',submission,'--local',str(local),'--event',str(event),'--state',str(state)]
    for k,v in sorted(inputs.items()):
        cmd.extend(['--'+k.replace('_','-'),str(v)])
    binding = dict(event=digest(expected),previous=digest(parse(load(previous/'reconciled.json'))),
                   command=digest(cmd),profile=digest(Path(__file__).read_text()))

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
        require(not any(os.path.lexists(d/n) for d in (*dirs,folder,operation,operation.parent) for n in ('STOP','PAUSE')))
        require(not os.path.lexists(operation.parent/'held.json'))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)

    def invoke(first):
        guard()
        env = delivery_group.environment('event' if first else 'private')
        with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,env=env) as child:
            raw = child.communicate(timeout=28000 if first else 1800)[0]
            require(child.returncode==0 and len(raw)<=1048576)
        guard()
        result = parse(raw)
        require(result==parse(load(local/'local.json')) and result['scope']=='private integration'
                and result['hosted_merge'] is result['approval'] is result['acceptance'] is None
                and result['dispatch_authorized'] is result['publication_authorized'] is result['live_handover'] is False)
        return child.pid,result

    guard()
    with sdk_events.owner(output):
        guard()
        replay = os.path.lexists(start)
        if replay:
            for p in (start,end,local/'local.json',local/'request.json',event,state/'private-only.json',
                      *(d/(stem+'.'+suffix) for d,stem in ((joint,'joint'),(system,'dispatch'))
                        for suffix in ('start','json','complete'))):
                fixed[p]=stamp(p)
            guard()
            require(parse(load(start))==binding)
            prior = parse(load(end))
            require(prior['binding']==digest(binding) and prior['approval'] is prior['acceptance'] is None
                    and prior['dispatch_authorized'] is prior['publication_authorized'] is prior['live_handover'] is False)
        else:
            require(not any(output.iterdir()) and not os.path.lexists(folder) and not os.path.lexists(event))
            retain(output,start.name,json.dumps(binding,sort_keys=True).encode(),guard)
            fixed[start]=stamp(start)
            for d in (local,joint,system):
                d.mkdir(mode=0o700)
        for d in (local,joint,system):
            dirs[d]=d.lstat()
        guard()
        producer,receipt = invoke(not replay)
        fixed[local/'local.json']=stamp(local/'local.json')
        guard()
        comparison = delivery_joint.check(inputs['template'],inputs['pin'],operation,joint,receipt['products'],checkpoint=guard)
        guard()
        parent = digest([receipt,comparison])
        os_result = delivery_os.check(Path(request['system']),system,controls,lock,parent,guard)
        guard()
        checker,checked = invoke(False)
        require(checker!=producer and checked==receipt)
        require(os_result['parent']==parent and os_result['host_lease'] is None and comparison['publication']=='awaiting_contributor')
        if replay:
            producer,checker = prior['producer'],prior['checker']
        require(producer!=checker)
        row = dict(binding=digest(binding),producer=producer,checker=checker,private=digest(receipt),
                   submission=receipt['submission'],merge=receipt['merge'],tests=receipt['tests'],
                   joint=comparison['receipt'],joint_tree=comparison['tree'],restored=comparison['restored'],
                   media=comparison['media']['passed'],controller=comparison['controller'],os_tests=len(os_result['tests']),
                   os_receipt=os_result['receipt'],scope='private integration',hosted_merge=None,host_lease=None,
                   approval=None,acceptance=None,publication_authorized=False,dispatch_authorized=False,live_handover=False)
        raw = json.dumps(row,sort_keys=True).encode()
        if not replay:
            require(not os.path.lexists(inputs['notice']) and not any(inputs['hosted'].iterdir()))
            retain(output,end.name,raw,guard)
        require(load(end)==raw)
        guard()
        return row


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,add_help=False)
    for name in ('previous','standalone'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    parser.add_argument('--previous-submission',required=True)
    args,rest = parser.parse_known_args()
    sys.argv[1:] = rest
    options = delivery_event.arguments()
    hint,state = options.pop('event'),options.pop('state')
    print(json.dumps(run(options,hint,state,args.previous,args.previous_submission,args.standalone),sort_keys=True))
