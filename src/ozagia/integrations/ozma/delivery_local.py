"""Close a private integration on its own evidence before any supervised remote submission."""
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_event, delivery_group, delivery_intake, delivery_launch, delivery_pipeline, delivery_replay
from . import sdk_events, span_revision
from .local_authority import require
from .portfolio_handoff import retain


def reconcile(start, cycle, first, ready, launch, local):
    packet = first['review_packet']
    claim,returned = packet['claim'],packet['ownership_return']
    require(ready['submission']==launch['submission'] and ready['review']==launch['review']==digest(packet))
    require(ready['tree']==local['tree']==packet['tree'] and ready['tests']==local['tests']==packet['tests']
            and ready['head']==packet['head']==local['head'] and ready['base']==local['base']==packet['base'])
    require(local['status']=='local_match' and local['revision']==packet['private_merge']==first['products']['private_merge']
            and local['inventory']==packet['inventory'] and local['published'] is False)
    require(launch['sdk']==first['audit']['revision']==span_revision.MERGED and first['audit']['status']=='matched'
            and first['audit']['selections']==packet['selections']==15 and first['audit']['records']==ready['records']==packet['records'])
    require(claim['prior']==returned['returned_to'] and claim['successor']==returned['released_by']
            and len({claim['prior'],claim['successor'],cycle['restart']})==3 and claim['scope']==returned['scope']
            and claim['overlap_denied'] is claim['stale_denied'] is returned['successor_excluded'] is True)
    repair = packet['repair']
    require(repair['rollback']=='restored' and repair['vacant'] is packet['consumer']['vacant'] is True
            and repair['failed_before']==repair['passed_after']==2 and repair['ledger']==local['ledger'])
    require(start['priority']==delivery_intake.priority(start['intake']['ranking']))
    require(all(r['approval'] is r['acceptance'] is None and r['dispatch_authorized'] is False
                for r in (start,cycle,first,ready,launch,local,packet,claim,first['audit'],first['products'])))
    require(ready['publication_authorized'] is launch['publication_authorized'] is packet['publication_authorized'] is False)
    return dict(scope='private integration',status='matched',sdk=launch['sdk'],source=launch['source'],
                merge=local['revision'],tree=local['tree'],head=local['head'],inventory=local['inventory'],
                tests=local['tests'],records=packet['records'],review=launch['review'],submission=launch['submission'],
                priority=start['priority'],observation=start['intake']['observation'],claim=claim,ownership_return=returned,
                restart=cycle['restart'],files=cycle['files'],repair=repair,consumer=packet['consumer'],
                products=first['products'],hosted_merge=None,publication_authorized=False,dispatch_authorized=False,
                live_handover=False,approval=None,acceptance=None)


def follow(inputs,event,state,previous,submission,output):
    expected = delivery_event.subject(inputs)
    request = parse(load(inputs['template']))
    controls = Path(request['controls'])
    private = inputs['output']
    folder = inputs['journal']/expected['key']
    scope = folder/'work/delivery'
    operation = scope/'operation'
    roots = (state,previous,event.parent,inputs['journal'],private,inputs['hosted'],inputs['notice'].parent,
             inputs['objects'],inputs['incoming'],controls,inputs['ci_template'].parent)
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in roots))
    dirs = {d:d.lstat() for d in (*roots,output,output.parent,controls.parent)}
    fixed = {p:stamp(p) for p in (inputs['template'],inputs['ci_template'],inputs['incoming']/'proposed.json',
                                 previous/'reconciled.json',Path(request['lock']))}
    commands = delivery_group.commands(inputs,event,state,previous,submission,output)
    target = output/'local.json'
    start = output/'request.json'
    binding = dict(event=digest(expected),prior=digest(parse(load(previous/'reconciled.json'))),submission=submission)

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
        require(not any(os.path.lexists(d/n) for d in (*dirs,folder,scope,operation) for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(not os.path.lexists(scope/'held.json') and not os.path.lexists(inputs['hosted']/'observer-run/ci-hold.json'))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (state,output,event.parent)))

    def invoke(name):
        guard()
        data = subprocess.check_output(commands[name],stdin=subprocess.DEVNULL,env=delivery_group.environment(name),timeout=1800)
        guard()
        return parse(data)

    guard()
    with sdk_events.owner(output),sdk_events.owner(state):
        guard()
        replay = os.path.lexists(start)
        if replay:
            for path in (target,start,event,private/'launch.json',private/'comparison.json',folder/'submission.json',
                         folder/'result.json',scope/'cycle.json'):
                fixed[path]=stamp(path)
            guard()
            require(parse(load(start))==binding)
        else:
            require(not any(any(d.iterdir()) for d in (output,state,event.parent,private,inputs['hosted'])))
            require(not os.path.lexists(inputs['notice']) and not os.path.lexists(folder))
            delivery_pipeline.preflight(inputs['base'],inputs['revision'])
            retain(output,start.name,json.dumps(binding,sort_keys=True).encode(),guard)
            fixed[start] = stamp(start)
            retain(state,'private-only.json',json.dumps(binding,sort_keys=True).encode(),guard)
            trigger = invoke('trigger')
            require(trigger['previous']==binding['prior'] and trigger['event']==binding['event'])
            fixed[event] = stamp(event)
        guard()
        fixed[state/'private-only.json'] = stamp(state/'private-only.json')
        guard()
        require(parse(load(state/'private-only.json'))==binding)
        require(parse(load(event))==expected and delivery_event.subject(inputs)==expected)
        if not replay:
            params = {k:v for k,v in inputs.items() if k not in ('ci_template','ci_pin','notice','hosted')}
            delivery_launch.launch(**params)
        paths = (folder/'start.json',folder/'result.json',scope/'cycle.json',private/'comparison.json',
                 private/'launch.json',scope/'first.json',operation/'maintenance/private/local.json',folder/'submission.json')
        for path in paths:
            fixed.setdefault(path,stamp(path))
        guard()
        admitted,result,cycle,proof,launch,first,local,proposal = (parse(load(p)) for p in paths)
        delivery_replay.admission(admitted,result,cycle,proof,launch,expected['key'],inputs['runtime'])
        ready = invoke('private')
        require(ready==dict(proposal,submission=digest(proposal),wire=None))
        row = dict(reconcile(admitted,cycle,first,ready,launch,local),binding=digest(binding))
        raw = json.dumps(row,sort_keys=True).encode()
        guard()
        if not replay:
            require(not os.path.lexists(inputs['notice']) and not any(inputs['hosted'].iterdir()))
            retain(output,target.name,raw,guard)
        require(load(target)==raw)
        guard()
        return row


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,add_help=False)
    for name in ('previous','local'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    parser.add_argument('--previous-submission',required=True)
    args, rest = parser.parse_known_args()
    sys.argv[1:] = rest
    options = delivery_event.arguments()
    hint,state = options.pop('event'),options.pop('state')
    print(json.dumps(follow(options,hint,state,args.previous,args.previous_submission,args.local),sort_keys=True))
