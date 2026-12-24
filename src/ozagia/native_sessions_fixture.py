"""Real socket and session owner with a deterministic, model-free runner."""

import json
import os
import stat
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace

from .core import gate_policy
from .core.agent_bridge import RunBridge
from .harness.agent_service import AgentService, LIMIT
from .harness.terminal_catalog import read_record, save_record
from .intent import permission_request


class _DemoBridge(RunBridge):
    restore_digest = None

    def _rpc(self, op, **data):
        if self.restore_digest and op in ('submit', 'submit_bound'):
            data['restore_digest'] = self.restore_digest
        return super()._rpc(op, **data)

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
    checkpoint: bool = False
    restoring: bool = False


def _digest(record):
    return sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def _identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError('Expected a private regular file')
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _count(text, start, end, letters=0):
    return letters + sum(char.isalpha() for char in text[start:end])


class _Service(AgentService):
    def __init__(self, root):
        super().__init__(root, None, [])
        self.directory = root  # override state_dir before any I/O
        self.ready = Event()
        self.decision = None
        self.restore_turn = None
        self.permission = permission_request(SimpleNamespace(raw_repo_root=root), 'read', {'path': 'grammar.txt'})

    def handle(self, request):
        # The single socket handler waits for the worker's first snapshot so
        # navigation after an acknowledgement always sees the same decision.
        op = request.get('op')
        if op in ('submit', 'submit_bound'):
            self.ready.clear()
            self.restore_turn = None
            if 'restore_digest' in request:
                session = request['session']
                if len(session) != 32 or any(c not in '0123456789abcdef' for c in session):
                    raise ValueError('Invalid checkpoint session')
                record = read_record(self._record(session))
                if not self.checkpoint(record) or record['seal'] != request['restore_digest']:
                    raise ValueError('Checkpoint changed')
                self.restore_turn = request['turn_id']
        result = super().handle(request)
        if op in ('submit', 'submit_bound') and not result.get('duplicate'):
            if not self.ready.wait(1):
                raise OSError('Worker unavailable')
        if op == 'cancel' and result['cancelled']:
            self.thread.join()
        return result

    def checkpoint(self, record):
        if not record or record.get('state') != 'interrupted' or not record.get('checkpoint'):
            return None
        data = record['checkpoint']
        if (record.get('seal') != _digest({k: v for k, v in record.items() if k != 'seal'})
                or data['turn'] != record['turns'][-1]['turn_id']
                or data['file'] != _identity((self.root / 'grammar.txt').lstat())):
            return None
        return data

    def _run(self, session, record, cancellation, request, timeout, requested_by=None):
        decision = _Consent(session, record['turns'][-1]['turn_id'], Event())
        saved = record.pop('checkpoint', None)
        record.pop('seal', None)
        record.pop('grammar_result', None)
        decision.restoring = self.restore_turn == decision.turn
        cancellation.bind(decision.done.set)
        try:
            with self.lock:
                detail = 'Checking grammar rules. Waiting for read consent.'
                if decision.restoring:
                    detail = f"Restored {saved['cursor']}/{saved['total']} characters. Waiting for fresh read consent."
                    record['messages'].append(['Status', detail])
                record['activity'] = _activity('Running', detail)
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
                        if decision.restoring and read_record(self._record(session)) != record:
                            raise OSError('Turn changed')
                        message = self._read_grammar()
                        state, status = 'finished', 'Finished'
                        if decision.checkpoint:
                            cursor = len(message) // 2
                            if not cursor:
                                raise OSError('Insufficient input')
                            letters = _count(message, 0, cursor)
                            record['checkpoint'] = dict(turn=decision.turn, cursor=cursor, total=len(message),
                                                        letters=letters, file=self.read_identity,
                                                        content=sha256(message.encode()).hexdigest())
                            state, status = 'interrupted', 'Checkpointed'
                            message = f'Checkpoint saved · {cursor}/{len(message)} characters · {letters} letters'
                        elif decision.restoring:
                            if self.read_identity != saved['file'] or sha256(message.encode()).hexdigest() != saved['content']:
                                raise OSError('Input changed')
                            letters = _count(message, saved['cursor'], saved['total'], saved['letters'])
                            record['grammar_result'] = dict(source=saved['turn'], cursor=saved['total'], letters=letters)
                            message = f"Checkpoint complete · {saved['total']}/{saved['total']} characters · {letters} letters"
                    except (OSError, UnicodeError):
                        state, status, message = 'failed', 'Failed', 'Sandbox read unavailable.'
                elif decision.allowed is False:
                    state, status, message = 'finished', 'Denied', 'Tool denied: grammar.txt was not read.'
                else:
                    state, status, message = 'interrupted', 'Expired', 'Consent timed out.'
                record.update(state=state, activity=_activity(status, message))
                record['activity']['worker_counts:grammar'][1][1] = int(status in ('Finished', 'Checkpointed'))
                record['messages'] = (record['messages'] + [['Status', message]])[-50:]
                if 'checkpoint' in record:
                    record['seal'] = _digest(record)
                save_record(self._record(session), record)
        finally:
            with self.lock:
                self.active = self.decision = None

    def _read_grammar(self):
        fd = os.open(self.root / 'grammar.txt', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            self.read_identity = _identity(os.fstat(fd))
            text = stream.read(400).decode('utf-8')
            if self.read_identity != _identity(os.fstat(fd)):
                raise OSError('Input changed')
            return text

    def decide(self, session, turn, allow, *, checkpoint=False):
        with self.lock:
            decision = self.decision
            if not decision or (decision.session, decision.turn) != (session, turn) or decision.done.is_set():
                raise ValueError('Consent expired')
            if checkpoint and (decision.restoring or not allow):
                raise ValueError('Cannot checkpoint')
            decision.checkpoint = checkpoint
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
