"""Compare two pinned SDK listener outputs. No live authority or external writes."""

import argparse
import copy
from hashlib import sha256
import json
from pathlib import Path

from ozagia.core.consumer_intake import unique
from ozagia.core.work_generation import digest
from .local_authority import require
from .sdk_self_check import pinned_report


def normalized(event, replay):
    row=copy.deepcopy(event)
    if 'publication_retry' in row:
        require(row.pop('publication_retry') is True and row['tracking_comparison']['verified'] is True)
    require('publication_interrupted' not in row)
    prepared=row['prepared']
    media=row['media']
    checks=row['portfolio_readers']['checks']
    own=row['ozagia']
    proof=row['overview_integration']
    transfer=row['overview_transfer']
    source=json.dumps(dict(ozagia=own),sort_keys=True,allow_nan=False).encode()
    report=json.dumps(dict(ozagia=own,overview_integration=proof),sort_keys=True,allow_nan=False).encode()
    require(proof.pop('source_report')==sha256(source).hexdigest()+'-tests.json')
    pin=sha256(report).hexdigest()
    require(transfer.pop('input_sha256')==pin and transfer.pop('input_report')==pin+'-tests.json')
    for part in (row,prepared,prepared['local'],prepared['coordinator'],prepared['advisory'],
                 prepared['review_checkout'],own,own['overview_bundle'],proof,transfer,
                 row['ozmaos'],media,media['delivery'],media['edition'],*checks.values()):
        require(part.pop('reused') is replay)
    if 'candidate_checks' in row:
        downstream=row['candidate_checks']
        projected=downstream['media']
        for part in (projected,projected['delivery'],projected['edition'],downstream['ozmaos']):
            require(part.pop('reused') is replay)
    return row

def check_dependents(row):
    downstream=row['candidate_checks']
    prepared=row['prepared']
    local=prepared['local']
    commit=prepared['candidate']
    require(downstream['revision']==commit==local['consumer']['revision'] and downstream['record']==local['record']
            and local['consumer']['phases']==row['consumer']['phases'] and local['consumer']['audit']['vacant'] is True
            and downstream['dispatch_authorized'] is False and downstream['acceptance'] is None)
    for lane,key in [('media','revision'),('ozmaos','sdk_revision')]:
        before=copy.deepcopy(row[lane])
        after=copy.deepcopy(downstream[lane])
        require(before.pop(key)==row['revision'] and after.pop(key)==commit)
        for name in (None,'delivery','edition') if lane=='media' else (None,):
            a,b=(before[name],after[name]) if name else (before,after)
            require(a.pop('record')!=b.pop('record') and a['status']==b['status']=='passed')
        require(digest(before)==digest(after))

def publication(prior, later):
    """Only the SDK hosted evidence and its coordinator readback may return."""
    require('coordinator_readback' not in prior and 'publication_retry' not in prior)
    held=prior['tracking_comparison']
    require(held['status']=='held' and held['verified'] is False and held['reason']=='PublicationUnavailable'
            and 'hosted' not in held and held['integration']['status']=='matched')
    expected=copy.deepcopy(later)
    require(type(expected.pop('publication_retry',False)) is bool)
    require(expected.pop('coordinator_readback')['status']=='matched')
    tracked=expected['tracking_comparison']
    require(tracked['status']=='matched' and tracked['verified'] is True and tracked.pop('hosted')['verified'] is True
            and 'reason' not in tracked)
    tracked.update(status='held',verified=False,reason='PublicationUnavailable')
    require(digest(expected)==digest(prior))


def check_integration(row,base,prepared,assessment,local,staged):
    tracking=row['tracking_comparison']
    integrated=tracking['integration']
    candidate=integrated['private_candidate']
    hosted=tracking['hosted']
    returned=row['coordinator_readback']
    require(base==integrated['base'] and len(assessment['tests'])==candidate['tests']
            and digest(assessment)==candidate['assessment_digest']==returned['assessment_digest'])
    require(prepared['candidate']==candidate['commit']==hosted['private_commit']==returned['commit'])
    require(prepared['tree']==integrated['tree']==hosted['tree']==returned['tree'])
    require(tracking['verified'] is True and hosted['verified'] is True and returned['status']==integrated['status']=='matched'
            and hosted['revision']==integrated['revision']==returned['revision'] and returned['hosted_capture']==hosted['capture']
            and hosted['snapshot']==row['portfolio_readers']['snapshot'])


def compare(first, second, returned_report=None, *, private=False):
    from . import sdk_portfolio_readers as portfolio, sdk_schema_readers, sdk_aperture, sdk_lease_comparison
    row=normalized(first,False)
    require(digest(row)==digest(normalized(second,True)))
    if returned_report is not None:
        later=normalized(returned_report,True)
        publication(row,later)
        row=later
    readers=row['portfolio_readers']
    checks=readers['checks']
    require(row['status']=='passed' and not readers['held'] and set(checks)==
            {'C0','C1','C2','C3','Q1','D0.1','lease','aperture'})
    for name,(_,count,pin) in portfolio.SUITES.items():
        suite=checks[name]
        require(suite['status']=='passed' and suite['revision']==portfolio.CURRENT
                and suite['task']==portfolio.PREFIX+name and suite['result']['count']==count
                and digest(suite['result'])==pin)
    for name,module,key in [('C0',sdk_schema_readers,'rows'),('lease',sdk_lease_comparison,'observations'),
                            ('aperture',sdk_aperture,'observations')]:
        item=dict(checks[name])
        item.pop('record')
        require(digest(item)==digest(module.assess(item[key])))
    if 'candidate_checks' in row:
        check_dependents(row)
    base=row['revision']
    consumer=row['consumer']
    require(consumer['phases']==dict(start=[1,1],overlap='excluded',release='release',takeover=[2,1],
            old_release='fenced',old_write='fenced',renew=None,recover=[2,2],stale='fenced',finish='release',repeat_release='release'))
    require(consumer['revision']==base and consumer['audit']['vacant'] is True
            and consumer['audit']['transitions']==5 and consumer['audit']['last_generation']==2)
    prepared=row['prepared']
    assessment=prepared['assessment']
    local=prepared['local']
    staged=prepared['coordinator']
    require(base==prepared['base']==assessment['base']==local['rollback_revision']==staged['base'])
    require(prepared['writer_lease']['agent']=='mock.writer' and assessment['review_lease']['agent']=='mock.review'
            and assessment['verified'] is True and assessment['results']['candidate_with_fault_failed']==[assessment['detected']]
            and assessment['results']['candidate_passed']==len(assessment['tests']) and assessment['tests']==local['storage']['tests'])
    require(prepared['candidate']==local['revision']==staged['commit'] and local['status']=='passed'
            and local['readback']['exact_single_file'] is True and staged['status']=='staged' and staged['published'] is False)
    require(prepared['tree']==assessment['tree']==local['readback']['integrated_tree']==staged['tree'])
    if private:
        require('tracking_comparison' not in row and 'hosted_ci' not in row and 'coordinator_readback' not in row
                and returned_report is None and 'candidate_checks' in row and prepared['candidate']!=base
                and prepared['advisory']['status']=='reported' and staged['ref']=='refs/ozagia/review/'+base)
    else:
        check_integration(row,base,prepared,assessment,local,staged)
    media=row['media']
    os_result=row['ozmaos']
    ci=row['os_ci']
    require(media['revision']==os_result['sdk_revision']==base and os_result['revision']==ci['revision']
            and media['tests']==151 and len(set(os_result['tests']))==18 and len(os_result['tests'])==18
            and ci['verified'] is True and ci['event']=='push' and os_result['status']=='passed'
            and media['controller']==media['edition']['controller']==media['delivery']['controller']
            and media['status']==media['edition']['status']==media['delivery']['status']=='passed')
    own=row['ozagia']
    proof=row['overview_integration']
    transfer=row['overview_transfer']
    require(own['overview_verification']['rollback']=='restored' and proof['status']=='matched'
            and proof['tests']==own['total'] and proof['inventory']==own['inventory']
            and proof['revision']==transfer['revision']==own['overview_bundle']['revision']
            and proof['tree']==transfer['tree']==own['overview_verification']['candidate_tree']
            and transfer['vacant'] is True and transfer['effects']==3 and transfer['transitions']==6)
    return dict(scope='private candidate only' if private else 'retained listener report comparison only',
                status='review_required' if private else 'matched',comparison=digest(row),
                publication_recovered=returned_report is not None,
                sdk=None if private else row['tracking_comparison']['hosted']['revision'],
                sdk_capture=None if private else row['tracking_comparison']['hosted']['capture'],candidate=prepared['candidate'],
                overview=proof['revision'],overview_tests=proof['tests'],overview_ledger=transfer['ledger'],
                media_tests=media['tests'],os_tests=len(os_result['tests']),os_push=ci['run'],
                approval=None,acceptance=None,dispatch_authorized=False,live_handover=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('first','first_pin','second','second_pin','controls'):
        parser.add_argument(name)
    parser.add_argument('--returned',nargs=2,metavar=('REPORT','SHA256'))
    args=parser.parse_args()
    controls=Path(args.controls).absolute()
    folders={controls,Path(args.first).parent,Path(args.second).parent}
    if args.returned:
        folders.add(Path(args.returned[0]).parent)
    def guard():
        import os
        require(controls.resolve(strict=True)==controls and controls.is_dir())
        require(not any(os.path.lexists(d/k) for d in folders
                        for k in ('STOP','PAUSE')))
    a,check_a=pinned_report(args.first,args.first_pin,guard)
    b,check_b=pinned_report(args.second,args.second_pin,guard)
    third=None
    if args.returned:
        c,check_c=pinned_report(*args.returned,guard)
        third=json.loads(c,object_pairs_hook=unique)
    result=compare(json.loads(a,object_pairs_hook=unique),json.loads(b,object_pairs_hook=unique),third)
    if args.returned:
        check_c()
    check_a()
    check_b()
    print(json.dumps(result,sort_keys=True))
