"""Wake an explicitly scoped successor from its predecessor's independent reconciliation."""
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_event, sdk_events
from .capture_check import wait_capture
from .local_authority import require
from .portfolio_handoff import retain


def predecessor(row,launch,proof,subject,base,submission):
    require(row['status']=='matched' and row['merge']==base and row['sdk']==launch['sdk']==subject['sdk']
            and row['submission']==launch['submission']==proof['submission']==submission
            and row['private']==launch['comparison']==digest(proof)
            and row['review']==launch['review']==proof['review'] and row['records']==launch['records']==proof['records']
            and row['tests']==launch['tests']==proof['tests'] and launch['key']==proof['key']!=subject['key'])
    require('current_sdk' not in row and 'current_sdk_verified' not in row)
    require(all(r['approval'] is r['acceptance'] is None and r['dispatch_authorized'] is
                r['publication_authorized'] is r['live_handover'] is False for r in (row,launch,proof)))


def emit(event,previous,submission,inputs):
    expected = delivery_event.subject(inputs)
    source = Path(__file__).resolve().parents[4]
    controls = Path(parse(load(inputs['template']))['controls'])
    target = previous/'reconciled.json'
    dirs = {d:d.lstat() for d in (previous,previous.parent,event.parent,controls,controls.parent,source)}
    fixed = {p:stamp(p) for p in (previous/'launch.json',previous/'comparison.json',inputs['template'],
                                 inputs['ci_template'],inputs['incoming']/'proposed.json')}

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (previous,event.parent)))

    guard()
    require(event.name=='wake.json' and not any(event.parent.is_relative_to(d) or d.is_relative_to(event.parent)
                for d in (previous,inputs['journal'],inputs['output'],inputs['hosted'],controls,source)))
    with sdk_events.owner(event.parent):
        guard()
        if not os.path.lexists(target):
            require(not os.path.lexists(event))
            wait_capture(target,dirs,guard,3600)
        fixed[target] = stamp(target)
        guard()
        row,launch,proof = [parse(load(p)) for p in (target,previous/'launch.json',previous/'comparison.json')]
        predecessor(row,launch,proof,expected,inputs['base'],submission)
        require(original(source,'rev-parse','HEAD').decode().strip()==inputs['revision']
                and original(source,'merge-base',inputs['base'],inputs['revision']).decode().strip()==inputs['base']
                and original(source,'show','-s','--format=%P %T',inputs['base']).decode().split()==
                [launch['base'],proof['head'],proof['tree']])
        require(not original(source,'--no-optional-locks','status','--porcelain'))
        require(delivery_event.subject(inputs)==expected)
        guard()
        data = json.dumps(expected,sort_keys=True).encode()
        if not os.path.lexists(event):
            require(not any(event.parent.iterdir()))
            retain(event.parent,event.name,data,guard)
        require(load(event)==data)
        guard()
        return dict(previous=digest(row),event=digest(expected),approval=None,acceptance=None,dispatch_authorized=False)


if __name__=='__main__':
    import argparse
    import sys
    parser = argparse.ArgumentParser(description=__doc__,add_help=False)
    parser.add_argument('--previous',type=lambda x:Path(x).absolute(),required=True)
    parser.add_argument('--previous-submission',required=True)
    args,rest = parser.parse_known_args()
    sys.argv[1:] = rest
    inputs = delivery_event.arguments()
    event,state = inputs.pop('event'),inputs.pop('state')
    require(not state.is_relative_to(event.parent) and not event.parent.is_relative_to(state))
    print(json.dumps(emit(event,args.previous,args.previous_submission,inputs),sort_keys=True))
