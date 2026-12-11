"""Owner-local persistent agent service. Clients share AgentWorkflow, not a second runner."""
import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import threading
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

from ozagia.config import state_dir
from ozagia.core.mesh import MeshError
from ozagia.core.outcomes import OutcomeError
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness.coordinator import WorkerCancellation
from ozagia.harness.terminal_catalog import read_record, save_record
from ozagia.harness.terminal_workspace import Workspace

PROTOCOL = 1
LIMIT = 256 * 1024
SESSION_ID = re.compile(r'[0-9a-f]{32}')
SESSION_FILE = re.compile(r'([0-9a-f]{32})\.json')
WORKER_HISTORY_LIMIT = 16
MAX_TURN_SECONDS = 3600
# Optional protocol-1 additions. Old clients never use them; a bridge reads this list from
# `status` and uses only what the service reports.
#   list          the `list` op: recent sessions with state, updated time, turn count and title.
#   turn_id       a submit's `turn_id` (optional, supplied by the caller or generated) is returned
#                 and recorded on the session's turns; a submit with a turn ID the session already
#                 has starts nothing and replies `duplicate: true`.
#   requested_by  an optional attribution text on submit, recorded on the turn and used as the
#                 journal actor of the workflow's writes for that turn.
FEATURES = ('list', 'turn_id', 'requested_by')
TURN_HISTORY_LIMIT = 200
LIST_LIMIT = 100
REQUESTED_BY_MAX = 200
TITLE_MAX = 120
STATES = frozenset({'running', 'finished', 'failed', 'interrupted'})

def worker_activity(activity):
    """Keep a bounded set of prior worker entries when a turn is resumed."""
    workers = list(dict.fromkeys(key.split(':', 1)[1] for key in activity
                                 if key.startswith('worker:')))[-WORKER_HISTORY_LIMIT:]
    return {key: value for key, value in activity.items()
            if key.startswith(('worker:', 'worker_counts:', 'worker_role:', 'edit_report:'))
            and key.split(':', 1)[1] in workers}


class AgentService:
    def __init__(self, root, exe, options):
        self.root, self.exe, self.options = root, exe, options
        self.directory = state_dir(root) / 'agent-service'
        self.lock = threading.Lock()
        self.active = None
        self.thread = None
        self.draining = False
        self.stopping = False
        try:
            self.release = version('ozagia')
        except PackageNotFoundError:
            self.release = 'source'

    def _record(self, session):
        return self.directory / f'{session}.json'

    def _run(self, session, record, cancellation, request, timeout, requested_by=None):
        workspace = Workspace(self.root, actor=requested_by)
        workspace.intent = record.get('intent')
        workspace.request = record.get('request')
        messages = record['messages']

        def persist():
            record.update(intent=workspace.intent, request=workspace.request, messages=messages[-50:])
            save_record(self._record(session), record)

        def emit(kind, data):
            if kind == 'implementation_report':
                for title, status, lines, _ in data:
                    emit('message', ('Implementation agent report', '\n'.join([f'{title} · {status}', *lines])))
            elif kind == 'message':
                role, text = data
                with self.lock:
                    messages.append([role, text[:2000]])
                    persist()
            elif kind in {'worker', 'worker_counts', 'worker_role', 'activity_phase', 'project_status'}:
                retain(kind, data)
            elif kind == 'edit_report':
                with self.lock:
                    worker_id, change = data
                    entries = record.setdefault('activity', {})
                    key = f'edit_report:{worker_id}'
                    previous = entries[key][1][1] if key in entries else []
                    entries[key] = [kind, [worker_id, (previous + [change[:300]])[-10:]]]
                    persist()
            elif kind == 'plan':
                retain(kind, data.payload() | {'boundary': data.boundary})
            elif kind == 'offer':
                emit('message', ('Continuation', 'Follow-up proposed; not started by the service.'))

        def retain(kind, data):
            with self.lock:
                entries = record.setdefault('activity', {})
                key = (f'{kind}:{data[0]}' if kind.startswith('worker') else kind)
                entries[key] = [kind, data]
                persist()

        def prompt(_):
            raise ValueError('This request needs interactive confirmation; no reply was supplied.')

        expired = threading.Event()

        def expire():
            with self.lock:
                if not self.active or self.active[1] is not cancellation:
                    return
                expired.set()
            cancellation.cancel()

        timer = threading.Timer(timeout, expire) if timeout is not None else None
        if timer is not None:
            timer.daemon = True
            timer.start()
        try:
            AgentWorkflow(workspace, self.exe, self.options, emit, session_id=session,
                          cancellation=cancellation, messages=tuple(messages)).submit(request, prompt=prompt)
            record['state'] = 'interrupted' if cancellation.requested else 'finished'
        except (OSError, ValueError, OutcomeError) as exc:
            if not cancellation.requested:
                messages.append(['Status', str(exc)[:2000]])
            record['state'] = 'interrupted' if cancellation.requested else 'failed'
        finally:
            with self.lock:
                try:
                    if timer is not None:
                        timer.cancel()
                    if expired.is_set():
                        record['state'] = 'interrupted'
                        messages.append(['Status', 'Turn time limit reached. Check saved edits before continuing.'])
                    if record['state'] == 'running':
                        record['state'] = 'interrupted'
                    persist()
                finally:
                    self.active = None

    def _turn_count(self, record):
        count = record.get('turn_count')
        if type(count) is int and count >= 0:
            return count
        # Records written before the counter existed: count the sent requests kept in messages.
        return sum(1 for item in record.get('messages') or []
                   if isinstance(item, list) and item[:1] == ['You'])

    def _list(self):
        """Recent sessions of this workspace, newest first. Read only; no session is started or changed."""
        with self.lock:
            active = self.active[0] if self.active else None
        try:
            entries = list(os.scandir(self.directory))
        except FileNotFoundError:
            entries = []
        found = []
        for entry in entries:
            match = SESSION_FILE.fullmatch(entry.name)
            if match is None:
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                found.append((info.st_mtime_ns, match.group(1)))
        found.sort(reverse=True)
        rows = []
        for mtime_ns, session in found[:LIST_LIMIT]:
            record = read_record(self._record(session))
            if not record or record.get('root') != str(self.root):
                continue
            state = record.get('state') if record.get('state') in STATES else 'unknown'
            if state == 'running' and session != active:
                state = 'interrupted'
            first = next((item[1] for item in record.get('messages') or []
                          if isinstance(item, list) and len(item) == 2 and item[0] == 'You'
                          and isinstance(item[1], str)), '')
            rows.append({'session': session, 'state': state, 'updated_at': mtime_ns // 1_000_000,
                         'turns': self._turn_count(record), 'title': first[:TITLE_MAX]})
        return {'sessions': rows, 'truncated': len(found) > LIST_LIMIT}

    def handle(self, request):
        op = request.get('op')
        if type(request.get('protocol')) is not int or request['protocol'] != PROTOCOL:
            raise ValueError('Incompatible agent service protocol.')
        if op == 'mesh':
            from ozagia.core.ozma_bridge import flight
            return {'mesh': flight(self.root), 'remote_routing': False}
        if op == 'cancel':
            with self.lock:
                active = self.active
            if active and active[0] == request.get('session'):
                active[1].cancel()
                return {'cancelled': True}
            return {'cancelled': False}
        if op == 'list':
            return self._list()
        with self.lock:
            if self.stopping:
                raise ValueError('Service is stopping.')
            if op == 'resume':
                self.draining = False
            if op == 'drain':
                self.draining = True
            if op in {'status', 'drain', 'resume', 'stop'}:
                if op == 'stop' and (self.active or not self.draining):
                    raise ValueError('Drain the service and wait for the active turn before stopping it.')
                if op == 'stop':
                    self.stopping = True
                return {'protocol': PROTOCOL, 'release': self.release, 'draining': self.draining,
                        'root': str(self.root), 'active_session': self.active[0] if self.active else None,
                        'features': list(FEATURES)}
            if op not in {'submit', 'session'}:
                raise ValueError('Unknown agent service operation.')
            session = request.get('session')
            if op == 'submit' and session is None:
                session = uuid4().hex
            if not isinstance(session, str) or not SESSION_ID.fullmatch(session):
                raise ValueError('Invalid session ID.')
            record = read_record(self._record(session))
            if record and record.get('root') != str(self.root):
                raise ValueError('Session belongs to a different workspace.')
            if record and record['state'] == 'running' and (not self.active or self.active[0] != session):
                record['state'] = 'interrupted'
                save_record(self._record(session), record)
            if op == 'session':
                if record is None:
                    raise ValueError('Session not found.')
                return record
            turn_id = request.get('turn_id')
            if turn_id is not None and (not isinstance(turn_id, str) or not SESSION_ID.fullmatch(turn_id)):
                raise ValueError('Invalid turn ID.')
            requested_by = request.get('requested_by')
            if requested_by is not None and (not isinstance(requested_by, str) or not requested_by.strip()
                                             or len(requested_by) > REQUESTED_BY_MAX):
                raise ValueError(f'requested_by must be text of 1–{REQUESTED_BY_MAX} characters.')
            if record and turn_id is not None and any(
                    isinstance(item, dict) and item.get('turn_id') == turn_id for item in record.get('turns') or []):
                # The turn was accepted before: start nothing, and say so.
                return {'session': session, 'state': record['state'], 'turn_id': turn_id, 'duplicate': True}
            if self.draining or self.active:
                raise ValueError('Service is draining or already has an active turn.')
            text = request.get('request')
            if not isinstance(text, str) or not text.strip() or len(text) > 8000:
                raise ValueError('Send a request of 1–8000 characters.')
            timeout = request.get('timeout_seconds')
            if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= MAX_TURN_SECONDS):
                raise ValueError(f'Turn timeout must be 1–{MAX_TURN_SECONDS} whole seconds.')
            record = record or {'session': session, 'root': str(self.root), 'messages': []}
            turn_count = self._turn_count(record)
            turn_id = turn_id or uuid4().hex
            record['messages'] = (record['messages'] + [['You', text]])[-50:]
            record['state'] = 'running'
            record['activity'] = worker_activity(record.get('activity', {}))
            record['turn_count'] = turn_count + 1
            record['turns'] = (list(record.get('turns') or []) + [
                {'turn_id': turn_id, 'requested_by': requested_by, 'at': int(time.time() * 1000)}])[-TURN_HISTORY_LIMIT:]
            save_record(self._record(session), record)
            cancellation = WorkerCancellation()
            self.active = (session, cancellation)
            self.thread = threading.Thread(target=self._run,
                                           args=(session, record, cancellation, text, timeout, requested_by),
                                           daemon=True)
            self.thread.start()
            return {'session': session, 'state': 'running', 'turn_id': turn_id}


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        stop = False
        try:
            data = self.rfile.readline(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError('Request too large.')
            request = json.loads(data)
            if not isinstance(request, dict):
                raise ValueError('Expected an object.')
            reply = {'ok': True, **self.server.service.handle(request)}
            stop = request.get('op') == 'stop'
        except (OSError, ValueError, OutcomeError, MeshError) as exc:
            reply = {'ok': False, 'error': str(exc)}
        try:
            self.wfile.write(json.dumps(reply, ensure_ascii=False).encode() + b'\n')
        finally:
            if stop:
                self.server.shutdown()


def private_directory(path):
    directory = path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('The agent service directory must be owner-only.')
    return directory


def serve(path, service):
    directory = private_directory(path)
    with (directory / 'service.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists() or path.is_symlink():
            if not stat.S_ISSOCK(path.lstat().st_mode):
                raise ValueError('Refusing to replace a non-socket service path.')
            path.unlink()
        with socketserver.ThreadingUnixStreamServer(str(path), _Handler) as server:
            server.service = service
            path.chmod(0o600)
            previous = signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
            try:
                server.serve_forever()
            finally:
                signal.signal(signal.SIGTERM, previous)
                with service.lock:
                    active, thread = service.active, service.thread
                if active:
                    active[1].cancel()
                    thread.join(timeout=5)
                path.unlink(missing_ok=True)


def call(path, op, *, timeout=8, **data):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(timeout)
        conn.connect(str(path))
        conn.sendall(json.dumps(dict(data, op=op, protocol=PROTOCOL)).encode() + b'\n')
        with conn.makefile('rb') as reply:
            return json.loads(reply.readline(1024 * 1024))


def ensure_service(root, resolve_executable, *, wait=5):
    """Reuse a compatible service or start a detached one; never replace a live socket."""
    root = Path(root).resolve()
    path = service_path(root)
    directory = private_directory(path)

    def ready():
        try:
            reply = call(path, 'status', timeout=.5)
        except (FileNotFoundError, ConnectionRefusedError):
            return False
        if not reply.get('ok') or reply.get('protocol') != PROTOCOL:
            raise ValueError(reply.get('error', 'Incompatible agent service.'))
        if reply.get('root') != str(root):
            raise ValueError('The agent service socket belongs to a different workspace.')
        return True

    if ready():
        return path
    exe = resolve_executable()
    argv = [sys.executable, *(['-I'] if sys.flags.isolated else []), '-m', 'ozagia.harness.agent_service',
            'serve', '--root', str(root), '--opencode', exe]
    log_path = directory / 'startup.log'
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'ab') as log:
        proc = subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                start_new_session=True)
    # The service's existing singleton lock arbitrates simultaneous launches.
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if ready():
            return path
        proc.poll()
        time.sleep(.05)
    raise ValueError(f'Agent service did not become ready. See {log_path}.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='ozagia agent-service')
    parser.add_argument('op', choices=('serve', 'status', 'drain', 'resume', 'stop', 'submit', 'session', 'cancel', 'mesh', 'tui', 'list'))
    parser.add_argument('text', nargs='?')
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--session')
    parser.add_argument('--opencode')
    parser.add_argument('--model')
    parser.add_argument('--timeout-seconds', type=int, help='cancel a submitted turn after this many seconds')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    path = service_path(root)
    try:
        if args.timeout_seconds is not None and args.op != 'submit':
            raise ValueError('--timeout-seconds applies only to submit.')
        if args.op == 'tui':
            from ozagia.harness.terminal_screen import run_screen
            if not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get('TERM') in {None, 'dumb'}:
                raise ValueError('The service TUI needs an interactive terminal.')
            if args.session is not None and not SESSION_ID.fullmatch(args.session):
                raise ValueError('Invalid session ID.')
            status = call(path, 'status')
            if not status.get('ok'):
                raise ValueError(status.get('error', 'Could not connect to the service.'))
            return run_screen(Workspace(root), None, [], service=path, service_session=args.session)
        if args.op == 'serve':
            exe = shutil.which(args.opencode or 'opencode')
            if not exe:
                raise ValueError('OpenCode not found; pass --opencode.')
            os.chdir(root)
            serve(path, AgentService(root, exe, ['--model', args.model] if args.model else []))
            return 0
        reply = call(path, args.op, session=args.session, request=args.text, timeout_seconds=args.timeout_seconds)
    except (OSError, ValueError) as exc:
        reply = {'ok': False, 'error': str(exc)}
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply.get('ok') else 1


def service_path(root):
    return state_dir(root) / 'agent-service' / 'service.sock'


if __name__ == '__main__':
    raise SystemExit(main())
