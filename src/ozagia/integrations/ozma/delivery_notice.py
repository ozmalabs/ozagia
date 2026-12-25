"""Translate a bounded GitHub run watch into one scoped completion hint. No remote writes."""
import argparse
import os
from pathlib import Path
import json
import subprocess
import tempfile

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_ci_event, delivery_run, supervised_ci
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def hint(plan, run):
    row = dict(action='completed', repository=dict(full_name=run['repository']['full_name']),
               workflow_run={k:run[k] for k in ('id','status','event','head_sha','head_branch','run_attempt','workflow_id')})
    row['workflow_run']['head_repository'] = dict(full_name=run['head_repository']['full_name'])
    delivery_ci_event.completion(plan,row)
    return row


def notify(observer, controls, lock, plan_pin):
    plan = observer.parent/'plan.json'
    discovery = observer.parent/'discovery.json'
    destination = observer/'workflow-run.json'
    dirs = {d:d.lstat() for d in (observer,observer.parent,observer/'comparison',observer/'output',controls,controls.parent)}
    fixed = {p:stamp(p) for p in (plan,discovery,lock)}

    def guard():
        for d, initial in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(initial,d.lstat()))
            require(not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        require(all(before and path.resolve(strict=True)==path and stamp(path)==before for path,before in fixed.items()))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode & 0o077 for d in (observer,observer.parent)))

    guard()
    metadata = parse(load(plan))
    proof = parse(load(discovery))
    number = metadata['run_id']
    require(digest(metadata)==proof['plan']==plan_pin and metadata['repository']==supervised_ci.REPO
            and metadata['event']=='pull_request' and type(number) is int and number>0 and proof['run']==number
            and metadata['revision']==proof['revision'] and metadata['workflow_id']==418823229
            and metadata['attempt']==1 and digest(metadata['jobs'])==supervised_ci.JOBS)
    guard()
    if os.path.lexists(destination):
        saved = parse(load(destination))
        delivery_ci_event.completion(metadata,saved)
        guard()
        return saved
    require(not os.path.lexists(observer/'ci-hold.json'))
    env = delivery_run.environment(reader=True)
    env.update(GH_HOST='github.com', GH_NO_UPDATE_NOTIFIER='1')
    with tempfile.TemporaryDirectory() as tmp:
        # One specific workflow only. A failed workflow must also wake diagnosis.
        subprocess.run(['gh','run','watch',str(number),'-R',supervised_ci.REPO,'--interval','45'],
                       cwd=tmp,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,timeout=3300,check=True)
        guard()
        with capacity_slot(lock,observer,controls,True):
            guard()
            raw = subprocess.check_output(['gh','api','--hostname','github.com',
                                           f'repos/{supervised_ci.REPO}/actions/runs/{number}'],
                                          cwd=tmp,env=env,timeout=45,stderr=subprocess.DEVNULL)
            guard()
            event = hint(metadata,parse(raw))
            retain(observer,destination.name,json.dumps(event,sort_keys=True).encode(),guard)
            require(parse(load(destination))==event)
            guard()
            return event


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('observer','controls','lock'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    parser.add_argument('--plan-pin',required=True)
    notify(**vars(parser.parse_args()))
