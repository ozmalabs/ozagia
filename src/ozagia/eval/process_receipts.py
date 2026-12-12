"""Replay reviewed process receipts through Ocelot and Qwen4 without running commands."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from ozagia.eval.process_effects import consult, score
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN, Graph
from ozagia.harness.native import read_api_key

_COUNTER = re.compile(r'(?P<field>[A-Za-z ]+?)(?P<sep>:? )(?P<value>-?\d+)\Z')


def receipt_shape(source, frame):
    """Extract a structural slot, without assuming that the slot is an exit code."""
    candidates = []
    lines = frame.splitlines()
    for index, line in enumerate(lines):
        if match := _COUNTER.fullmatch(line):
            family = 'colon' if match['sep'].startswith(':') else 'space'
            # Retain the reviewed frame boundary as part of the learned key.
            # Identical prose in output is not the same receipt field.
            position = 'first' if index == 0 else 'last' if index == len(lines) - 1 else 'middle'
            redacted = '[redacted output]' in lines
            candidates.append((f'{source} {match["field"]} {family} {position} {redacted}'.lower(),
                               int(match['value'])))
    return candidates[0] if len(candidates) == 1 else (None, None)


def replay(fixture, model_answer):
    train = fixture['teaching']
    cases = fixture['held_out']
    if {r['session'] for r in train} & {r['session'] for r in cases}:
        raise ValueError('teaching and held-out receipts share a session')
    if {r['project'] for r in train} & {r['project'] for r in cases}:
        raise ValueError('teaching and held-out receipts share a project')
    if max(r['date'] for r in train) >= min(r['date'] for r in cases):
        raise ValueError('teaching receipts must predate held-out receipts')
    teaching = []
    for row in train:
        shape, value = receipt_shape(row['source'], row['frame'])
        if shape is None or value != row.get('value'):
            raise ValueError('reviewed receipt does not support its numeric slot')
        teaching.append(dict(trajectory=row['session'], kind='prose', text=shape, intent='receipt-exit'))
    reference = {'version': '1', 'facts': [], 'interpretations': {}}
    graph = Graph(reference, teaching)
    rows = []
    before, before_work = model_answer(dict(
        language='receipt', source='',
        question='What exit code did the observed command return? No execution receipt has been supplied.',
    ))
    for case in cases:
        seen = dict(language='receipt', source=case['frame'], question=(
            'What exit code did the command return? This is the available receipt for the exact tool call; '
            'its stdout/stderr payload was omitted. Do not infer a code from a success flag or an output label.'))
        fallback, work = model_answer(seen)
        shape, value = receipt_shape(case['source'], case['frame'])
        intent, _ = graph.propose('prose', shape) if shape else (None, [])
        learned = {'value': value} if intent == 'receipt-exit' else None
        for arm, answer, invoked in [('qwen', fallback, True), ('frozen', fallback, True),
                                      ('learned', learned if learned is not None else fallback, learned is None)]:
            initial = before if arm == 'qwen' else {'open': 'evidence'}
            rows.append(dict(id=case['id'], arm=arm, stage='before_receipt',
                             outcome=score({'open': 'evidence'}, initial), answer=initial,
                             consultations=int(arm == 'qwen'), **(before_work if arm == 'qwen' else {})))
            rows.append(dict(id=case['id'], arm=arm, stage='after_receipt', outcome=score(case, answer),
                             answer=answer, consultations=int(invoked), **(work if invoked else {})))
    summary = {}
    for arm in ('qwen', 'frozen', 'learned'):
        summary[arm] = {}
        for stage in ('before_receipt', 'after_receipt'):
            subset = [r for r in rows if (r['arm'], r['stage']) == (arm, stage)]
            summary[arm][stage] = dict(outcomes=dict(Counter(r['outcome'] for r in subset)), **{
                key: round(sum(r.get(key) or 0 for r in subset), 2)
                for key in ('consultations', 'input_tokens', 'output_tokens', 'model_ms')})
    return dict(summary=summary, records=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('live comparison requires --live and OZAGIA_EVAL_LIVE=1')
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    data = args.fixture.read_bytes()
    fixture = json.loads(data)
    result = replay(fixture, lambda case: consult(case, model=DEFAULT_QWEN, base_url=args.base_url, api_key=key))
    result.update(model=DEFAULT_QWEN, fixture_sha256=sha256(data).hexdigest())
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
