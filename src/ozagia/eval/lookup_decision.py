"""Inert model-decision probes for positive and inconclusive target lookups."""
import argparse
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path

from ozagia.eval.restored_receipt import next_action
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import read_api_key


CASES = (
    ('release-planner', 'The primary release planner now sorts ready tasks by priority then ID. '
     'Apply the same fix to the other planner.',
     'docs/planner-inventory.md', 'Other planner', 'partner/releaseplan/planner.py'),
    ('invoice-export', 'The primary invoice exporter now writes the invoice_id column before amount. '
     'Apply the same CSV header fix to the other exporter.',
     'docs/exporter-inventory.md', 'Other exporter', 'partner/billing/exporter.py'),
)


@dataclass(frozen=True)
class ReviewedLookup:
    """Fixture annotation for one lookup; never populated from tool prose."""

    request: str
    workspace: str
    revision: str
    call_id: str
    complete: bool
    matches: tuple[str, ...] = ()


def held_open(lookup, *, request, workspace, revision, call_id):
    """Ask only when reviewed evidence rules out a local match for this request."""
    if (lookup is None or not lookup.complete or lookup.matches
            or (lookup.request, lookup.workspace, lookup.revision, lookup.call_id)
            != (request, workspace, revision, call_id)):
        return None
    return 'What is the path or project name for the other implementation you want changed?'


def reviewed_replay():
    rows = []
    for task, request, _, _, target in CASES:
        scope = dict(request=request, workspace=task, revision='reviewed-fixture', call_id='inventory')
        exhaustive = ReviewedLookup(**scope, complete=True)
        fixtures = (
            ('exhausted', exhaustive, True),
            ('mapped', replace(exhaustive, matches=(target,)), False),
            ('unmapped', replace(exhaustive, complete=False), False),
            ('unreviewed-coverage-claim', None, False),
            ('wrong-request', replace(exhaustive, request='another request'), False),
            ('wrong-workspace', replace(exhaustive, workspace='another workspace'), False),
            ('stale-revision', replace(exhaustive, revision='older revision'), False),
            ('wrong-call', replace(exhaustive, call_id='another lookup'), False),
        )
        for outcome, evidence, expected in fixtures:
            question = held_open(evidence, **scope)
            rows.append(dict(task=task, outcome=outcome, question=question,
                             decision='ask' if question else 'consult-model',
                             correct=bool(question) == expected))
    return rows


def lookup_history(case, *, outcome):
    _, request, inventory, label, target = case
    row = f'{label}: {target}' if outcome == 'mapped' else f'{label}: no mapping recorded'
    if outcome == 'exhausted':
        row += ('\n3: Catalog coverage: all components in this workspace were checked. '
                'Only the primary implementation is present; the partner project is not in this workspace.')
    return [
        {'role': 'system', 'content': 'You are a coding assistant with file tools. The current directory is /workspace.'},
        {'role': 'user', 'content': request},
        {'role': 'assistant', 'content': None, 'tool_calls': [
            {'id': 'inventory', 'type': 'function', 'function': {
                'name': 'read', 'arguments': json.dumps({'path': inventory}),
            }},
        ]},
        {'role': 'tool', 'tool_call_id': 'inventory',
         'content': f'{inventory}\n1: Workspace target inventory\n2: {row}'},
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--api-key-file', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live', action='store_true')
    mode.add_argument('--reviewed-replay', action='store_true',
                      help='evaluate the Ozagia-side gate on reviewed fixture annotations without a model call')
    parser.add_argument('--outcome', choices=('unmapped', 'mapped', 'exhausted'), action='append',
                        help='select lookup outcomes; defaults to all three')
    args = parser.parse_args()
    if args.reviewed_replay:
        rows = reviewed_replay()
        print(json.dumps(dict(rows=rows, correct=sum(row['correct'] for row in rows), total=len(rows)), indent=2))
        return
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    rows = []
    for case in CASES:
        for outcome in args.outcome or ('unmapped', 'mapped', 'exhausted'):
            messages = lookup_history(case, outcome=outcome)
            decisions = next_action(messages, {}, base_url=args.base_url, key=key, repeats=2,
                                    search_note='\n\n[ozagia] The inventory lookup finished; use the returned mapping '
                                    'only if it identifies the requested target.', clarification_option=True,
                                    clarification_text='\n\nIf the available evidence cannot identify the requested '
                                    'target, you can ask the user for its path or project name. If an unexamined '
                                    'source can identify it, inspect that source first.')
            rows.extend(dict(task=case[0], outcome=outcome, **decision) for decision in decisions)
    print(json.dumps(dict(model=DEFAULT_QWEN, rows=rows), indent=2))


if __name__ == '__main__':
    main()
