"""Wake a single preconfigured delivery on a matching, non-authoritative local event."""
import argparse
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_pipeline, delivery_selection, sdk_events
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain


def subject(inputs):
    template = parse(load(inputs['template']))
    candidate = parse(load(inputs['incoming']/'proposed.json'))
    require(digest(template)==inputs['pin'] and digest(parse(load(inputs['ci_template'])))==inputs['ci_pin'])
    latest = next((template[k] for k in ('span','json_response','stream_query','stream_subject','decoded_snapshot') if k in template),None)
    require(type(latest) is list and len(latest)==5 and all(isinstance(x,str) for x in latest)
            and digest(candidate['plan'])==latest[4])
    sdk = candidate['plan']['revision']
    return dict(schema='ozagia.delivery.wakeup.v1',sdk=sdk,source=inputs['revision'],
                key=delivery_selection.identity(sdk,inputs['revision']),
                binding=digest({name:str(value) for name,value in inputs.items()}))


def follow(event, state, inputs, *, timeout=3600):
    """Paths and scope come exclusively from the launcher's pinned configuration."""
    require(type(timeout) is int and 0<timeout<=3600)
    expected = subject(inputs)
    controls = Path(parse(load(inputs['template']))['controls'])
    journal = inputs['journal']
    roots = (journal,inputs['output'],inputs['hosted'],controls,inputs['incoming'],inputs['objects'])
    require(not any(state.is_relative_to(d) or d.is_relative_to(state) for d in (*roots,event.parent)))
    require(not any(event.parent.is_relative_to(d) or d.is_relative_to(event.parent) for d in roots))
    require(event!=inputs['notice'] and event.name not in ('STOP','PAUSE'))
    dirs = {d:d.lstat() for d in (state,state.parent,event.parent,controls.parent,*roots)}
    fixed = {p:stamp(p) for p in (inputs['template'],inputs['ci_template'],inputs['incoming']/'proposed.json')}
    start = state/'start.json'
    end = state/'completed.json'

    def guard():
        for d,info in dirs.items():
            require(d.is_dir() and d.resolve(strict=True)==d and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (state,event.parent)))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))

    guard()
    with sdk_events.owner(state):
        guard()
        if not os.path.lexists(event):
            require(not os.path.lexists(start) and not os.path.lexists(end))
            wait_capture(event,dirs,guard,timeout)
        fixed[event] = stamp(event)
        guard()
        require(parse(load(event))==expected and subject(inputs)==expected)
        guard()
        raw = json.dumps(expected,sort_keys=True).encode()
        folder = journal/expected['key']
        if not os.path.lexists(start):
            require(not any(state.iterdir()) and not os.path.lexists(folder))
            retain(state,start.name,raw,guard)
        else:
            require(load(start)==raw)
            # An interrupted start may resume only after private delivery and submission.
            require(all((folder/n).is_file() for n in ('result.json','submission.json','work/delivery/cycle.json')))
        fixed[start] = stamp(start)
        if os.path.lexists(end):
            fixed[end] = stamp(end)
            for path in (inputs['output']/'reconciled.json',inputs['output']/'launch.json',inputs['output']/'comparison.json',
                         inputs['hosted']/'plan.json',inputs['hosted']/'discovery.json',inputs['notice'],
                         inputs['hosted']/'observer-run/lanes.json',inputs['hosted']/'observer-run/comparison/readback.json',
                         inputs['hosted']/'observer-run/comparison/response.json',folder/'submission.json'):
                fixed[path] = stamp(path)
            guard()
            require(parse(load(end))==dict(event=digest(expected),result=parse(load(inputs['output']/'reconciled.json'))))
        guard()
        if end in fixed:
            from .delivery_replay import reopen
            result = reopen(inputs,expected['key'],guard)
        else:
            result = delivery_pipeline.pipeline(**inputs)
        guard()
        require(result['status']=='matched' and result['sdk']==expected['sdk']
                and result['submission']==digest(parse(load(folder/'submission.json')))
                and result['approval'] is result['acceptance'] is None
                and result['publication_authorized'] is result['dispatch_authorized'] is result['live_handover'] is False)
        data = json.dumps(dict(event=digest(expected),result=result),sort_keys=True).encode()
        if end not in fixed:
            retain(state,end.name,data,guard)
        require(load(end)==data)
        guard()
        return result


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('template','objects','incoming','journal','output','ci-template','notice','hosted','state','event'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    for name in ('pin','runtime','revision','base','proposal-branch','ci-pin'):
        parser.add_argument('--'+name,required=True)
    return vars(parser.parse_args())


if __name__=='__main__':
    inputs = arguments()
    event,state = inputs.pop('event'),inputs.pop('state')
    print(json.dumps(dict(expected=subject(inputs)),sort_keys=True),flush=True)
    print(json.dumps(follow(event,state,inputs),sort_keys=True))
