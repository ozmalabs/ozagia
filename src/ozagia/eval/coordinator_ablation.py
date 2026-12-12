"""Compare direct editing and model planning on matched synthetic UI tasks."""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import threading
from collections import Counter
from contextlib import chdir
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from ozagia.core.outcomes import OutcomeError, OutcomeStore
from ozagia.eval import _safe_git
from ozagia.eval.agent import LIVE_ENV
from ozagia.harness import coordinator
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness.terminal_workspace import Workspace


@dataclass(frozen=True)
class Case:
    name: str
    request: str
    changes: dict[str, str]


HEADER = "header.py"
COMPACT = "compact.py"
INITIAL = {HEADER: 'LOGO = "Ozma"\nSTATUS = "Ready"\n', COMPACT: 'LOGO = "O"\n'}
CASES = (
    Case("header-logo", 'Change the terminal header logo to "Ozma Labs".',
         {HEADER: 'LOGO = "Ozma Labs"\nSTATUS = "Ready"\n'}),
    Case("compact-icon", 'Replace only the compact terminal icon with "OL"; keep the standard header unchanged.',
         {COMPACT: 'LOGO = "OL"\n'}),
    Case("both-logos", 'Update the terminal logos: use "Ozma Labs" in the header and "OL" in compact mode.',
         {HEADER: 'LOGO = "Ozma Labs"\nSTATUS = "Ready"\n', COMPACT: 'LOGO = "OL"\n'}),
)


def _verification_errors(root: Path, expected: dict[str, str]) -> list[str]:
    # Compare syntax without importing or running model-edited files.
    found = {path.name for path in root.iterdir()} - {'.git'}
    # The OpenCode goal plugin initializes this state even on a text-only turn.
    runtime = root / '.opencode'
    goals = runtime / 'goals'
    if runtime.is_dir() and not runtime.is_symlink() and goals.is_dir() and not goals.is_symlink():
        if {path.name for path in runtime.iterdir()} == {'goals'}:
            found.remove('.opencode')
    errors = [f'Unexpected path: {name}' for name in sorted(found - expected.keys())]
    for name, text in expected.items():
        path = root / name
        if not path.is_file() or path.is_symlink():
            errors.append(f'Expected a regular file: {name}')
            continue
        try:
            actual = path.read_text(encoding='utf-8')
            matches = (ast.dump(ast.parse(actual)) == ast.dump(ast.parse(text))
                       if path.suffix == '.py' else actual == text)
        except (OSError, UnicodeError, SyntaxError, ValueError):
            errors.append(f'Could not read or parse: {name}')
        else:
            if not matches:
                errors.append(f'Unexpected contents: {name}')
    return errors


def _offline_turn(case, root, expected, options, emit):
    """Exercise control flow with repeatable tool and step events, no model."""
    if options[-1].endswith('-plan'):
        emit('Step', '')
        emit('Ozagia', json.dumps(coordinator.Plan.local_edit(case.request).payload()))
        return 0
    for name, text in expected.items():
        if text == INITIAL[name]:
            continue
        for tool in ('read', 'edit'):
            emit('Tool', {'name': tool, 'status': 'completed', 'title': name, 'input_digest': name})
        (root / name).write_text(text, encoding='utf-8')
    emit('Step', '')
    emit('Ozagia', 'Updated the requested terminal logo values.')
    return 0


def _trial(parent, case, route, exe, model, timeout):
    root = parent / 'repo'
    root.mkdir(parents=True)
    for name, text in INITIAL.items():
        (root / name).write_text(text, encoding='utf-8')
    for args in (('init', '-q'), ('add', '.'), ('-c', 'user.name=Fixture', '-c',
                 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture')):
        command, env = _safe_git.command(root, *args)
        subprocess.run(command, env=env, check=True, timeout=10)

    workspace = Workspace(root)
    workspace.store = OutcomeStore(root, state_dir=parent / 'state', actor='coordinator-ablation')
    expected = INITIAL | case.changes
    calls, steps, lookups = Counter(), Counter(), Counter()
    usage = Counter()
    statuses = []
    needs_input = follow_up = False
    error = None
    cancellation = coordinator.WorkerCancellation()
    run_turn = coordinator.run_turn

    def observe(state, backend, options, prompt, emit, **kwargs):
        agent = options[-1]
        role = 'planner' if agent.endswith('-plan') else 'reviewer' if agent.endswith('-budget-review') else 'worker'
        calls[role] += 1

        def collect(kind, value):
            if kind == 'Step':
                steps[role] += 1
                if isinstance(value, dict):
                    tokens = value.get('tokens')
                    if isinstance(tokens, dict):
                        for key in ('input', 'output'):
                            if type(tokens.get(key)) is int:
                                usage[f'tokens_{key}'] += tokens[key]
                    if type(value.get('cost')) in (int, float):
                        usage['reported_cost_usd'] += value['cost']
            if kind == 'Tool' and value['name'] in {'read', 'glob', 'grep'} and value.get('input_digest'):
                lookups[value['name'], value['input_digest']] += 1
            emit(kind, value)

        if exe is None:
            return _offline_turn(case, root, expected, options, collect)
        return run_turn(state, backend, options, prompt, collect, **kwargs)

    def record(kind, data):
        nonlocal needs_input, follow_up
        if kind == 'message' and data[1].startswith('Needs a scope decision:'):
            needs_input = True
        if kind == 'implementation_report':
            statuses.extend(status for _, status, _, _ in data)
        if kind == 'offer':
            follow_up = True

    # The matched cases require one edit worker. A follow-up is recorded but not run.
    request = ('/coordinate ' if route == 'planned' else '') + case.request
    workflow = AgentWorkflow(workspace, exe, ['--model', model] if model else [], record,
                             cancellation=cancellation)
    timer = threading.Timer(timeout, cancellation.cancel)
    with chdir(root), patch.object(coordinator, 'run_turn', observe):
        started = monotonic()
        timer.start()
        try:
            workflow.submit(request)
        except (OSError, OutcomeError, ValueError) as exc:
            error = str(exc)
        finally:
            elapsed = monotonic() - started
            timer.cancel()
            timer.join()
    verification_errors = _verification_errors(root, expected)
    return {'case': case.name, 'route': route, 'model': model,
            'verified': not verification_errors, 'verification_errors': verification_errors,
            'worker_statuses': statuses,
            'elapsed_seconds': round(elapsed, 4), 'turns': dict(calls), 'step_events': dict(steps),
            'reported_usage': dict(usage),
            'repeated_lookups': sum(count - 1 for count in lookups.values()),
            'needs_scope_decision': needs_input, 'follow_up_offered': follow_up,
            'timed_out': cancellation.requested, 'error': error}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='use a configured OpenCode provider')
    parser.add_argument('--model', action='append', help='provider/model; repeat to compare local and hosted models')
    parser.add_argument('--opencode', default='opencode', help='OpenCode executable for live trials')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--timeout', type=int, default=120, help='seconds per trial')
    args = parser.parse_args(argv)
    if args.repeats < 1 or args.timeout < 1:
        parser.error('--repeats and --timeout must be positive')
    exe = None
    if args.live:
        if os.environ.get(LIVE_ENV) != '1' or not args.model:
            parser.error(f'live trials require {LIVE_ENV}=1, user approval, and at least one explicit --model')
        executable = shutil.which(args.opencode)
        if not executable:
            parser.error('OpenCode executable not found')
        exe = str(Path(executable).resolve())
    elif args.model:
        parser.error('--model requires --live')
    trials = []
    with TemporaryDirectory(prefix='ozagia-coordinator-ablation-') as directory:
        for model in args.model or [None]:
            for repeat in range(args.repeats):
                for index, case in enumerate(CASES):
                    routes = ('direct', 'planned') if (repeat + index) % 2 == 0 else ('planned', 'direct')
                    for route in routes:
                        trial = _trial(Path(directory) / str(len(trials)), case, route, exe, model, args.timeout)
                        trials.append({'repeat': repeat + 1, **trial})
    print(json.dumps({'mode': 'live' if exe else 'simulated', 'trials': trials}, indent=2))
    if exe is None:
        expected_turns = {'direct': {'worker': 1}, 'planned': {'planner': 1, 'worker': 1}}
        if any(trial['turns'] != expected_turns[trial['route']] for trial in trials):
            return 1
    return 0 if all(trial['verified'] and not trial['timed_out'] and not trial['error'] for trial in trials) else 1


if __name__ == '__main__':
    raise SystemExit(main())
