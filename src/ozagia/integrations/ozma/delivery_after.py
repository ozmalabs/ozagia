"""Follow one completed event into private cross-project checks without remote access."""
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_event, delivery_joint, delivery_os, delivery_span, sdk_events, span_revision
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain


def products(result, lanes):
    require(digest(lanes)==result['observer'] and lanes['integration']==result['integration'])
    require(result['sdk']==span_revision.MERGED and result['status']=='matched' and 'current_sdk' not in result)
    require(lanes['scope']=='local delivery comparison' and lanes['records']==result['records'])
    require(all(row['governed_status']=='held' for row in lanes['lanes']))
    require([row['lane'] for row in lanes['lanes']]==['bounded SDK task','one consumer','media','controller','OS',
                                                     'Ozagia self-maintenance'])
    sdk,consumer,media,gateway,provider,maintenance = [row['local'] for row in lanes['lanes']]
    require(sdk['sdk']==result['sdk'] and consumer['vacant'] is True and provider['host_lease'] is None
            and maintenance['merge']==result['merge'] and maintenance['repair']['rollback']=='restored')
    require(media['publication']==gateway['publication']=='awaiting_contributor')
    return dict(media=media['report'],gateway=gateway['report'])


def follow(inputs, event, state, output, *, os_check=False):
    expected = delivery_event.subject(inputs)
    controls = Path(parse(load(inputs['template']))['controls'])
    observer = inputs['hosted']/'observer-run'
    folder = inputs['journal']/expected['key']
    operation = folder/'work/delivery/operation'
    roots = (state,event.parent,controls,inputs['journal'],inputs['output'],inputs['hosted'],inputs['incoming'],
             inputs['objects'],inputs['notice'].parent,inputs['ci_template'].parent)
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in roots))
    dirs = {d:d.lstat() for d in (*roots,output,output.parent,controls.parent)}
    fixed = {p:stamp(p) for p in (inputs['template'],inputs['ci_template'],inputs['incoming']/'proposed.json')}
    completion = state/'completed.json'
    target = output/'verified.json'

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
        require(not any(os.path.lexists(d/n) for d in (*dirs,observer,folder,operation,operation.parent)
                        for n in ('STOP','PAUSE')))
        require(not os.path.lexists(observer/'ci-hold.json') and not os.path.lexists(operation.parent/'held.json'))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (state,output,event.parent)))

    guard()
    with sdk_events.owner(output):
        guard()
        if not os.path.lexists(completion):
            require(not any(output.iterdir()))
            wait_capture(completion,dirs,guard,7200)
        lanes = observer/'lanes.json'
        receipt = inputs['output']/'reconciled.json'
        for path in (completion,lanes,receipt,event,state/'start.json'):
            fixed[path] = stamp(path)
        guard()
        result = parse(load(receipt))
        require(parse(load(event))==parse(load(state/'start.json'))==expected)
        require(parse(load(completion))==dict(event=digest(expected),result=result))
        reports = products(result,parse(load(lanes)))
        guard()
        previous = os.path.lexists(target)
        if previous:
            fixed[target] = stamp(target)
        tasks = {'span':'delivery','joint':'joint'}
        if os_check:
            tasks['os']='dispatch'
        if previous:
            require(('dispatch_inventory' in parse(load(target)))==os_check)
        for name,stem in tasks.items():
            d = output/name
            if not previous:
                d.mkdir(mode=0o700,exist_ok=True)
            dirs[d] = d.lstat()
            if previous:
                for suffix in ('start','json','complete'):
                    path = d/(stem+'.'+suffix)
                    fixed[path] = stamp(path)
        guard()
        capture = delivery_span.capture(inputs,output/'span',result['integration'])
        guard()
        joint = delivery_joint.check(inputs['template'],inputs['pin'],operation,output/'joint',reports,checkpoint=guard)
        guard()
        require(capture['events']==9 and capture['coverage']=='partial' and joint['publication']=='awaiting_contributor')
        row = dict(event=digest(expected),integration=result['integration'],merge=result['merge'],
                   span=capture['receipt'],joint=joint['receipt'],tree=joint['tree'],reports=reports,
                   media=joint['media']['passed'],controller=joint['controller'],restored=joint['restored'],
                   publication=joint['publication'],approval=None,acceptance=None,dispatch_authorized=False,
                   publication_authorized=False,live_handover=False)
        if os_check:
            request = parse(load(inputs['template']))
            require(digest(request)==inputs['pin'])
            for path in (output/'joint/joint.json',output/'span/delivery.json'):
                fixed[path] = stamp(path)
            guard()
            from hashlib import sha256
            require(sha256(load(output/'joint/joint.json')).hexdigest()==joint['receipt'] and
                    sha256(load(output/'span/delivery.json')).hexdigest()==capture['receipt'])
            checked = delivery_os.check(Path(request['system']),output/'os',controls,Path(request['lock']),digest(row),guard)
            guard()
            require(checked['host_lease'] is None and checked['parent']==digest(row))
            row = dict(row,dispatch_inventory=checked['receipt'],os_tests=len(checked['tests']),host_lease=None)
        raw = json.dumps(row,sort_keys=True).encode()
        if not previous:
            retain(output,target.name,raw,guard)
        require(load(target)==raw)
        guard()
        return row


if __name__=='__main__':
    import sys
    require(len(sys.argv)>2 and sys.argv[1]=='--after')
    after = Path(sys.argv[2]).absolute()
    del sys.argv[1:3]
    os_check = sys.argv[1:2]==['--os-check']
    if os_check:
        sys.argv.pop(1)
    args = delivery_event.arguments()
    event,state = args.pop('event'),args.pop('state')
    print(json.dumps(follow(args,event,state,after,os_check=os_check),sort_keys=True))
