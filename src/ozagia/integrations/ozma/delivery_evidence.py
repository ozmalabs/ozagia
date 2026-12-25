"""Compare hosted and local delivery records alongside the current governed lane status."""
import argparse
import json
from pathlib import Path

from ozagia.core import bootstrap_review, transfer_review
from ozagia.core.consumer_intake import load, parse
from ozagia.core.work_generation import digest
from . import delivery_review
from .local_authority import require


def compare(packet, hosted, queue):
    require(queue['sdk_tip']['tracking'] == packet['sdk'])
    return _compare(packet, hosted, queue)


def historical(packet, hosted, queue, start, first, earlier, current):
    """Report a pinned completed workload separately from a later tracking observation."""
    tip = queue['sdk_tip']
    publication = start['publication']
    intake = start['intake']
    require(first['intake']['observation']==intake['observation'] and first['intake']['revision']==intake['revision'])
    require(tip['tracking']!=packet['sdk'] and first['review_packet']==packet and first['publication']==publication)
    require(publication['snapshot']==queue['snapshot'] and publication['runtime']==queue['pins']['runtime']
            and publication['revision']==intake['revision']==packet['sdk'] and publication['dispatch_authorized'] is False)
    for row,revision,pin in ((earlier,packet['sdk'],intake['observation']),(current,tip['tracking'],tip['record'])):
        scope = row['scope']
        require(digest(scope)==pin and scope['project']=='ozma-sdk' and scope['snapshot']==queue['snapshot']
                and scope['kind']=='sdk-tracking-observation-v1' and row['status']=='observed'
                and row['approval'] is None and row['dispatch_authorized'] is False)
        result = row['result']
        require(digest(result)==row['digest'] and result['tracking']==revision and result['status']=='revision_review_required'
                and result['approval'] is result['acceptance'] is None and result['applied'] is result['live_handover'] is
                result['publication_authorized'] is result['dispatch_authorized'] is False)
    require(dict(current['result'],record=tip['record'])==tip and intake['observation']!=tip['record'])
    require(all(lane['status']=='held' for lane in queue['transfer_review']['lanes']))
    return dict(_compare(packet,hosted,queue),scope='historical local delivery comparison',
                admitted_observation=intake['observation'],current_observation=tip['record'],current_sdk=tip['tracking'],
                current_sdk_verified=False,publication_authorized=False)


def _compare(packet, hosted, queue):
    transfer = queue['transfer_review']
    require([r['lane'] for r in transfer['lanes']] == list(transfer_review.LANES))
    require(queue['packet_verified'] is True)
    products = hosted['products']
    private = hosted['private_comparison']
    require(digest(products) == packet['products_pin'] and products['claim'] == packet['claim']
            and products['records'] == packet['records'] and products['publication'] == 'awaiting_contributor')
    require(private['private_merge'] == packet['private_merge'] == products['private_merge']
            and private['hosted_merge'] == hosted['merge'] and hosted['merge'] != packet['private_merge']
            and private['tree'] == hosted['tree'] == packet['tree'] and private['tests'] == packet['tests']
            and private['inventory'] == hosted['inventory'] == packet['inventory']
            and private['hosted_report'] == hosted['tested'] and hosted['result'] == packet['result_pin']
            and hosted['ledger'] == packet['repair']['ledger'])
    delivery = hosted['delivery']
    require(delivery['merged'] == packet['sdk'] == delivery['main']['revision'] and delivery['main']['verified'] is True
            and delivery['dependents']['records'] == packet['records'] and delivery['dependents']['selections'] == 15)
    require(all(row['dispatch_authorized'] is False and row['approval'] is row['acceptance'] is None
                for row in (packet, hosted, private, delivery)))
    sdk = dict(sdk=packet['sdk'], main_steps=delivery['main']['steps'], branch_steps=delivery['branch']['steps'])
    if delivery.get('task')=='span':
        from . import span_revision
        require(packet['sdk']==span_revision.MERGED and delivery['authorship']=='external'
                and delivery['main']['skipped']==delivery['branch']['skipped']==1
                and sdk['main_steps']==99 and sdk['branch_steps']==91)
        sdk.update(main_skipped=1,branch_skipped=1,reason='tag-only snapshot version check',authorship='external')
    if delivery.get('task') in ('stream-subject', 'stream-query', 'json-response'):
        from .stream_ci import MERGED, QUERY_MERGED, JSON_MERGED
        expected = {'stream-subject': MERGED, 'stream-query': QUERY_MERGED, 'json-response': JSON_MERGED}[delivery['task']]
        require(packet['sdk'] == expected and delivery['main']['skipped'] == delivery['branch']['skipped'] == 1
                and sdk['main_steps'] == 28 and sdk['branch_steps'] == 27)
        sdk.update(main_skipped=1, branch_skipped=1, reason='tag-only snapshot version check')
    observed = [sdk,
                packet['consumer'], dict(report=products['media'], publication=products['publication']),
                dict(report=products['gateway'], publication=products['publication']),
                dict(provider=products['provider'], host_lease=None),
                dict(merge=hosted['merge'], tests=packet['tests'], repair=packet['repair'])]
    return dict(scope='local delivery comparison', snapshot=queue['snapshot'], watcher_runtime=queue['pins']['runtime'],
                first_gate=transfer['first_gate'], accountable_writer=transfer['accountable_writer'],
                inventory_acceptance=transfer['inventory_acceptance'], records=packet['records'],
                lanes=[dict(lane=lane['lane'], governed_status=lane['status'], local=result)
                       for lane, result in zip(transfer['lanes'], observed, strict=True)],
                local_claim=packet['claim'], ownership_return=packet.get('ownership_return'),
                hosted_capture=hosted['capture'], delivery_review=digest(packet),
                approval=None, acceptance=None, live_handover=False, dispatch_authorized=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('scope', 'controls', 'lock', 'integration'):
        parser.add_argument('--' + name, type=lambda p: Path(p).absolute(), required=True)
    for name in ('base', 'source-revision', 'sdk-revision', 'review-pin', 'hosted-pin'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--historical-without-return', dest='require_return', action='store_false')
    args = parser.parse_args()
    packet = delivery_review.proposal(args.scope, args.controls, args.lock, args.base,
                                      args.source_revision, args.sdk_revision, require_return=args.require_return)
    hosted = parse(load(args.integration))
    require(digest(packet) == args.review_pin and digest(hosted) == args.hosted_pin)
    queue, _ = bootstrap_review.read_pair(args.controls)
    result = compare(packet, hosted, queue)
    require(delivery_review.proposal(args.scope, args.controls, args.lock, args.base,
                                     args.source_revision, args.sdk_revision, require_return=args.require_return) == packet)
    require(bootstrap_review.read_pair(args.controls)[0] == queue and parse(load(args.integration)) == hosted)
    print(json.dumps(result, sort_keys=True))
