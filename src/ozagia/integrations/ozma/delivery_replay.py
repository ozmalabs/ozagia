"""Recheck a completed delivery from local evidence, without starting hosted readers."""
import os
from pathlib import Path
import re

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_chain, delivery_close, delivery_ready, sdk_events, supervised_ci
from .local_authority import require


def verify(plan, template, discovery, proposal, number, proof, review, response, readback, capture, result):
    require(type(plan['run_id']) is int and plan['run_id'] > 0 and type(plan['attempt']) is int
            and type(plan['pull_request']) is int and digest(plan['jobs']) == supervised_ci.JOBS)
    require(plan == dict(template, revision=proposal['head'], branch=proposal['branch'],
                         base_revision=proposal['base'], pull_request=number, run_id=plan['run_id'], attempt=1))
    require(plan['repository'] == proposal['repository'] and plan['base_branch'] == proposal['base_branch'])
    require(discovery == dict(status='review_required', plan=digest(plan), submission=digest(proposal),
                             template=digest(template), review=proposal['review'], revision=proposal['head'],
                             pull_request=number, run=plan['run_id'], approval=None, acceptance=None,
                             dispatch_authorized=False, publication_authorized=False))
    require(response['merged'] is True and re.fullmatch('[0-9a-f]{40}', response['sha'])
            and response['sha'] == result['merge'] == readback['integration']['merge'])
    require(proof['plan_digest'] == digest(plan) and proof['run_id'] == plan['run_id']
            and proof['revision'] == proposal['head'] and proof['attempt'] == 1)
    checksum = proof['capture_digest']
    require(re.fullmatch('[0-9a-f]{64}', checksum) and
            capture == dict(proof, run_file=checksum+'-run.json', jobs_file=checksum+'-jobs.json'))
    require(review == dict(comparison=proof, review=proposal['review'], tree=proposal['tree'], approval=None,
                           acceptance=None, dispatch_authorized=False, publication_authorized=False))
    require(readback == dict(review, integration=readback['integration']) and digest(readback) == result['readback'])


def admission(start, result, cycle, proof, launch, key, runtime):
    require(start['key']==proof['key']==launch['key']==key and start['publication']['runtime']==runtime)
    require(start['publication']['revision']==start['intake']['revision']==cycle['sdk']==launch['sdk'])
    require(start['priority']==start['intake']['ranking']['ranked'][0])
    require(start['publication']['snapshot']==start['intake']['ranking']['snapshot'])
    require(digest(start)==proof['admission'] and result==dict(cycle,admission=proof['admission']))
    require(digest(cycle)==proof['cycle'] and digest(proof)==launch['comparison'])


def reopen(inputs, key, guard):
    folder = inputs['journal']/key
    private, hosted = inputs['output'], inputs['hosted']
    observer = hosted/'observer-run'
    repo, comparison, output = (observer/n for n in ('observer', 'comparison', 'output'))
    request = parse(load(inputs['template']))
    require(digest(request) == inputs['pin'])
    controls, lock = Path(request['controls']), Path(request['lock'])
    paths = (hosted/'plan.json', inputs['ci_template'], hosted/'discovery.json', folder/'submission.json',
             inputs['notice'], comparison/'comparison.json', comparison/'review.json', comparison/'response.json',
             comparison/'readback.json', output/'capture.json', private/'reconciled.json', private/'comparison.json',
             private/'launch.json', observer/'lanes.json', output/'integration.json', output/'suite/completed.json',
             output/'suite/request.json', lock, folder/'start.json',folder/'result.json',folder/'work/delivery/cycle.json')
    guard()
    fixed = {p:stamp(p) for p in paths}
    dirs = {d:d.lstat() for d in (repo, repo/'.git', observer, *(p.parent for p in paths))}

    def stable():
        guard()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(not os.path.lexists(observer/'ci-hold.json'))
        require(all(before and p.resolve(strict=True) == p and stamp(p) == before for p,before in fixed.items()))

    stable()
    with sdk_events.owner(hosted):
        stable()
        plan, template, discovery, proposal, notice, proof, review, response, readback, capture, result, comparison_row = (
            parse(load(p)) for p in paths[:12])
        require(digest(template) == inputs['ci_pin'])
        admission(*(parse(load(p)) for p in paths[-3:]),comparison_row,parse(load(private/'launch.json')),key,inputs['runtime'])
        number = delivery_chain.submitted(notice, proposal, comparison_row, digest(proposal))
        verify(plan, template, discovery, proposal, number, proof, review, response, readback, capture, result)
        stable()
        require(original(repo, 'show', '-s', '--format=%H %P %T', result['merge']).decode().split() ==
                [result['merge'],inputs['base'],proposal['head'],proposal['tree']])
        stable()
        ready = delivery_ready.ready(folder,private,controls,lock,inputs['revision'],inputs['base'],inputs['proposal_branch'])
        require(ready == dict(proposal,submission=digest(proposal),wire=None))
        stable()
        require(delivery_close.close(folder,private,observer,controls,lock,digest(proposal),digest(plan)) == result)
        stable()
        return result
