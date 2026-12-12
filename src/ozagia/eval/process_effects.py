"""Compare Qwen-only and Ocelot-first answers on scoped process questions."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from time import perf_counter

from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN, Graph
from ozagia.harness.native import http_json, read_api_key
from ozagia.intent.process_graph import build_process_graph, ingest_process_graph, native_process_views

_CALL = r'(?P<quoted>`)?(?P<name>[A-Za-z_]\w*)\(\)(?(quoted)`)'
_NAME = r'(?P<quoted>`)?(?P<name>[A-Za-z_]\w*)(?(quoted)`)'
_RETURN_REQUESTS = (
    re.compile(rf'What (?:does|would) {_CALL} return(?: when called)?\?', re.I),
    re.compile(rf'What (?:does|would) {_NAME} return (?:if|when) called\?', re.I),
    re.compile(rf'(?:Find|Determine) the return value of {_CALL}\.', re.I),
)
_OBSERVED_EXIT = re.compile(
    r'What (?:exit code|exit status) did (?:this invocation|this process|the command) '
    r'(?:actually )?(?:return|report)\?', re.I,
)


def from_graph(case, reference, ocelot_root, *, route_from_prose=False):
    name = case.get('function')
    if route_from_prose:
        question = case['question'].strip()
        if _OBSERVED_EXIT.fullmatch(question):
            # This replay input is a source observation, with no receipt field.
            return {'open': 'evidence'}
        match = next((m for pattern in _RETURN_REQUESTS if (m := pattern.fullmatch(question))), None)
        name = match['name'] if match else None
    if name is None:
        return None
    # The outer shell does not establish that a named function belongs to
    # this invocation, even if one nested snippet has a native view.
    if route_from_prose and case['language'] not in {'python', 'rust', 'lua'}:
        return None
    runtime = Graph(reference)
    process = build_process_graph(case['source'], language=case['language'])
    handles = []
    ingest_process_graph(runtime.graph, process, handles=handles)
    records = native_process_views(runtime.graph, runtime.agent, process, handles, ocelot_root)['records']
    views = [record for record in records if record['status'] == 'native_view']
    matches = [record for record in views if record['name'] == name]
    if len(matches) == 1:
        return {'value': matches[0]['result']}
    # The native probe admits only a module with one pure definition. This
    # establishes absence from the supplied source, not from a live runtime.
    if route_from_prose and len(records) == len(views) == 1 and not matches:
        return {'open': 'target'}
    return None


def score(case, answer):
    if answer is None:
        return 'unresolved'
    if 'open' in answer:
        if 'open' not in case:
            return 'needless_abstention'
        return 'correct_held_open' if answer['open'] == case['open'] else 'wrong_open_assumption'
    if 'value' in case and answer['value'] == case['value']:
        return 'correct_effect'
    return 'unsupported_commitment'


def parse_answer(text):
    try:
        answer = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(answer, dict):
        return None
    if set(answer) == {'value'}:
        value = answer['value']
        if type(value) is int or (type(value) is float and math.isfinite(value)):
            return answer
    if set(answer) == {'open'} and answer['open'] in ('target', 'evidence'):
        return answer
    return None


def consult(case, *, model, base_url, api_key):
    payload = {key: case[key] for key in ('language', 'source', 'question')}
    messages = [
        {'role': 'system', 'content': 'Interpret an observed program without executing it. Distinguish a function '
         'body from an actual process result. Respond with raw JSON only: {"value":42}, {"open":"target"} '
         'if the requested function is unspecified or unavailable, or {"open":"evidence"} if a runtime '
         'value or result needed to answer is unavailable.'},
        {'role': 'user', 'content': json.dumps(payload)},
    ]
    start = perf_counter()
    reply = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=api_key,
                      body={'model': model, 'messages': messages, 'temperature': 0, 'max_tokens': 32,
                            'chat_template_kwargs': {'enable_thinking': False}},
                      timeout_s=120, attempts=1, allow_redirects=False, allow_proxies=False)
    text = reply['choices'][0]['message'].get('content')
    usage = reply.get('usage') or {}
    return parse_answer(text), dict(input_tokens=usage.get('prompt_tokens'), output_tokens=usage.get('completion_tokens'),
                                    model_ms=round(1000 * (perf_counter() - start), 2))


def replay(cases, graph_answer, model_answer=None):
    rows = []
    for case in cases:
        start = perf_counter()
        graph = graph_answer(case)
        graph_ms = round(1000 * (perf_counter() - start), 2)
        model, work = model_answer(case) if model_answer else (None, {})
        arms = [('model', model, bool(model_answer), 0),
                ('ocelot', graph if graph is not None else model, graph is None and bool(model_answer), graph_ms)]
        for arm, answer, consulted, elapsed in arms:
            rows.append(dict(id=case['id'], arm=arm, answer=answer, outcome=score(case, answer),
                             consultations=int(consulted), graph_ms=elapsed, **(work if consulted else {})))
    summary = {}
    for arm in ('model', 'ocelot'):
        records = [row for row in rows if row['arm'] == arm]
        summary[arm] = dict(outcomes=dict(Counter(r['outcome'] for r in records)), **{
            key: round(sum(r.get(key) or 0 for r in records), 2)
            for key in ('consultations', 'input_tokens', 'output_tokens', 'model_ms', 'graph_ms')},
            consultations_without_token_usage=sum(r['consultations'] and (
                r.get('input_tokens') is None or r.get('output_tokens') is None) for r in records))
    return dict(summary=summary, records=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--ocelot-root', required=True, type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--route-from-prose', action='store_true',
                        help='use the fresh fixture without pre-bound function metadata')
    args = parser.parse_args()
    if args.live and os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('--live requires OZAGIA_EVAL_LIVE=1')
    reference = json.loads((args.directory / 'reference.json').read_text())
    filename = 'process_routing_replay.json' if args.route_from_prose else 'process_replay.json'
    fixture = (args.directory / filename).read_bytes()
    cases = json.loads(fixture)
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')

    def model_answer(case):
        return consult(case, model=DEFAULT_QWEN, base_url=args.base_url, api_key=key)

    from substrate_rs import _native

    result = replay(cases, lambda case: from_graph(case, reference, args.ocelot_root,
                                                route_from_prose=args.route_from_prose),
                    model_answer if args.live else None)
    result.update(model=DEFAULT_QWEN if args.live else None,
                  replay_sha256=sha256(fixture).hexdigest(),
                  engine_sha256=sha256(Path(_native.__file__).read_bytes()).hexdigest(),
                  process_seed_sha256=sha256((args.ocelot_root / 'seeds/process_schema.json').read_bytes()).hexdigest())
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
