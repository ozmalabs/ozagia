"""Wait for a bounded submission or CI comparison and verify it without issuing remote writes."""
import argparse
import json
import os
from pathlib import Path
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_chain, delivery_submission, supervised_ci
from .capture_check import wait_capture
from .delivery_follow import returned_scope
from .local_authority import require
from .sdk_premerge import capacity_slot


def ready(folder,private,controls,lock,source,base,branch,*,hosted=None,notice=None,wire_output=None):
    require((hosted is None)==(notice is None))
    scope = folder/'work/delivery'
    dirs = {d:d.lstat() for d in (folder.parent,private,controls,controls.parent)}
    fixed = {lock:stamp(lock)}
    deadline = time.monotonic()+7200

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
        require(not any(os.path.lexists(d/n) for d in (*dirs,folder,scope,scope/'operation') for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(not os.path.lexists(scope/'held.json'))
        require(hosted is None or not os.path.lexists(hosted/'observer-run/ci-hold.json'))

    def wait(path):
        guard()
        if not os.path.lexists(path):
            remaining = deadline-time.monotonic()
            require(remaining>0 and path.parent in dirs)
            wait_capture(path,dirs,guard,remaining)
        guard()

    def read(path):
        wait(path)
        fixed.setdefault(path,stamp(path))
        guard()
        value = parse(load(path))
        guard()
        return value

    launch = read(private/'launch.json')
    for d in (folder,scope.parent,scope,scope/'operation'):
        dirs[d] = d.lstat()
    guard()
    proof = read(private/'comparison.json')
    proposal = read(folder/'submission.json')
    pin = digest(proposal)
    require(launch['key']==proof['key']==folder.name and launch['source']==source and launch['base']==proposal['base']==base
            and proposal['branch']==branch and launch['submission']==proof['submission']==pin
            and launch['comparison']==digest(proof) and launch['review']==proof['review']==proposal['review']
            and launch['records']==proof['records']==proposal['records'] and launch['tests']==proof['tests']==proposal['tests'])
    require(all(row['approval'] is row['acceptance'] is None and row['dispatch_authorized'] is row['publication_authorized'] is False
                for row in (launch,proof,proposal)))
    wire = None
    if wire_output is not None:
        from .delivery_wire import compare
        dirs[wire_output] = wire_output.lstat()
        wait(wire_output/'wire.complete')
        for n in ('wire.start','wire.json','wire.complete'):
            fixed[wire_output/n] = stamp(wire_output/n)
        guard()
        wire = compare(folder,private,wire_output,controls,lock,pin)['receipt']
    extra = {}
    if hosted is not None:
        dirs[hosted] = hosted.lstat()
        dirs[notice.parent] = notice.parent.lstat()
        number = delivery_chain.submitted(read(notice),proposal,proof,pin)
        observer = hosted/'observer-run'
        wait(observer)
        for d in (observer,observer/'comparison',observer/'output'):
            dirs[d] = d.lstat()
        discovery = read(hosted/'discovery.json')
        plan = read(hosted/'plan.json')
        require(number==plan['pull_request']==discovery['pull_request'] and discovery['submission']==pin
                and discovery['plan']==digest(plan) and discovery['review']==proposal['review']
                and plan['revision']==proposal['head'] and plan['base_revision']==base and plan['branch']==branch)
        review = read(observer/'comparison/review.json')
        require(review['review']==proposal['review'] and review['tree']==proposal['tree']
                and review['approval'] is review['acceptance'] is None and review['publication_authorized'] is
                review['dispatch_authorized'] is False)
        with capacity_slot(lock,hosted,controls,True):
            checked = supervised_ci.hosted(hosted/'plan.json',digest(plan),checkpoint=guard)
            require(checked==review['comparison'] and checked['ready_for_review'] is checked['passed'] is True)
        extra = dict(pull_request=number,run=checked['run_id'],steps=checked['steps'],capture=checked['capture_digest'])
    with returned_scope(folder,guard,120):
        require(delivery_submission.prepare(scope,controls,lock,proposal['cycle'],branch)==proposal)
        packet = read(scope/'first.json')['review_packet']
        require(packet==read(scope/'restart.json')['review_packet'] and packet['selections']==15
                and packet['source']==source and packet['sdk']==launch['sdk'] and packet['repair']['rollback']=='restored'
                and digest(packet)==proposal['review'])
    guard()
    return dict(proposal,submission=pin,wire=wire,**extra)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','private','controls','lock','hosted','notice','wire-output'):
        parser.add_argument('--'+name,type=lambda p:Path(p).absolute(),required=name in ('folder','private','controls','lock'))
    for name in ('source','base','branch'):
        parser.add_argument('--'+name,required=True)
    print(json.dumps(ready(**vars(parser.parse_args())),sort_keys=True))
