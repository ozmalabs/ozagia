"""Real socket and session owner with a deterministic, model-free runner."""

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace

from .core import gate_policy
from .core.agent_bridge import RunBridge
from .harness.agent_service import AgentService, LIMIT
from .harness.terminal_catalog import save_record
from .intent import permission_request


class _DemoBridge(RunBridge):
    def _policy(self, project_id):
        # Never consult a host policy journal via OZAGIA_STATE_DIR.
        return gate_policy.Effective(project_id, gate_policy.DEFAULT_VERSION, gate_policy.Policy())


def _activity(status, detail):
    return {'worker:grammar': ['worker', ['grammar', 'Check grammar', status, detail]],
            'worker_counts:grammar': ['worker_counts', ['grammar', 0, 0]]}


@dataclass
class _Consent:
    session: str
    turn: str
    done: Event
    allowed: bool | None = None


class _Service(AgentService):
    def __init__(self, root):
        super().__init__(root, None, [])
        self.directory = root  # override state_dir before any I/O
        self.ready = Event()
        self.decision = None
        self.permission = permission_request(SimpleNamespace(raw_repo_root=root), 'read', {'path': 'grammar.txt'})

    def handle(self, request):
        # The single socket handler waits for the worker's first snapshot so
        # navigation after an acknowledgement always sees the same decision.
        op = request.get('op')
        if op in ('submit', 'submit_bound'):
            self.ready.clear()
        result = super().handle(request)
        if op in ('submit', 'submit_bound') and not result.get('duplicate'):
            if not self.ready.wait(1):
                raise OSError('Worker unavailable')
        if op == 'cancel' and result['cancelled']:
            self.thread.join()
        return result

    def _run(self, session, record, cancellation, request, timeout, requested_by=None):
        decision = _Consent(session, record['turns'][-1]['turn_id'], Event())
        cancellation.bind(decision.done.set)
        try:
            with self.lock:
                record['activity'] = _activity('Running', 'Checking grammar rules. Waiting for read consent.')
                if record['turn_count'] == 1:
                    record['messages'].append(['Status', 'Tool denied: write access required.'])
                save_record(self._record(session), record)
                self.decision = decision
                self.ready.set()
            decision.done.wait(timeout)
            with self.lock:
                if cancellation.requested:
                    state, status, message = 'interrupted', 'Cancelled', 'Parent turn cancelled.'
                elif decision.allowed is True:
                    try:
                        message = self._read_grammar()
                        state, status = 'finished', 'Finished'
                    except (OSError, UnicodeError):
                        state, status, message = 'failed', 'Failed', 'Sandbox read unavailable.'
                elif decision.allowed is False:
                    state, status, message = 'finished', 'Denied', 'Tool denied: grammar.txt was not read.'
                else:
                    state, status, message = 'interrupted', 'Expired', 'Consent timed out.'
                record.update(state=state, activity=_activity(status, message))
                record['activity']['worker_counts:grammar'][1][1] = int(status == 'Finished')
                record['messages'] = (record['messages'] + [['Status', message]])[-50:]
                save_record(self._record(session), record)
        finally:
            with self.lock:
                self.active = self.decision = None

    def _read_grammar(self):
        fd = os.open(self.root / 'grammar.txt', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError('Expected a regular file')
            return stream.read(400).decode('utf-8')

    def decide(self, session, turn, allow):
        with self.lock:
            decision = self.decision
            if not decision or (decision.session, decision.turn) != (session, turn) or decision.done.is_set():
                raise ValueError('Consent expired')
            decision.allowed = allow
            decision.done.set()
            worker = self.thread
        worker.join()

    def close(self):
        active = self.active
        if active:
            active[1].cancel()
        if self.thread:
            self.thread.join()


class _DropReply(StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        try:
            request = json.loads(self.rfile.readline(LIMIT + 1))
            reply = dict(ok=True, **self.server.service.handle(request))
            if request['op'] in ('submit', 'submit_bound') and self.server.drop_reply:
                return  # close after acceptance, before acknowledging the turn
        except (OSError, ValueError) as exc:
            reply = dict(ok=False, error=str(exc))
        self.wfile.write(json.dumps(reply).encode() + b'\n')


def start_fixture(stack, runs):
    root = Path(stack.enter_context(TemporaryDirectory(prefix='sessions-'))).resolve()
    service = _Service(root)
    (root / 'grammar.txt').write_text('Grammar fixture: identifiers start with a letter.', encoding='utf-8')
    for sid, title in reversed(runs):
        save_record(service._record(sid), dict(root=str(root), session=sid, state='finished', turns=[],
                    messages=[['You', title], ['Status', 'Tool denied: write access required.']],
                    activity=_activity('Held', 'Waiting for maintainer review.')))
    path = root / 'agent.sock'
    server = stack.enter_context(UnixStreamServer(str(path), _DropReply))
    server.service = service
    server.drop_reply = False
    thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    stack.callback(lambda: server.service.close())
    stack.callback(thread.join)
    stack.callback(server.shutdown)
    return connect(server)


def connect(server, *, restart=False):
    root = server.service.root
    if restart:
        server.service.close()
        server.service = _Service(root)
    bridge = _DemoBridge(root, root / 'agent.sock', map_path=root / 'sessions.json', requests_path=root / 'requests.json')
    bridge.server = server
    return bridge
