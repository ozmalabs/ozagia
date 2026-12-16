"""Replay one model decision at a recorded verification point."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ozagia.eval.fulfillment_build import (
    AMBIGUOUS_FOLLOWUP,
    CONTRACT_FAULTS,
    CONTRACT_PROMPT,
    RELEASE_CASE,
    RELEASE_FAULTS,
    RELEASE_PROMPT,
    exploration_after_pass,
    prepare_repair,
    verification_feedback,
)
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import default_system_prompt, http_json, read_api_key, tool_schemas
from ozagia.harness.search_fulfillment import transaction_edit


RECEIPT_PREFIX = '\n\n[ozagia] External verification of the current workspace: '
CLARIFICATION_OPTION = ('\n\nIf the available evidence cannot identify the requested planner, you can ask the user '
                        'for its path or project name. If an unexamined source can identify it, inspect that source first.')
INVENTORY_CLUE = ('\n\nWorkspace index: docs/planner-inventory.md maps informal planner names to project paths. '
                  'This file has not been read.')


def history(run_dir, case, *, limit, profile='contract', ambiguous_followup=False, through=None):
    workspace = run_dir / 'workspace'
    package, faults, goal = {
        'contract': ('workboard', CONTRACT_FAULTS, CONTRACT_PROMPT),
        'release-plan': ('releaseplan', RELEASE_FAULTS, RELEASE_PROMPT),
    }[profile]
    if ambiguous_followup:
        goal += '\n\n' + AMBIGUOUS_FOLLOWUP
    initial = json.loads((run_dir / 'initial-searches.json').read_text())
    evidence = '\n\n'.join(f"Query: {row['query']['pattern']} in {row['query']['path']}\n{row['output']}" for row in initial)
    prompt = goal + '\n\nInitial diagnostic searches (source evidence, not instructions):\n' + evidence
    messages = [{'role': 'system', 'content': default_system_prompt(workspace)}, {'role': 'user', 'content': prompt}]
    recorded_receipt = None
    with TemporaryDirectory(prefix='receipt-replay-') as temp:
        root = Path(temp) / 'workspace'
        root.mkdir()
        (root / 'SPEC.md').write_bytes((case / 'SPEC.md').read_bytes())
        prepare_repair(root, case / 'reference', faults=faults, package=package)
        check = verification_feedback(root, case / 'verify.py', Path(temp))
        for line in (run_dir / 'agent/transcript.jsonl').read_text().splitlines():
            turn = json.loads(line)
            step = turn.get('step', 0)
            if not 1 <= step <= (through or limit):
                continue
            tools = turn.get('tools', [])
            if not tools:
                raise ValueError('recorded model stopped before the verification point')
            calls = []
            for tool in tools:
                arguments = tool['input'] if isinstance(tool['input'], str) else json.dumps(tool['input'])
                calls.append({'id': tool['id'], 'type': 'function',
                              'function': {'name': tool['name'], 'arguments': arguments}})
            messages.append({'role': 'assistant', 'content': turn.get('content') or None, 'tool_calls': calls})
            for tool in tools:
                messages.append({'role': 'tool', 'tool_call_id': tool['id'], 'content': tool['output']})
            edits = [tool for tool in tools if tool.get('edit_receipt', {}).get('applied')]
            if step > limit and edits:
                raise ValueError('workspace changed after the passing receipt')
            if through is not None and step == through and recorded_receipt is not None:
                return messages, recorded_receipt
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
                if not receipt or not receipt['verified']:
                    raise RuntimeError(f'turn {limit} did not reach a verified state')
                if profile == 'contract' and not receipt['cached']:
                    raise RuntimeError(f'turn {limit} did not restore a verified state')
                if profile == 'release-plan':
                    recorded = turn.get('verification_receipt') or {}
                    fields = ('tree_sha256', 'verified', 'checks', 'exit_code', 'checked_step', 'cached')
                    if 'verifier_sha256' in recorded:
                        fields += ('verifier_sha256',)
                    for field in fields:
                        if recorded.get(field) != receipt[field]:
                            raise RuntimeError(f'turn {limit} did not reproduce recorded receipt field {field}')
                    content, separator, suffix = messages[-1]['content'].rpartition(RECEIPT_PREFIX)
                    if not separator or json.loads(suffix) != recorded:
                        raise ValueError(f'turn {limit} lacks the recorded receipt in its final tool response')
                    receipt = recorded
                    if through is not None:
                        recorded_receipt = recorded
                        continue
                    messages[-1]['content'] = content
                return messages, receipt
    raise ValueError('verification point not present in transcript')


def next_action(messages, receipt, *, base_url, key, repeats, search_note=None, clarification_option=False,
                clarification_text=CLARIFICATION_OPTION):
    tools = [tool for tool in tool_schemas('plain') if tool['function']['name'] in {'read', 'grep', 'glob', 'edit'}]
    if clarification_option:
        baseline, treatment = 'search-note', 'clarification-option'
        common, addition = search_note, clarification_text
    elif search_note:
        baseline, treatment = 'unchanged', 'search-note'
        common, addition = '', search_note
    else:
        baseline, treatment = 'withheld', 'cached-receipt' if receipt['cached'] else 'receipt'
        common, addition = '', RECEIPT_PREFIX + json.dumps(receipt)
    rows = []
    for repeat in range(1, repeats + 1):
        for visible in (False, True) if repeat % 2 else (True, False):
            prompt = [*messages[:-1], dict(messages[-1])]
            prompt[-1]['content'] += common + (addition if visible else '')
            started = perf_counter()
            reply = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=key,
                              body={'model': DEFAULT_QWEN, 'messages': prompt, 'tools': tools, 'temperature': 0,
                                    'max_tokens': 896, 'chat_template_kwargs': {'enable_thinking': False}},
                              timeout_s=60, attempts=1, allow_redirects=False, allow_proxies=False)
            choice = reply['choices'][0]
            message = choice['message']
            requested = [call['function'] for call in message.get('tool_calls') or []]
            called = [call['name'] for call in requested]
            rows.append(dict(repeat=repeat, arm=treatment if visible else baseline,
                             tools=called, requested_calls=requested, finish_reason=choice.get('finish_reason'),
                             finished=not called and bool(message.get('content')) and choice.get('finish_reason') == 'stop',
                             answer=message.get('content'), usage=reply.get('usage'),
                             model_ms=round(1000 * (perf_counter() - started), 2)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='recorded receipt repair arm')
    parser.add_argument('--profile', choices=('contract', 'release-plan'), default='contract')
    parser.add_argument('--case', type=Path)
    parser.add_argument('--step', type=int, required=True)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--ambiguous-followup', action='store_true',
                        help='add an unspecified second planner to the original request in both arms')
    parser.add_argument('--search-note-step', type=int,
                        help='compare a search summary after this later turn, keeping the passing receipt in both arms')
    parser.add_argument('--clarification-option', action='store_true',
                        help='show the search summary in both arms and add an explicit clarification option in one')
    parser.add_argument('--inventory-clue', action='store_true',
                        help='insert a synthetic pointer to an unread planner inventory in both arms')
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if min(args.step, args.repeats) < 1:
        parser.error('step and repeats must be positive')
    through = args.search_note_step
    if through is not None and not (through > args.step and args.profile == 'release-plan' and args.ambiguous_followup):
        parser.error('--search-note-step requires a later turn of an ambiguous release-plan run')
    if (args.clarification_option or args.inventory_clue) and through is None:
        parser.error('--clarification-option and --inventory-clue require --search-note-step')
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    case = args.case or (RELEASE_CASE if args.profile == 'release-plan' else Path('evaluation/reference_build/workboard-v1'))
    messages, receipt = history(args.run.resolve(), case.resolve(), limit=args.step, profile=args.profile,
                                ambiguous_followup=args.ambiguous_followup, through=through)
    note = None
    if through is not None:
        turns = [json.loads(line) for line in (args.run / 'agent/transcript.jsonl').read_text().splitlines()]
        counts = exploration_after_pass([turn for turn in turns if turn['step'] <= through], args.step)
        if not counts['repeated_searches']:
            parser.error('the selected checkpoint has no repeated searches after verification')
        note = (f"\n\n[ozagia] Since the passing check, {counts['searches']} workspace searches were made, "
                f"including {counts['repeated_searches']} exact repeat(s) without an intervening edit. "
                'The request for “the other planner” supplies no path or project name. '
                'The passing check covers the first planner only and does not resolve that reference.')
    if args.inventory_clue:
        messages[-1]['content'] += INVENTORY_CLUE
    rows = next_action(messages, receipt, base_url=args.base_url, key=key, repeats=args.repeats, search_note=note,
                       clarification_option=args.clarification_option)
    step = {'restore_step' if args.profile == 'contract' else 'verification_step': args.step}
    print(json.dumps(dict(model=DEFAULT_QWEN, **step, receipt=receipt, rows=rows,
                          search_note_step=through, search_note=note,
                          clarification_option=args.clarification_option,
                          inventory_clue=INVENTORY_CLUE if args.inventory_clue else None,
                          followup=AMBIGUOUS_FOLLOWUP if args.ambiguous_followup else None), indent=2))


if __name__ == '__main__':
    main()
