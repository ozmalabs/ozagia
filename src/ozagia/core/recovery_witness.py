"""Retain the disposable B4 transition evidence without transcripts or local paths."""
from hashlib import sha256
import json
import re

from ozagia.core.work_generation import digest

VERIFIER = '271f3d5fbfcc3660008a76fefbcc29d4b6d365e2c8ade65634347155ecf8c598'


def capture(root, proof):
    from ozagia.core.renewal_review import _unique
    from ozagia.eval.route_evidence import replay

    def load(raw):
        return json.loads(raw, object_pairs_hook=_unique)

    if proof['checkpoint'] != 'checkpoint.json' or proof['route_evidence'] != 'route-events.jsonl':
        raise ValueError('unexpected recovery artifacts')
    checkpoint = load((root / 'checkpoint.json').read_bytes())
    events = [load(line) for line in (root / 'route-events.jsonl').read_bytes().splitlines()]
    projection = replay(events, scope='b4-fixture')
    if (len(events) != 16 or projection['events'] != 15 or events[6] != events[7]
            or [v['event_id'] for v in projection['observations']] != ['resumed:review-2']
            or sha256((root / 'verify.py').read_bytes()).hexdigest() != VERIFIER):
        raise ValueError('unexpected recovery replay')
    transitions, reviews = [], []
    for event in events:
        data = event['data']
        if event['kind'] in ('start', 'finish'):
            transitions.append([event['id'], data['workspace'], data.get('status'),
                                data.get('failure'), data.get('intervention')])
        if event['kind'] == 'verdict':
            name = 'review-2.json' if event['id'] == 'resumed:review-2' else 'review-1.json'
            raw = (root / name).read_bytes()
            artifact = load(raw)
            if (data['evidence'] != name + '#sha256:' + sha256(raw).hexdigest()
                    or artifact['verifier_sha256'] != VERIFIER or artifact['workspace'] != data['workspace']
                    or artifact['timed_out'] is not False or digest(artifact['returncode']) != digest(0)
                    or artifact['stdout'] or artifact['stderr']):
                raise ValueError('unbound recovery verdict')
            reviews.append([event['id'], data['result'], data['supersedes'], data['workspace']])
    summary = proof['resumed']['summary']
    return dict(source_report=digest(proof), initial=checkpoint['workspace_before'], scope=checkpoint['scope'],
                reconciled=proof['reconciliation']['workspace'], transitions=transitions, reviews=reviews,
                receipts=proof['resumed']['test_receipts'], tools=summary['tools_by_name'],
                stopped=summary['stopped'], exit_code=summary['exit_code'],
                checks=[[proof['review'][k][field] for field in ('workspace', 'returncode', 'timed_out')]
                        for k in ('before', 'after')])


def valid(data):
    witness = data.get('witness')
    if not isinstance(witness, dict) or not isinstance(witness.get('checks'), list) or len(witness['checks']) != 2:
        return False
    initial, broken = witness.get('initial'), witness.get('reconciled')
    last = witness['checks'][1]
    if not isinstance(last, list) or not last:
        return False
    fixed = last[0]
    if not all(isinstance(v, str) and re.fullmatch('[0-9a-f]{64}', v)
               for v in (initial, broken, fixed, witness.get('source_report'))) or len({initial, broken, fixed}) != 3:
        return False
    first = ['resumed:review-1', 'accepted', None, fixed]
    expected = dict(
        source_report=witness['source_report'], initial=initial, reconciled=broken,
        scope=['calculator.py'], stopped='done', exit_code=0,
        tools=dict(read=1, edit=1, run_tests=2), checks=[[broken, 1, False], [fixed, 0, False]],
        receipts=[dict(workspace=pin, runner='sandbox_python', suite='developer_unittest',
                       exit_code=code, timed_out=False) for pin, code in ((broken, 1), (fixed, 0))],
        reviews=[first, first, ['resumed:reopen', 'reopened', first[0], fixed],
                 ['resumed:review-2', 'accepted', 'resumed:reopen', fixed]],
        transitions=[
            ['interrupted:start', initial, None, None, None],
            ['interrupted:finish', broken, 'interrupted', 'lost_edit_reply', 'reconciled_committed_no_replay'],
            ['resumed:start', broken, None, None, None],
            ['resumed:finish', fixed, 'completed', None, 'fresh_recovery_brief'],
            ['cancelled:start', fixed, None, None, None],
            ['cancelled:finish', fixed, 'cancelled', None, 'scripted_sigint_before_commit'],
            ['outage:start', fixed, None, None, None],
            ['outage:finish', fixed, 'provider_outage', 'http_503', None],
        ])
    base = {k: data[k] for k in ('verified', 'tests', 'failed', 'returncode', 'log_sha256', 'scope',
                                 'live_handover')}
    return digest(data) == digest(dict(base, report_digest=expected['source_report'], witness_digest=digest(expected),
                                       interruption='lost_edit_reply',
                                       reconciliation='committed_no_replay',
                                       before=1, after=0, verifier=VERIFIER, witness=expected))
