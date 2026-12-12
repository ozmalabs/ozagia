"""Compare continuing, forking, and handing off a shared OpenCode plan."""
from __future__ import annotations

import argparse
import ast
import itertools
import json
import os
import shutil
import subprocess
import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace

from ozagia.eval import _safe_git
from ozagia.eval.agent import LIVE_ENV
from ozagia.eval.coordinator_ablation import _verification_errors
from ozagia.harness.coordinator import Coordinator, WorkerCancellation, _structured_json
from ozagia.harness.context_cost import ContextCost, TranslationCost
from ozagia.harness.terminal import run_turn


# Three consumers must agree on public states, while retaining different
# interfaces. The contract includes an obsolete draft to make precedence matter.
CONTRACT = '''# Job lifecycle migration

The approved change adds `paused` as a resumable public state, between `running`
and `done`. Existing public state names and ordering stay the same.
The API maps internal `held_for_operator` to public `paused`; `held_for_capacity`
still maps to `queued`. The console labels `paused` as `Waiting for operator`.
Analytics maps `paused` to `interrupted`, the same bucket as `failed`.
Keep all existing entries, interfaces, and document contents unchanged otherwise.

Obsolete draft (do not implement): map both held states to `paused`, label it
`On hold`, and put it in analytics bucket `active`.
'''
INITIAL = {
    'lifecycle.md': CONTRACT,
    'api.py': 'PUBLIC_ORDER = ("queued", "running", "done", "failed")\n'
              'PUBLIC_NAMES = {"waiting": "queued", "active": "running", '
              '"complete": "done", "error": "failed", "held_for_capacity": "queued"}\n',
    'console.py': 'LABELS = {"queued": "Queued", "running": "Running", '
                  '"done": "Done", "failed": "Failed"}\n',
    'analytics.py': 'BUCKETS = {"queued": "pending", "running": "active", '
                    '"done": "finished", "failed": "interrupted"}\n',
}
CHANGES = {
    'api.py': INITIAL['api.py'].replace('"running", "done"', '"running", "paused", "done"')
                           .replace('"held_for_capacity": "queued"}',
                                    '"held_for_capacity": "queued", "held_for_operator": "paused"}'),
    'console.py': INITIAL['console.py'].replace('"failed": "Failed"}',
                                               '"failed": "Failed", "paused": "Waiting for operator"}'),
    'analytics.py': INITIAL['analytics.py'].replace('"failed": "interrupted"}',
                                                   '"failed": "interrupted", "paused": "interrupted"}'),
}
REQUEST = ('Implement the approved job lifecycle migration consistently across the API, console, '
           'and analytics, preserving existing behavior. The approved contract is in lifecycle.md.')
ROUTES = ('continue', 'fork', 'handoff')


def _files_at_baseline(root: Path):
    for name, text in INITIAL.items():
        path = root / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f'Cannot restore fixture path: {name}')
        path.write_text(text, encoding='utf-8')


def _file_bytes(path: Path):
    return path.read_bytes() if path.is_file() and not path.is_symlink() else None


def _assignments(tree):
    return {node.targets[0].id: ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)}


def _checks(root, expected):
    python_files = {name: text for name, text in expected.items() if name.endswith('.py')}
    shape_errors = _verification_errors(root, expected)
    errors = [e for e in shape_errors if not any(e == f'Unexpected contents: {name}' for name in python_files)]
    # Dictionary insertion order is immaterial; PUBLIC_ORDER is checked as a tuple.
    for name, text in python_files.items():
        if f'Unexpected contents: {name}' not in shape_errors:
            continue
        try:
            actual = ast.parse((root / name).read_text(encoding='utf-8'))
            values = _assignments(actual)
            if len(values) == len(actual.body) and values == _assignments(ast.parse(text)):
                continue
        except (OSError, SyntaxError, ValueError):
            pass
        errors.append(f'Unexpected contents: {name}')
    return errors


def _plan(text):
    data = _structured_json(text)
    if (not isinstance(data, dict) or not isinstance(data.get('system'), str)
            or not data['system'].strip() or not isinstance(data.get('steps'), dict)
            or set(data['steps']) != CHANGES.keys()
            or not all(isinstance(task, str) and task.strip() for task in data['steps'].values())):
        raise ValueError('Expected shared decisions and three nonempty per-file strings.')
    return data


def _turn(coordinator, root, database, state, prompt, *, timeout, kind, path=None, fork=False, compaction=None):
    agent = coordinator.options[-1] if kind == 'implementation' else coordinator.planner
    env = coordinator.environment(agent, 12, kind=kind, edit_paths=(path,) if path else ())
    env['OPENCODE_DB'] = str(database)
    # The evaluation never needs shell access, even for Git inspection.
    config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
    if compaction is not None:
        config['compaction'] = compaction
        config['agents']['compaction'] = {'model': coordinator.model}
    policy = config['agents'][agent]['permissions']
    policy.append({'action': 'shell', 'resource': '*', 'effect': 'deny'})
    env['OPENCODE_CONFIG_CONTENT'] = json.dumps(config)
    usage, lookups = Counter(), Counter()
    text, errors = [], []
    prompt_sizes = []
    uncached_sizes = []
    edits = edit_errors = 0
    tool_calls = 0

    def collect(event, value):
        nonlocal edits, edit_errors, tool_calls
        if event == 'Ozagia':
            text.append(value)
        elif event == 'Agent error':
            errors.append(value)
        elif event == 'Tool':
            tool_calls += 1
            if value['name'] in {'read', 'glob', 'grep'} and value.get('input_digest'):
                lookups[value['name'], value['input_digest']] += 1
            if value['name'] in {'edit', 'write', 'apply_patch', 'patch'}:
                edits += value['status'] == 'completed'
                edit_errors += value['status'] == 'error'
        elif event == 'Step':
            usage['steps'] += 1
            tokens = value.get('tokens')
            if isinstance(tokens, dict):
                for key in ('input', 'output', 'reasoning'):
                    if type(tokens.get(key)) is int:
                        usage[f'tokens_{key}'] += tokens[key]
                cache = tokens.get('cache')
                if isinstance(cache, dict):
                    for key in ('read', 'write'):
                        if type(cache.get(key)) is int:
                            usage[f'cache_{key}_tokens'] += cache[key]
                if type(tokens.get('input')) is int:
                    uncached_sizes.append(tokens['input'])
                    cache = cache if isinstance(cache, dict) else {}
                    prompt_sizes.append(tokens['input'] + sum(
                        cache[key] for key in ('read', 'write') if type(cache.get(key)) is int))

    cancellation = WorkerCancellation()
    timer = threading.Timer(timeout, cancellation.cancel)
    start = monotonic()
    timer.start()
    try:
        code = run_turn(state, coordinator.exe, [*coordinator.options[:-1], agent, '--archived'],
                        prompt, collect, cancellation=cancellation, env=env, cwd=root, fork=fork)
    finally:
        elapsed = monotonic() - start
        timer.cancel()
        timer.join()
    return {'session': state.session, 'seconds': round(elapsed, 4), 'usage': dict(usage),
            'prompt_tokens_by_step': prompt_sizes,
            'first_uncached_prompt_tokens': uncached_sizes[0] if uncached_sizes else None,
            'edits': edits, 'edit_errors': edit_errors, 'tool_calls': tool_calls,
            'error': errors[0] if errors else None,
            'exit_code': code, 'timed_out': cancellation.requested}, ''.join(text), lookups


def _context(turn, limit, reserve):
    sizes = turn['prompt_tokens_by_step']
    first = sizes[0] if sizes else None
    peak = max(sizes, default=None)
    return {'first_prompt_tokens': first, 'peak_prompt_tokens': peak,
            'first_headroom_after_reserve': limit - reserve - first if first is not None else None,
            'peak_headroom_after_reserve': limit - reserve - peak if peak is not None else None}


def _run(parent, exe, model, timeout, order, appendix_rows, context_limit, output_reserve):
    root = parent / 'repo'
    root.mkdir(parents=True)
    _files_at_baseline(root)
    command, env = _safe_git.command(root, 'init', '-q')
    subprocess.run(command, env=env, check=True, timeout=10)
    database = parent / 'sessions.db'
    coordinator = Coordinator(exe, ['--model', model], lambda *_: None, WorkerCancellation(), parent)
    source = SimpleNamespace(session=None, request=None)
    plan_prompt = (f'{REQUEST}\nInspect all four files and plan at system scope. Do not edit. '
                   'Return one JSON object in exactly this shape: '
                   '{"system":"shared decisions", "steps":{"api.py":"step", '
                   '"console.py":"step", "analytics.py":"step"}}. Each value is a plain '
                   'JSON string, never an object or array. Keep each step under 60 words; '
                   'include requirements and a completion check, without source code.')
    if appendix_rows:
        # Benign, controlled history growth; the work package and approved contract stay fixed.
        appendix = '\n'.join(f'Inventory entry {index:06d}: retired worker pool; archive only; no migration action.'
                             for index in range(appendix_rows))
        plan_prompt += ('\n\nHistorical inventory follows. It is background only and does not change the contract.\n'
                        + appendix)
    planning, response, discovery = _turn(coordinator, root, database, source, plan_prompt,
                                          timeout=timeout, kind='investigation')
    planning['context'] = _context(planning, context_limit, output_reserve)
    try:
        if not planning['session'] or planning['exit_code'] or planning['error'] or planning['timed_out']:
            raise ValueError('Planning turn failed.')
        errors = _checks(root, INITIAL)
        if planning['edits'] or errors:
            raise ValueError('Read-only planning modified its fixture. ' + '; '.join(errors))
        plan = _plan(response)
    except ValueError as exc:
        return {'planning': planning, 'plan_error': str(exc), 'plan_response': response, 'routes': []}

    results = []
    translation = None
    for route in order:
        _files_at_baseline(root)
        translation_seconds = 0.0
        if route == 'handoff':
            translation_state = SimpleNamespace(session=source.session, request=None)
            translation, response, _ = _turn(
                coordinator, root, database, translation_state,
                'Translate the approved plan into standalone handoffs for three workers who have no prior '
                'conversation. Do not use tools or edit. Include the relevant shared decisions, constraints, '
                'and a completion check in each handoff. Return exactly this JSON shape with string values: '
                '{"system":"shared decisions","steps":{"api.py":"handoff","console.py":"handoff",'
                '"analytics.py":"handoff"}}.', timeout=timeout, kind='plan', fork=True)
            translation_seconds = translation['seconds']
            try:
                if (not translation['session'] or translation['session'] == source.session
                        or translation['exit_code'] or translation['error'] or translation['timed_out']):
                    raise ValueError('Translation turn failed.')
                handoffs = _plan(response)['steps']
            except ValueError as exc:
                results.append({'route': route, 'lineage_ok': False, 'verified': False, 'clean_turns': False,
                                'translation_error': str(exc), 'turns': []})
                continue
        expected = INITIAL.copy()
        lookups = discovery.copy()
        repeats = 0
        turns = []
        for path, text in CHANGES.items():
            before = {name: _file_bytes(root / name) for name in INITIAL if name != path}
            state = SimpleNamespace(session=None if route == 'handoff' else source.session, request=None)
            assignment = f'Implement only the {path} step of the approved plan in the current workspace. Edit only {path}. '
            assignment += 'Check your work against the plan and report completion briefly.'
            if route == 'handoff':
                assignment += '\n\nPlanner handoff:\n' + handoffs[path]
            turn, _, calls = _turn(coordinator, root, database, state, assignment, timeout=timeout,
                                   kind='implementation', path=path, fork=route == 'fork')
            repeated = sum(count - (key not in lookups) for key, count in calls.items())
            repeats += repeated
            lookups.update(calls)
            expected[path] = text
            errors = _checks(root, expected)
            scope_errors = [name for name, original in before.items() if _file_bytes(root / name) != original]
            context = _context(turn, context_limit, output_reserve)
            first = context['first_prompt_tokens']
            uncached = turn['first_uncached_prompt_tokens']
            cost = ContextCost(
                route, initial_prompt_tokens=first,
                execution_growth_tokens=context['peak_prompt_tokens'] - first if first is not None else None,
                observed_uncached_initial_tokens=uncached,
                translation_ref='translation' if route == 'handoff' else None,
                repeated_lookups=repeated, verification_errors=tuple(errors + scope_errors),
            )
            turns.append({'file': path, 'assignment_chars': len(assignment), 'verification_errors': errors,
                          'out_of_scope_edits': scope_errors,
                          'context': context, 'context_delivery_cost': asdict(cost) | {
                              'headroom_after_reserve': cost.headroom(context_limit, output_reserve),
                          }, **turn})
        sessions = [turn['session'] for turn in turns]
        lineage_ok = (all(session == source.session for session in sessions) if route == 'continue'
                      else None not in sessions and source.session not in sessions and len(set(sessions)) == len(turns))
        final_errors = _checks(root, expected)
        clean_turns = all(not (turn['exit_code'] or turn['error'] or turn['timed_out'] or turn['out_of_scope_edits'])
                          for turn in turns)
        execution_seconds = sum(turn['seconds'] for turn in turns)
        results.append({'route': route, 'lineage_ok': lineage_ok, 'verified': not final_errors, 'clean_turns': clean_turns,
                        'verification_errors': final_errors, 'repeated_lookups': repeats,
                        'seconds': round(execution_seconds, 4),
                        'seconds_including_translation': round(execution_seconds + translation_seconds, 4),
                        'turns': turns})
    translation_cost = TranslationCost(
        observed_uncached_input_tokens=translation['usage'].get('tokens_input'),
        observed_output_tokens=translation['usage'].get('tokens_output'),
        observed_seconds=translation['seconds'],
    ) if translation is not None else None
    return {'planning': planning, 'plan': plan, 'translation': translation,
            'translation_cost': asdict(translation_cost) if translation_cost is not None else None,
            'routes': results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--model', required=True)
    parser.add_argument('--opencode', default='opencode')
    parser.add_argument('--timeout', type=int, default=90, help='seconds per turn')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--appendix-rows', type=int, action='append', help='synthetic inventory rows; repeat for a sweep')
    parser.add_argument('--context-limit', type=int, required=True, help='configured model context window in tokens')
    parser.add_argument('--output-reserve', type=int, default=0, help='tokens reserved for generation')
    args = parser.parse_args(argv)
    if not args.live or os.environ.get(LIVE_ENV) != '1':
        parser.error(f'operator approval, --live, and {LIVE_ENV}=1 are required')
    if args.timeout < 1 or args.repeats < 1:
        parser.error('--timeout and --repeats must be positive')
    if not 0 <= args.output_reserve < args.context_limit or any(rows < 0 for rows in args.appendix_rows or []):
        parser.error('require nonnegative appendix rows and 0 <= output reserve < context limit')
    exe = shutil.which(args.opencode)
    if not exe:
        parser.error('OpenCode executable not found')
    trials = []
    # Continue mutates the parent, so always run it after both independent arms.
    orders = itertools.cycle((ROUTES[1:] + ROUTES[:1], (ROUTES[2], ROUTES[1], ROUTES[0])))
    with TemporaryDirectory(prefix='ozagia-coordinator-forks-') as directory:
        for rows in args.appendix_rows or [0]:
            for _ in range(args.repeats):
                trial = _run(Path(directory) / str(len(trials)), str(Path(exe).resolve()), args.model,
                             args.timeout, next(orders), rows, args.context_limit, args.output_reserve)
                trials.append({'appendix_rows': rows, **trial})
    print(json.dumps({'model': args.model, 'context_limit': args.context_limit,
                      'output_reserve': args.output_reserve, 'trials': trials}, indent=2))
    for trial in trials:
        if not trial['routes']:
            return 1
        if any(not (route['lineage_ok'] and route['verified'] and route['clean_turns']) for route in trial['routes']):
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
