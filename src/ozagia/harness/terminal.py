"""Ozagia's terminal entry point and OpenCode turn transport."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from ozagia.core.outcomes import OutcomeError
from ozagia.harness.terminal_workspace import Workspace, display


def run_turn(workspace, exe, options, request, emit, *, cancellation=None, env=None):
    if workspace.request is None:
        workspace.request = request
    command = [exe, 'run', '--standalone', '--format', 'json', *options]
    if workspace.session:
        command.extend(['--session', workspace.session])
    with ExitStack() as cleanup, subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True, env=env,
                          text=True, encoding='utf-8', errors='replace') as proc:
        def stop():
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=0.4)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

        if cancellation is not None:
            cancellation.bind(stop)
            cleanup.callback(cancellation.unbind, stop)
        assert proc.stdin and proc.stdout
        try:
            proc.stdin.write(request)
            proc.stdin.close()
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    if line.strip():
                        emit('Backend', display(line.rstrip()))
                    continue
                if not isinstance(event, dict):
                    continue
                session = event.get('sessionID')
                if not workspace.session and isinstance(session, str) and session.startswith('ses_'):
                    workspace.session = session
                part = event.get('part')
                if not isinstance(part, dict):
                    part = {}
                kind = event.get('type')
                if kind == 'text':
                    emit('Ozagia', display(part.get('text', '')))
                elif kind == 'tool_use':
                    state = part.get('state')
                    state = state if isinstance(state, dict) else {}
                    emit('Tool', {
                        'name': display(part.get('tool', 'unknown')),
                        'status': display(state.get('status', 'reported')),
                        'title': display(state.get('title') or ''),
                        'error': display(state.get('error') or ''),
                    })
                elif kind == 'step_finish':
                    emit('Step', '')
                elif kind == 'error':
                    emit('Agent error', display(event.get('error')))
        except KeyboardInterrupt:
            stop()
            emit('Status', 'Request interrupted.')
        except BrokenPipeError:
            pass
        code = proc.wait()
        if code and not (cancellation is not None and cancellation.requested):
            emit('Status', 'The request did not finish. You can try again or start a new conversation.')
        return code


def print_event(kind, value):
    if kind == 'Ozagia':
        print(value, flush=True)
    elif kind == 'Tool':
        print('Tool:', value['name'], flush=True)
    elif kind != 'Step':
        print(f'{kind}: {value}', flush=True)


def main(argv: list[str]) -> int:
    exe, *options = argv
    workspace = Workspace(Path.cwd())
    if sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get('TERM') not in {None, 'dumb'}:
        from ozagia.harness.terminal_screen import run_screen
        return run_screen(workspace, exe, options)
    print(f'Ozagia  |  {display(workspace.root)}')
    print('What would you like to do? Ask a question or describe a change.')
    print('/scope  Review scope    /save  Save a goal    /help  More options')
    while True:
        try:
            request = input('\nYou › ').strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if request == '/quit':
            return 0
        try:
            if request.startswith('/'):
                command, _, argument = request.partition(' ')
                workspace.command(command, argument.strip())
            elif request:
                print('Working…', flush=True)
                run_turn(workspace, exe, options, request, print_event)
        except (OSError, ValueError, OutcomeError) as exc:
            print('Could not complete the request:', display(exc))
        except (EOFError, KeyboardInterrupt):
            print('\nCancelled.')


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
