import os
import fcntl
import pty
import select
import stat
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

import pytest

from ozagia.harness.agent_service import call, service_path

def test_staged_plan_confirmation_persists_between_service_turns(tmp_path, monkeypatch):
    from ozagia.harness import agent_service as module

    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    seen = []
    pending = {'request': 'migrate to rust', 'plan': {'goal': 'Migrate to Rust'}}

    class Workflow:
        def __init__(self, workspace, _exe, _options, emit, *, cancellation, **_kwargs):
            self.workspace, self.emit = workspace, emit

        def submit(self, request, **_kwargs):
            seen.append((request, self.workspace.pending_plan))
            if request == 'migrate to rust':
                self.workspace.pending_plan = pending
                self.emit('message', ('Coordinator', 'Are you sure?'))
            else:
                self.workspace.pending_plan = None
                self.emit('message', ('Coordinator', 'Running the full chain.'))

    monkeypatch.setattr(module, 'AgentWorkflow', Workflow)
    service = module.AgentService(tmp_path, 'fixture', [])

    def send(op, **kwargs):
        return service.handle(dict(op=op, protocol=module.PROTOCOL, **kwargs))

    session = send('submit', request='migrate to rust')['session']
    service.thread.join(5)
    assert send('session', session=session)['pending_plan'] == pending
    send('submit', session=session, request='yes')
    service.thread.join(5)
    assert seen == [('migrate to rust', None), ('yes', pending)]
    assert 'pending_plan' not in send('session', session=session)


def test_service_timebox_survives_client_detach(tmp_path, monkeypatch):
    from ozagia.harness import agent_service as module

    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))

    class Workflow:
        def __init__(self, *_args, cancellation, **_kwargs):
            self.cancelled = threading.Event()
            cancellation.bind(self.cancelled.set)

        def submit(self, *_args, **_kwargs):
            assert self.cancelled.wait(4)

    monkeypatch.setattr(module, 'AgentWorkflow', Workflow)
    service = module.AgentService(tmp_path, 'fixture', [])

    def call_local(op, **kwargs):
        return service.handle(dict(protocol=module.PROTOCOL, op=op, **kwargs))

    for bad in (True, 0, 3601, '1'):
        with pytest.raises(ValueError, match='Turn timeout'):
            call_local('submit', request='test', timeout_seconds=bad)
    session = call_local('submit', request='test', timeout_seconds=1)['session']
    service.thread.join(4)
    assert call_local('status')['active_session'] is None
    saved = call_local('session', session=session)
    assert saved['state'] == 'interrupted'
    assert 'Turn time limit reached' in saved['messages'][-1][1]

def test_resume_preserves_interrupted_worker_evidence(tmp_path, monkeypatch):
    from ozagia.harness import agent_service as module

    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    started = threading.Event()
    cancelled = threading.Event()

    class Workflow:
        def __init__(self, workspace, _exe, _options, emit, *, cancellation, **_kwargs):
            self.workspace, self.emit, self.cancellation = workspace, emit, cancellation

        def submit(self, request, **_kwargs):
            self.emit('worker', (request, request, 'Running', '', None))
            if request == 'first':
                self.emit('edit_report', (request, 'scorer.py'))
                self.emit('worker_counts', (request, 3, 1))
                self.cancellation.bind(cancelled.set)
                started.set()
                assert cancelled.wait(5)
                self.emit('worker', (request, request, 'Stopped', '', None))
                raise ValueError('cancelled backend')
            self.emit('worker', (request, request, 'Reported', '', None))

    monkeypatch.setattr(module, 'AgentWorkflow', Workflow)
    service = module.AgentService(tmp_path, 'fixture', [])

    def send(op, **kwargs):
        return service.handle(dict(op=op, protocol=module.PROTOCOL, **kwargs))

    session = send('submit', request='first')['session']
    assert started.wait(5)
    send('drain')
    assert send('cancel', session=session)['cancelled']
    service.thread.join(5)
    first = send('session', session=session)
    assert first['state'] == 'interrupted'
    assert first['activity']['edit_report:first'] == ['edit_report', ['first', ['scorer.py']]]
    send('resume')
    assert send('submit', session=session, request='second')['session'] == session
    service.thread.join(5)
    final = send('session', session=session)
    assert final['state'] == 'finished'
    assert final['activity']['worker:second'][1][2] == 'Reported'
    assert all(final['activity'][key] == value for key, value in first['activity'].items())


def test_agent_service_command_does_not_shadow_runtime_or_bare_agent(monkeypatch):
    from ozagia import cli

    monkeypatch.setattr(cli, '_cmd_agent', lambda _: 0)
    assert cli.main([]) == 0
    parser = cli.build_parser()
    assert parser.parse_args(['service', 'list']).command == 'service'
    assert parser.parse_args(['agent-service']).command == 'agent-service'


def test_service_detach_drain_restart_and_resume(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    path = service_path(tmp_path)
    backend = tmp_path / 'backend'
    backend.write_text(f'#!{sys.executable}\n' + '''
import json, sys, time
text = sys.stdin.read()
if text.startswith('Plan the requested outcome'):
    time.sleep(1.2)
    text = json.dumps({'goal':'Inspect fixture','workers':[{'title':'Inspect','task':'Read fixture'}]})
else:
    text = 'Found the fixture.'
print(json.dumps({'type':'text','part':{'text':text}}))
''')
    backend.chmod(0o700)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'),
               OZAGIA_OPENCODE=str(backend), OZAGIA_ROOT=str(tmp_path))

    def start():
        proc = subprocess.Popen([sys.executable, '-m', 'ozagia', 'agent-service', 'serve',
                                 '--root', str(tmp_path), '--opencode', str(backend)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                assert call(path, 'status')['ok']
                return proc
            except OSError:
                time.sleep(.02)
        proc.terminate()
        _, error = proc.communicate(timeout=5)
        raise AssertionError(error.decode())

    proc = None
    try:
        assert not path.exists()
        tui, master = start_client(tmp_path, env, bare=True)
        try:
            until(master, b'What would you like to do?')
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            os.write(master, b'Find the fixture\r')
            until(master, b'Planning how to do the requested work')
            session = call(path, 'status')['active_session']
            assert session
            os.write(master, b'\x04')
            assert tui.wait(timeout=5) == 0
        finally:
            if tui.poll() is None:
                tui.terminate()
                tui.wait(timeout=5)
            os.close(master)
        assert call(path, 'drain')['active_session'] == session
        assert not call(path, 'submit', request='Another request')['ok']
        assert not call(path, 'stop')['ok']
        deadline = time.monotonic() + 5
        while call(path, 'status')['active_session'] and time.monotonic() < deadline:
            time.sleep(.03)
        saved = call(path, 'session', session=session)
        assert saved['state'] == 'finished'
        assert any('Found the fixture.' in text for _, text in saved['messages'])
        assert call(path, 'stop')['ok']
        deadline = time.monotonic() + 5
        while path.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        assert not path.exists()
        proc = start()
        assert call(path, 'session', session=session) == saved
        tui, master = start_client(tmp_path, env, '--session', session)
        try:
            until(master, b'Found the fixture.')
            os.write(master, b'\x04')
            assert tui.wait(timeout=5) == 0
        finally:
            if tui.poll() is None:
                tui.terminate()
                tui.wait(timeout=5)
            os.close(master)
        assert not call(path, 'mesh')['remote_routing']
        assert call(path, 'drain')['ok'] and call(path, 'stop')['ok']
        assert proc.wait(timeout=5) == 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        if proc is not None and proc.stderr:
            proc.stderr.close()
        if path.is_socket():
            status = call(path, 'drain')
            if status.get('active_session'):
                call(path, 'cancel', session=status['active_session'])
                deadline = time.monotonic() + 5
                while call(path, 'status').get('active_session') and time.monotonic() < deadline:
                    time.sleep(.02)
            call(path, 'stop')


def start_client(root, env, *args, bare=False):
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 26, 80, 0, 0))
        argv = [] if bare else ['agent-service', 'tui', '--root', str(root), *args]
        client = subprocess.Popen([sys.executable, '-m', 'ozagia', *argv], cwd=root,
                                  env=dict(env, TERM='xterm-256color'), stdin=slave, stdout=slave, stderr=slave)
    finally:
        os.close(slave)
    return client, master


def until(master, text):
    output = bytearray()
    deadline = time.monotonic() + 5
    while text not in output and time.monotonic() < deadline:
        if select.select([master], [], [], .1)[0]:
            try:
                output.extend(os.read(master, 65536))
            except OSError:
                break
    assert text in output, bytes(output)[-1500:]
