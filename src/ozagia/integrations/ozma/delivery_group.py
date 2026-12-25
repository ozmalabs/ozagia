"""Run one configured successor, its independent readers and private dependents."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import select

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_event, delivery_run, sdk_events
from .local_authority import require
from .portfolio_handoff import retain


def commands(inputs, event, state, previous, submission, after):
    expected = delivery_event.subject(inputs)
    request = parse(load(inputs['template']))
    private = dict(folder=inputs['journal']/expected['key'],private=inputs['output'],controls=request['controls'],
                   lock=request['lock'],source=inputs['revision'],base=inputs['base'],branch=inputs['proposal_branch'])
    config = dict(inputs,event=event,state=state)

    def cmd(name,opts):
        args = [sys.executable,'-IB','-m','ozagia.integrations.ozma.delivery_'+name]
        for key,value in opts.items():
            args.extend(['--'+key.replace('_','-'),str(value)])
        return args

    return dict(trigger=cmd('trigger',dict(config,previous=previous,previous_submission=submission)),
                event=cmd('event',config),private=cmd('ready',private),
                hosted=cmd('ready',dict(private,hosted=inputs['hosted'],notice=inputs['notice'])),
                after=[sys.executable,'-IB','-m','ozagia.integrations.ozma.delivery_after','--after',str(after),
                       '--os-check',*cmd('event',config)[4:]])


def environment(name):
    if name in ('event','hosted'):
        return delivery_run.environment(reader=True)
    if name=='after':
        return delivery_run.environment()
    return dict(PATH='/usr/bin:/bin',HOME='/nonexistent',LANG='C.UTF-8')


def observe(cmd, name, child, output):
    """Wake on either exit. Keep a failed observer from interrupting a writer."""
    with tempfile.TemporaryFile(dir=output) as stream:
        reader = subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=stream,env=environment(name))
        try:
            a,b = os.pidfd_open(child.pid),os.pidfd_open(reader.pid)
            try:
                ready,_,_ = select.select([a,b],[],[],7500)
                if not ready:
                    raise TimeoutError('reader deadline exceeded')
                if a in ready:
                    require(child.wait(timeout=5)==0)
                require(reader.wait(timeout=120)==0 and stream.tell()<=1048576)
                stream.seek(0)
                return parse(stream.read())
            finally:
                os.close(a)
                os.close(b)
        finally:
            if reader.poll() is None:
                reader.terminate()
                reader.wait(timeout=30)


def run(inputs,event,state,previous,submission,after,output):
    expected = delivery_event.subject(inputs)
    controls = Path(parse(load(inputs['template']))['controls'])
    roots = (previous,state,event.parent,inputs['journal'],inputs['output'],inputs['hosted'],inputs['incoming'],
             inputs['objects'],inputs['notice'].parent,controls)
    for path in (output,after):
        require(not any(path.is_relative_to(d) or d.is_relative_to(path) for d in roots))
    require(not output.is_relative_to(after) and not after.is_relative_to(output))
    dirs = {d:d.lstat() for d in (*roots,controls.parent,output,output.parent,after)}
    fixed = {p:stamp(p) for p in (previous/'reconciled.json',inputs['template'],inputs['ci_template'],
                                 inputs['incoming']/'proposed.json')}
    commands_by_name = commands(inputs,event,state,previous,submission,after)
    binding = dict(expected=expected,previous=digest(parse(load(previous/'reconciled.json'))),
                   submission=submission,commands=digest(commands_by_name))

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (state,output,after,event.parent)))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(not os.path.lexists(inputs['hosted']/'observer-run/ci-hold.json'))

    def save(name,row):
        guard()
        path = output/(name+'.json')
        data = json.dumps(row,sort_keys=True).encode()
        if not os.path.lexists(path):
            retain(output,path.name,data,guard)
        fixed[path] = stamp(path)
        guard()
        require(load(path)==data)
        return row

    def invoke(name):
        guard()
        raw = subprocess.check_output(commands_by_name[name],stdin=subprocess.DEVNULL,env=environment(name),
                                      timeout=7500 if name in ('private','hosted') else 1800)
        guard()
        return parse(raw)

    guard()
    with sdk_events.owner(output):
        guard()
        if os.path.lexists(output/'started.json'):
            for path in (output/'started.json',output/'trigger.json',output/'private.json',output/'hosted.json',
                         output/'completed.json',event,state/'start.json',state/'completed.json',after/'verified.json'):
                fixed[path] = stamp(path)
            guard()
            require(parse(load(event))==parse(load(state/'start.json'))==expected)
            prior = parse(load(output/'completed.json'))
            retained = parse(load(after/'verified.json'))
            require(prior['event']==digest(expected) and prior['dependent']==digest(retained)
                    and prior['hosted']==digest(parse(load(output/'hosted.json'))))
            require(all(r['approval'] is r['acceptance'] is None and r['dispatch_authorized'] is r['publication_authorized'] is False
                        for r in (prior,retained,parse(load(output/'private.json')),parse(load(output/'hosted.json')),
                                  parse(load(state/'completed.json'))['result'])))
            save('started',binding)
            triggered = parse(load(output/'trigger.json'))
            private = save('private',invoke('private'))
            hosted = parse(load(output/'hosted.json'))
            cmd = commands_by_name['event']
            raw = subprocess.check_output(cmd,stdin=subprocess.DEVNULL,env=environment('private'),timeout=1800)
            result = parse(raw.splitlines()[-1])
            dependent = invoke('after')
        else:
            require(not any(any(d.iterdir()) for d in (output,state,after,event.parent,inputs['output'],inputs['hosted'])))
            require(not os.path.lexists(inputs['journal']/expected['key']) and not os.path.lexists(inputs['notice']))
            save('started',binding)
            triggered = save('trigger',invoke('trigger'))
            guard()
            # The wakeup is durable before the listener opens it. A stopped child
            # leaves its reservation; this process never replaces a failed writer.
            with tempfile.TemporaryFile(dir=output) as log:
                child = subprocess.Popen(commands_by_name['event'],env=environment('event'),stdin=subprocess.DEVNULL,
                                         stdout=log)
                try:
                    private = save('private',observe(commands_by_name['private'],'private',child,output))
                    print(json.dumps(private),flush=True)
                    hosted = save('hosted',observe(commands_by_name['hosted'],'hosted',child,output))
                    print(json.dumps(hosted),flush=True)
                    require(child.wait(timeout=9000)==0)
                    require(log.tell()<=1048576)
                    log.seek(0)
                    result = parse(log.read().splitlines()[-1])
                finally:
                    if child.poll() is None:
                        # Leave the bounded listener in charge of its own reservations and deadlines.
                        print(f'Inspect retained scope; listener pid {child.pid} still owns the run',file=sys.stderr)
            guard()
            dependent = invoke('after')
        guard()
        require(triggered==dict(previous=binding['previous'],event=digest(expected),approval=None,acceptance=None,
                                dispatch_authorized=False))
        require(parse(load(state/'completed.json'))==dict(event=digest(expected),result=result))
        require(result==parse(load(inputs['output']/'reconciled.json')) and result['status']=='matched')
        require(dependent==parse(load(after/'verified.json')) and dependent['event']==digest(expected)
                and dependent['integration']==result['integration'] and dependent['merge']==result['merge'])
        require(all(hosted[k]==v for k,v in private.items()) and private['submission']==result['submission'])
        readback = parse(load(inputs['hosted']/'observer-run/comparison/readback.json'))
        require(digest(readback)==result['readback'] and hosted['capture']==readback['comparison']['capture_digest']
                and hosted['run']==readback['comparison']['run_id'] and hosted['steps']==readback['comparison']['steps'])
        require(all(r['approval'] is r['acceptance'] is None and r['dispatch_authorized'] is r['publication_authorized'] is False
                    for r in (private,hosted,result,dependent)))
        return save('completed',dict(event=digest(expected),submission=result['submission'],integration=result['integration'],
                                     merge=result['merge'],dependent=digest(dependent),hosted=digest(hosted),
                                     approval=None,acceptance=None,publication_authorized=False,dispatch_authorized=False,
                                     live_handover=False))


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,add_help=False)
    for name in ('previous','after','group'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    parser.add_argument('--previous-submission',required=True)
    args, rest = parser.parse_known_args()
    sys.argv[1:] = rest
    options = delivery_event.arguments()
    hint, state = options.pop('event'), options.pop('state')
    print(json.dumps(run(options,hint,state,args.previous,args.previous_submission,args.after,args.group),sort_keys=True))
