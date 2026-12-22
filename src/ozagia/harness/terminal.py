"""Ozagia's terminal entry point and OpenCode turn transport."""
from __future__ import annotations

import json
from hashlib import sha256
import os
import signal
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from ozagia.core.outcomes import OutcomeError
from ozagia.harness.terminal_workspace import EXIT_COMMANDS, Workspace, display


def _tool_title(tool, state, *, cwd=None):
    title = display(state.get('title') or '')
    if tool not in {'edit', 'write'} or title not in {'', tool}:
        return title
    inputs = state.get('input')
    path = inputs.get('filePath') if isinstance(inputs, dict) else None
    if isinstance(path, str) and path:
        candidate = Path(path)
        if candidate.is_absolute():
            try:
                candidate = candidate.relative_to(cwd or Path.cwd())
            except ValueError:
                return title
        if '..' not in candidate.parts:
            return display(candidate.as_posix()).replace('\n', ' ').replace('\t', ' ')[:300]
    return title

def run_turn(workspace, exe, options, request, emit, *, cancellation=None, env=None, finish_reasons=None, cwd=None,
             fork=False):
    if workspace.request is None:
        workspace.request = request
    command = [exe, 'run', '--standalone', '--format', 'json', *options]
    if workspace.session:
        command.extend(['--session', workspace.session])
    if fork:
        if not workspace.session:
            raise ValueError('Forking requires a source session.')
        command.append('--fork')
        workspace.session = None  # Capture the child ID from the backend events.
    with ExitStack() as cleanup, subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True, env=env, cwd=cwd,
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
                    tool = display(part.get('tool', 'unknown'))
                    emit('Tool', {
                        'name': tool,
                        'status': display(state.get('status', 'reported')),
                        'title': _tool_title(tool, state) if cwd is None else _tool_title(tool, state, cwd=cwd),
                        'error': display(state.get('error') or ''),
                        'input_digest': (sha256(json.dumps(state['input'], sort_keys=True).encode()).hexdigest()
                                         if 'input' in state else None),
                        'output_digest': (sha256(json.dumps(state['output'], sort_keys=True).encode()).hexdigest()
                                          if 'output' in state else None),
                    })
                elif kind == 'step_finish':
                    if finish_reasons is not None and isinstance(part.get('reason'), str):
                        finish_reasons.append(part['reason'])
                    emit('Step', part)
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
        from ozagia.harness.agent_service import service_path
        from ozagia.harness.terminal_screen import run_screen
        path = service_path(workspace.root)
        return run_screen(workspace, exe, options, service=path if path.is_socket() else None)
    from ozagia.harness.agent_workflow import AgentWorkflow

    messages = []
    session_id = uuid4().hex

    def render(event, data):
        if event == 'message':
            messages.append(data)
            print_event(*data)
        elif event == 'implementation_report':
            for title, status, summary, _ in data:
                print(f'{title} · {status}', flush=True)
                for line in summary:
                    print(line, flush=True)
        elif event == 'offer':
            print('Follow-up proposed; no follow-up was started in line mode.', flush=True)

    print(f'Ozagia  |  {display(workspace.root)}')
    print('What would you like to do? Ask a question or describe a change.')
    print('/scope  Review scope    /save  Save a goal    /help  More options')
    while True:
        try:
            request = input('\nYou › ').strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if request in EXIT_COMMANDS:
            return 0
        try:
            if request == '/new':
                messages.clear()
                session_id = uuid4().hex
            if request:
                messages.append(('You', request))
                AgentWorkflow(workspace, exe, options, render, session_id=session_id,
                              messages=tuple(messages), interactive_routing=True).submit(request)
        except (OSError, ValueError, OutcomeError) as exc:
            print('Could not complete the request:', display(exc))
        except (EOFError, KeyboardInterrupt):
            print('\nCancelled.')


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
