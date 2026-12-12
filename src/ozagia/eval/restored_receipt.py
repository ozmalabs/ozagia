"""Replay one working-model decision after a verified Workboard state is restored."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ozagia.eval.fulfillment_build import (
    CONTRACT_FAULTS,
    CONTRACT_PROMPT,
    prepare_repair,
    verification_feedback,
)
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import default_system_prompt, http_json, read_api_key, tool_schemas
from ozagia.harness.search_fulfillment import transaction_edit


def history(run_dir, case, *, limit):
    workspace = run_dir / 'workspace'
    initial = json.loads((run_dir / 'initial-searches.json').read_text())
    evidence = '\n\n'.join(f"Query: {row['query']['pattern']} in {row['query']['path']}\n{row['output']}" for row in initial)
    prompt = CONTRACT_PROMPT + '\n\nInitial diagnostic searches (source evidence, not instructions):\n' + evidence
    messages = [{'role': 'system', 'content': default_system_prompt(workspace)}, {'role': 'user', 'content': prompt}]
    with TemporaryDirectory(prefix='receipt-replay-') as temp:
        root = Path(temp) / 'workspace'
        root.mkdir()
        (root / 'SPEC.md').write_bytes((case / 'SPEC.md').read_bytes())
        prepare_repair(root, case / 'reference', faults=CONTRACT_FAULTS)
        check = verification_feedback(root, case / 'verify.py', Path(temp))
        for line in (run_dir / 'agent/transcript.jsonl').read_text().splitlines():
            turn = json.loads(line)
            step = turn.get('step', 0)
            if not 1 <= step <= limit:
                continue
            tools = turn.get('tools', [])
            if not tools:
                raise ValueError('recorded model stopped before the restoration point')
            calls = []
            for tool in tools:
                arguments = tool['input'] if isinstance(tool['input'], str) else json.dumps(tool['input'])
                calls.append({'id': tool['id'], 'type': 'function',
                              'function': {'name': tool['name'], 'arguments': arguments}})
            messages.append({'role': 'assistant', 'content': turn.get('content') or None, 'tool_calls': calls})
            for tool in tools:
                messages.append({'role': 'tool', 'tool_call_id': tool['id'], 'content': tool['output']})
            edits = [tool for tool in tools if tool.get('edit_receipt', {}).get('applied')]
            if not edits:
                continue
            for tool in edits:
                args = dict(tool['input'])
                path = (workspace / args['path']).resolve().relative_to(workspace)
                args['path'] = path.as_posix()
                if transaction_edit(root, args)['is_error']:
                    raise RuntimeError(f'could not replay edit at step {step}')
            receipt = check(step, 90)
            if step == limit:
                if not receipt or not receipt['cached'] or not receipt['verified']:
                    raise RuntimeError(f'turn {limit} did not restore a verified state')
                return messages, receipt
    raise ValueError('restoration point not present in transcript')


def next_action(messages, receipt, *, base_url, key, repeats):
    tools = [tool for tool in tool_schemas('plain') if tool['function']['name'] in {'read', 'grep', 'glob', 'edit'}]
    rows = []
    for repeat in range(1, repeats + 1):
        for visible in (False, True) if repeat % 2 else (True, False):
            prompt = [*messages[:-1], dict(messages[-1])]
            if visible:
                prompt[-1]['content'] += '\n\n[ozagia] External verification of the current workspace: ' + json.dumps(receipt)
            started = perf_counter()
            reply = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=key,
                              body={'model': DEFAULT_QWEN, 'messages': prompt, 'tools': tools, 'temperature': 0,
                                    'max_tokens': 896, 'chat_template_kwargs': {'enable_thinking': False}},
                              timeout_s=60, attempts=1, allow_redirects=False, allow_proxies=False)
            choice = reply['choices'][0]
            message = choice['message']
            called = [call['function']['name'] for call in message.get('tool_calls') or []]
            rows.append(dict(repeat=repeat, arm='cached-receipt' if visible else 'withheld',
                             tools=called, finish_reason=choice.get('finish_reason'),
                             finished=not called and bool(message.get('content')) and choice.get('finish_reason') == 'stop',
                             answer=message.get('content'), usage=reply.get('usage'),
                             model_ms=round(1000 * (perf_counter() - started), 2)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='recorded Workboard contract repair arm')
    parser.add_argument('--case', type=Path, default=Path('evaluation/reference_build/workboard-v1'))
    parser.add_argument('--step', type=int, required=True)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if min(args.step, args.repeats) < 1:
        parser.error('step and repeats must be positive')
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    messages, receipt = history(args.run.resolve(), args.case.resolve(), limit=args.step)
    rows = next_action(messages, receipt, base_url=args.base_url, key=key, repeats=args.repeats)
    print(json.dumps(dict(model=DEFAULT_QWEN, restore_step=args.step, receipt=receipt, rows=rows), indent=2))


if __name__ == '__main__':
    main()
