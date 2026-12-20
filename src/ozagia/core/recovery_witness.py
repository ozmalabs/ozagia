"""Retain the disposable B4 transition evidence without transcripts or local paths."""
from hashlib import sha256
import json
import math
import re

from ozagia.core.work_generation import digest

VERIFIER = '271f3d5fbfcc3660008a76fefbcc29d4b6d365e2c8ade65634347155ecf8c598'

# Requests include retries without responses. Tokens are scripted usage only.
ATTEMPTS = {
    'interrupted': (2, 2, 2, 'interrupted'),
    'resumed': (5, 5, 4, 'done'),
    'cancelled': (2, 2, 2, 'interrupted'),
    'outage': (3, 0, 0, 'error'),
}


def micros(value, scale):
    if type(value) not in (float, int) or not 0 <= value <= 160_000 or not math.isfinite(value):
        raise ValueError('invalid recovery timing')
    return round(value * scale)


def usage(attempt, wall, model, tools):
    requests, steps, calls, _ = ATTEMPTS[attempt]
    if (not isinstance(model, list) or not isinstance(tools, list) or len(model) != steps or len(tools) != calls
            or any(type(t) is not int or not 0 <= t <= 160_000_000 for t in [wall, *model, *tools])):
        raise ValueError('invalid recovery timing inventory')
    return dict(provider_requests=requests, tool_calls=calls, wall_us=wall, model_steps_us=model, tools_us=tools,
                model_us=sum(model) if model else None, tool_us=sum(tools) if tools else None,
                tokens_in=steps * 10 if steps else None, tokens_out=steps * 2 if steps else None, cost_usd=None)


def measure(root, events, proof, load):
    result = {}
    routes = [e['data']['route'] for e in events if e['kind'] == 'decision']
    if (len(routes) != len(ATTEMPTS) or len({digest(route) for route in routes}) != 1
            or routes[0]['provider'] != 'fixture' or routes[0]['model'] != 'stub-model'
            or routes[0]['model_revision'] != 'b4-script-v1'):
        raise ValueError('unexpected recovery provider')
    for event in events:
        if event['kind'] != 'finish':
            continue
        name = event['attempt']
        if name not in ATTEMPTS or name in result or event['id'] != name + ':finish':
            raise ValueError('unexpected recovery attempt')
        requests, count, calls, stopped = ATTEMPTS[name]
        summary = load((root / name / 'summary.json').read_bytes())
        steps = [load(line) for line in (root / name / 'transcript.jsonl').read_bytes().splitlines()]
        model = [step['ms'] for step in steps]
        tools = [tool['ms'] for step in steps for tool in step['tools']]
        metrics = event['data']['measurements']
        wall = metrics['wall_s']
        if micros(summary['wall_s'], 1_000_000) > micros(wall, 1_000_000) + 1000:
            raise ValueError('inconsistent attempt duration')
        row = usage(name, micros(wall, 1_000_000), [micros(t, 1000) for t in model],
                    [micros(t, 1000) for t in tools])
        expected = dict(model='stub-model', steps=count, tool_calls=calls, tokens_in=10*count,
                        tokens_out=2*count, cost_usd=None, stopped=stopped)
        expected_metrics = dict(wall_s=wall, provider_requests=requests, tool_calls=calls,
                                tokens_in=row['tokens_in'], tokens_out=row['tokens_out'], cost_usd=None,
                                model_ms=sum(model) if name == 'resumed' else None,
                                tool_ms=sum(tools) if name == 'resumed' else None)
        if (digest(metrics) != digest(expected_metrics)
                or digest({k: summary[k] for k in expected}) != digest(expected)
                or digest([s['usage'] for s in steps]) != digest([dict(prompt_tokens=10, completion_tokens=2)] * count)
                or (name in ('resumed', 'outage') and summary['wall_s'] != wall)
                or (name == 'resumed' and digest(summary) != digest(proof['resumed']['summary']))
                or (name == 'interrupted' and (
                    round(wall, 3) != proof['interrupted']['wall_seconds']
                    or digest(proof['interrupted']['provider_requests']) != digest(requests)
                    or digest(proof['interrupted']['fixture_usage']) != digest([s['usage'] for s in steps])))):
            raise ValueError('inconsistent recovery measurements')
        result[name] = row
    if set(result) != set(ATTEMPTS):
        raise ValueError('missing recovery measurements')
    return result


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
    return dict(measurements=measure(root, events, proof, load), provider='scripted loopback fixture',
                source_report=digest(proof),
                initial=checkpoint['workspace_before'], scope=checkpoint['scope'],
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
    measurements = witness.get('measurements')
    if not isinstance(measurements, dict) or set(measurements) != set(ATTEMPTS):
        return False
    try:
        costs = {name: usage(name, row['wall_us'], row['model_steps_us'], row['tools_us'])
                 for name, row in measurements.items()}
    except (KeyError, TypeError, ValueError):
        return False
    expected = dict(
        measurements=costs, provider='scripted loopback fixture',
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
