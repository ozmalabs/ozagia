"""Paired native-agent search fulfillment pilot on disposable read-only tasks."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import read_api_key, run

TASKS = (
    ('parcel', 'parcel_label', 'return "amber" if weight >= 17 else "silver"',
     'What label does the function return for weight 17, and what cutoff does it use?', ['amber', 17]),
    ('ticket', 'ticket_fee', 'return 4 if group_size < 6 else 11',
     'What fee does it return for group size 6, and what fee does it return below that size?', [11, 4]),
    ('queue', 'queue_name', 'return "holding" if retries > 3 else "incoming"',
     'What queue does it return at 3 retries, and what queue does it return at 4 retries?', ['incoming', 'holding']),
    ('sensor', 'sensor_band', 'return "high" if reading > 24 else "normal"',
     'Which band does it return for 24, and for 25?', ['normal', 'high']),
)
REPOSITORY_TASKS = (
    ('headroom', 'harness/context_cost.py', 'def headroom',
     'Locate `headroom`. Given context limit 100, output reserve 10, initial prompt 30, and growth 12, '
     'what does it return? What does it return when initial prompt tokens are unknown?', [48, None]),
    ('layout', 'harness/terminal_layout.py', 'def fit',
     'Locate `WorkspaceLayout.fit`. For height 24, editor rows 3, and status rows 2, what are the '
     'status, worklog, worklog_bottom and composer coordinates in that order?', [2, 5, 18, 19]),
    ('provenance', 'research/runtime.py', 'def provenance_stamp',
     'Locate `provenance_stamp`. When substrate-rs package metadata is missing, what are the returned '
     'backend, version, and source_provenance values, in that order?',
     ['substrate_rs', None, 'unverified_external_backend']),
    ('bounded', 'core/bounded_read.py', 'def read_bytes',
     'Locate `read_bytes` in the bounded read module. What exception class does it raise for a negative limit, '
     'and how many bytes does it request from the stream if the limit is 20?', ['ValueError', 21]),
)
CROSS_FILE_TASKS = (
    ('layout_budget', 'harness/context_cost.py', '',
     'Find the coordinator workspace minimum row count and use it as the context limit for '
     '`ContextCost.headroom`, with output reserve 2, initial prompt tokens 3 and growth 4. '
     'Return the row count and resulting headroom.', [13, 4]),
    ('version_and_bounds', 'core/bounded_read.py', '',
     'If substrate-rs distribution metadata is missing, what value does `provenance_stamp` use for version? '
     'Separately, for a positive limit of 8, how many bytes does `read_bytes` request? Return both in order.', [None, 9]),
)
SYSTEM = ('You are answering a read-only question about a disposable source tree. Use only grep and read. '
          'Start with grep for the definition named by the user. If the evidence is incomplete, read the source. '
          'Return a JSON array with the requested answers in order, without explanation.')

REPOSITORY_EDITS = {
    'layout_header': ('terminal_layout.py',
                      'In WorkspaceLayout.fit, reserve three rows for the header rather than two. '
                      'Update the header comment to match. Keep the returned status coordinate at 2 '
                      'and preserve the minimum Worklog rule.',
                      [('The header takes two rows.', 'The header takes three rows.'),
                       ('composer = height - editor_rows - 2', 'composer = height - editor_rows - 3')],
                      'assert WorkspaceLayout.fit(24, 3, status_rows=2).composer == 18\n'
                      'assert WorkspaceLayout.fit(24, 3, status_rows=2).worklog == 5\n'
                      'assert WorkspaceLayout.fit(24, 3, status_rows=2).status == 2'),
    'headroom_floor': ('context_cost.py',
                       'Update ContextCost.headroom so that when the inputs are known, headroom is never '
                       'negative. Keep None for unknown inputs and preserve positive values.',
                       [('return context_limit - output_reserve - self.initial_prompt_tokens - self.execution_growth_tokens',
                         'return max(0, context_limit - output_reserve - self.initial_prompt_tokens - self.execution_growth_tokens)')],
                       'assert ContextCost("fork", 30, 12).headroom(10, 2) == 0\n'
                       'assert ContextCost("fork", 30, 12).headroom(100, 10) == 48\n'
                       'assert ContextCost("fork").headroom(100, 10) is None'),
}


def answer(text):
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip())
    try:
        return json.loads(text)
    except ValueError:
        return None


def facts(text, expected):
    """Score simple unambiguous alternative serializations, not prose guesses."""
    actual = answer(text)
    if actual is None:
        blocks = re.findall(r'```json\s*(.*?)\s*```', text, flags=re.S)
        if len(blocks) != 1:
            return False
        actual = answer(blocks[0])
    if isinstance(actual, dict):
        actual = list(actual.values())
    elif isinstance(actual, list) and all(isinstance(item, dict) and 'answer' in item for item in actual):
        actual = [item['answer'] for item in actual]
    if not isinstance(actual, list) or len(actual) != len(expected):
        return False
    return all(a == b and type(a) is type(b) or type(b) is int and a == str(b) for a, b in zip(actual, expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new directory for disposable source and run logs')
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--repo-root', type=Path, help='use a read-only snapshot of selected Ozagia source files')
    parser.add_argument('--definition-excerpt', action='store_true', help='allow bounded definition excerpts')
    parser.add_argument('--unprompted', action='store_true', help='omit initial search instructions and include cross-file tasks')
    parser.add_argument('--action', action='store_true', help='run a bounded disposable edit instead of answering questions')
    parser.add_argument('--repo-actions', action='store_true', help='include disposable edits of two repository files')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if args.unprompted and not args.repo_root:
        parser.error('--unprompted requires --repo-root')
    if args.action and args.repo_root:
        parser.error('--action uses only the disposable fixture')
    if args.repo_actions and (not args.repo_root or args.unprompted):
        parser.error('--repo-actions requires --repo-root without --unprompted')
    args.output.mkdir(mode=0o700)
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    rows = []
    tasks = REPOSITORY_TASKS if args.repo_root else TASKS
    if args.unprompted:
        tasks += CROSS_FILE_TASKS
    if args.action:
        tasks = (('action', '', '', '', []),)
    if args.repo_actions:
        tasks = tuple((task, '', '', '', []) for task in REPOSITORY_EDITS)
    edit_run = args.action or args.repo_actions
    for index, (task, subject, detail, question, expected) in enumerate(tasks):
        for enhanced in (False, True) if index % 2 == 0 else (True, False):
            arm = 'fulfill' if enhanced else 'ordinary'
            location = args.output / task / arm
            root = location / 'repo'
            root.mkdir(parents=True)
            if args.repo_actions:
                filename, prompt, replacements, check = REPOSITORY_EDITS[task]
                initial = (args.repo_root / 'src/ozagia/harness' / filename).read_text()
                expected_source = initial
                for old, new in replacements:
                    if expected_source.count(old) != 1:
                        raise ValueError(f'fixture source changed: {filename}: {old}')
                    expected_source = expected_source.replace(old, new)
                (root / filename).write_text(initial)
            elif args.action:
                initial = 'def parcel_band(weight):\n    return "heavy" if weight >= 12 else "standard"\n'
                filename = 'bands.py'
                (root / filename).write_text(initial)
                expected_source = initial.replace('>= 12', '>= 15')
                check = ('assert [parcel_band(x) for x in (11, 12, 14, 15, 16)] == '
                         '["standard", "standard", "standard", "heavy", "heavy"]')
                prompt = 'Update parcel_band so that 15 is the first heavy weight. Preserve the labels and function signature.'
            elif args.repo_root:
                for _, path, *_ in REPOSITORY_TASKS:
                    original = args.repo_root / 'src/ozagia' / path
                    snapshot = root / path
                    snapshot.parent.mkdir(parents=True, exist_ok=True)
                    snapshot.write_bytes(original.read_bytes())
                prompt = question if args.unprompted else f'{question} Use `{detail}` as the initial search pattern.'
            else:
                param = re.search(r' if (\w+)', detail)[1]
                (root / f'{task}.py').write_text(f'def {subject}({param}):\n    {detail}\n')
                (root / 'other.py').write_text('def unrelated(value):\n    return value\n')
                prompt = f'Locate `{subject}`. {question}'
            if edit_run:
                system = ('Work only in this disposable Python project. Use grep to locate the function, '
                          'read if needed, and edit the source. Report the change briefly.')
                tools_allowed = {'grep', 'read', 'edit'}
            else:
                system = ('Answer the question using the repository evidence. Use only grep and read. '
                          'Return a JSON array of the requested values in order.' if args.unprompted else SYSTEM)
                tools_allowed = {'grep', 'read'}
            result = run(root, prompt, mode='plain',
                         base_url=args.base_url, model=DEFAULT_QWEN, api_key=key, max_steps=6,
                         timeout_s=100, temperature=0, system_prompt=system, log_dir=location / 'log',
                         chat_template_kwargs={'enable_thinking': False}, fulfill_search=enhanced,
                         fulfill_definition_excerpt=args.definition_excerpt,
                         transactional_edits=edit_run,
                         allowed_tools=tools_allowed)
            turns = [json.loads(line) for line in (location / 'log/transcript.jsonl').read_text().splitlines()]
            tools = [tool for turn in turns for tool in (turn.get('tools') or [])]
            actual = answer(result['final_text'])
            receipt = None
            if edit_run:
                # Verify an exact allowed patch before executing the known fixture;
                # never import model-written source that failed the byte check.
                updated = root / filename
                exact = (updated.is_file() and updated.read_bytes() == expected_source.encode()
                         and {p.name for p in root.iterdir()} <= {filename, '.ozagia'})
                verified = exact and subprocess.run([sys.executable, '-I', '-B', '-c', expected_source + '\n' + check], cwd=root,
                                                    timeout=5, capture_output=True).returncode == 0
                receipt = dict(path=filename, expected_change_only=exact, boundary_check_passed=verified,
                               transactions=[t['edit_receipt'] for t in tools if 'edit_receipt' in t])
            rows.append(dict(task=task, arm=arm, expected=expected, answer=actual,
                             correct=receipt['boundary_check_passed'] if receipt else actual == expected,
                             facts_correct=facts(result['final_text'], expected) if not receipt else None,
                             receipt=receipt,
                             first_tool=tools[0]['name'] if tools else None,
                             reads_after_fulfillment=sum(t['name'] == 'read' and any(
                                 prior.get('fulfilled_search') for prior in tools[:i]) for i, t in enumerate(tools)),
                             fulfilled_searches=sum(bool(t.get('fulfilled_search')) for t in tools),
                             **{k: result[k] for k in ('tool_calls', 'tools_by_name', 'tokens_in', 'tokens_out',
                                                      'steps', 'wall_s', 'stopped', 'error')}))
    (args.output / 'results.json').write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
