"""Real socket and session owner with a deterministic, model-free runner."""

import json
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace

from .core import gate_policy
from .core.agent_bridge import RunBridge, RunError, SessionMap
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


def _activity(status, detail, worker='grammar', title='Check grammar'):
    return {f'worker:{worker}': ['worker', [worker, title, status, detail]],
            f'worker_counts:{worker}': ['worker_counts', [worker, int(status in ('Finished', 'Checkpointed')), 0]]}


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


def _balance(entries, start, end, balance):
    for entry in entries[start:end]:
        if not re.fullmatch(r'[+-]?[0-9]{1,9}', entry):
            raise ValueError('Invalid ledger entry')
        balance += int(entry)
    return balance


@dataclass(frozen=True)
class _Workflow:
    key: str
    title: str
    unit: str
    metric: str
    revision: str
    split: Callable
    advance: Callable

    @property
    def filename(self):
        return self.key + '.txt'

    def progress(self, cursor, total, value):
        return f'{cursor}/{total} {self.unit} · {value} {self.metric}'

    def review(self, saved):
        progress = self.progress(saved['cursor'], saved['total'], saved[self.metric])
        return (f"Restore {self.filename} checkpoint from turn {saved['turn']} · {progress} · "
                f'{checkpoint_format(saved)} · '
                'finish with fresh read consent')

    def process(self, record, decision, text, identity, saved, observe=None):
        items = self.split(text)
        total = len(items)
        content = sha256(text.encode()).hexdigest()
        start = value = 0
        if decision.restoring:
            if saved['input'] != dict(identity=identity, sha256=content) or total != saved['total']:
                raise ValueError('Input changed')
            start, value = saved['cursor'], saved[self.metric]
        end = total // 2 if decision.checkpoint else total
        if not end:
            raise ValueError('Insufficient input')
        if observe:
            observe('advance', decision.turn, self.key, start, end, value)
        value = self.advance(items, start, end, value)
        progress = self.progress(end, total, value)
        if decision.checkpoint:
            record['checkpoint'] = dict(version=2, task=self.key, turn=decision.turn, cursor=end, total=total,
                                        revision=self.revision, migrated_from=None, **{self.metric: value},
                                        input=dict(identity=identity, sha256=content))
            return 'interrupted', 'Checkpointed', 'Checkpoint saved · ' + progress
        source = saved['turn'] if decision.restoring else decision.turn
        record[self.key + '_result'] = dict(source=source, cursor=end, **{self.metric: value})
        return 'finished', 'Finished', ('Checkpoint complete · ' if decision.restoring else 'Complete · ') + progress


_GRAMMAR = _Workflow('grammar', 'Check grammar', 'characters', 'letters', 'alphabetic-v1', str,
                     lambda *args: _count(*args))
_LEDGER = _Workflow('ledger', 'Total ledger', 'entries', 'balance', 'signed-decimal-v1', str.splitlines,
                    lambda *args: _balance(*args))
_TASKS = {task.key: task for task in (_GRAMMAR, _LEDGER)}
# Historical semantics stay fixed even if a future worker changes its revision.
_V1_REVISIONS = {'grammar': 'alphabetic-v1', 'ledger': 'signed-decimal-v1'}


def checkpoint_format(saved):
    return 'Migrated v1 → v2' if saved['migrated_from'] == 1 else 'Checkpoint v2'


def _compatible(data, task, *, legacy):
    common = {'task', 'version', 'turn', 'cursor', 'total', task.metric}
    fields = {'file', 'content'} if legacy else {'revision', 'migrated_from', 'input'}
    if (set(data) != common | fields or data['version'] != (1 if legacy else 2)
            or any(type(data[k]) is not int for k in ('version', 'cursor', 'total', task.metric))
            or not 2 <= data['total'] <= 400 or data['cursor'] != data['total'] // 2):
        return None
    if legacy:
        data = dict(data)
        data.update(version=2, revision=_V1_REVISIONS.get(task.key), migrated_from=1,
                    input=dict(identity=data.pop('file'), sha256=data.pop('content')))
    source = data['input']
    origin = data['migrated_from']
    if (data['revision'] != task.revision or (origin is not None and (type(origin) is not int or origin != 1))
            or (origin == 1 and task.revision != _V1_REVISIONS.get(task.key))
            or not isinstance(source, dict) or set(source) != {'identity', 'sha256'}
            or not isinstance(source['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', source['sha256'])
            or not isinstance(source['identity'], list) or len(source['identity']) != 5
            or any(type(n) is not int for n in source['identity'])):
        return None
    size = source['identity'][2]
    if task is _GRAMMAR:
        if not 0 <= data['letters'] <= data['cursor'] or data['total'] > size:
            return None
    elif not data['total'] <= size <= 400 or abs(data['balance']) > data['cursor'] * 999_999_999:
        return None
    return data


class _Service(AgentService):
    observe = None

    def __init__(self, root):
        super().__init__(root, None, [])
        self.directory = root  # override state_dir before any I/O
        self.ready = Event()
        self.decision = None
        self.restore_turn = None
        self.owners = SessionMap(root / 'sessions.json')

    def migrate_checkpoints(self):
        # Only the replacement worker upgrades records, before accepting turns.
        for session in self.owners.read()['sessions']:
            if not re.fullmatch('[0-9a-f]{32}', session):
                continue
            path = self._record(session)
            try:
                _identity(path.lstat())
                record = read_record(path)
                saved = self.checkpoint(record, session, legacy=True)
                if saved:
                    record['checkpoint'] = saved
                    del record['seal']
                    record['seal'] = _digest(record)
                    save_record(path, record)
            except (OSError, ValueError):
                continue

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
                saved = self.checkpoint(record, session)
                if (not saved or record.get('session') != session or record['seal'] != request['restore_digest']
                        or request.get('request') != self.checkpoint_review(saved)):
                    raise ValueError('Checkpoint changed')
                self.restore_turn = request['turn_id']
        result = super().handle(request)
        if op in ('submit', 'submit_bound') and not result.get('duplicate'):
            if not self.ready.wait(1):
                raise OSError('Worker unavailable')
        if op == 'cancel' and result['cancelled']:
            self.thread.join()
        return result

    def checkpoint(self, record, session, *, legacy=False):
        if (not record or record.get('state') != 'interrupted' or record.get('session') != session
                or record.get('root') != str(self.root) or not record.get('checkpoint')):
            return None
        data = record['checkpoint']
        if not isinstance(data, dict) or not isinstance(data.get('task'), str):
            return None
        task = _TASKS.get(data['task'])
        saved = task and _compatible(data, task, legacy=legacy)
        if not saved or record.get('seal') != _digest({k: v for k, v in record.items() if k != 'seal'}):
            return None
        turns = record.get('turns')
        entry = self.owners.read()['sessions'].get(session)
        if (not isinstance(turns, list) or not turns or not isinstance(turns[-1], dict)
                or not entry or entry.get('project_id') != 'atlas' or not entry.get('turns')
                or not isinstance(entry['turns'][-1], dict)
                or not isinstance(saved['turn'], str) or not re.fullmatch('[0-9a-f]{32}', saved['turn'])
                or saved['turn'] != turns[-1].get('turn_id') or saved['turn'] != entry['turns'][-1].get('turn_id')
                or turns[-1].get('requested_by') != 'oidc:maintainer@fixture'
                or entry['turns'][-1].get('issuer') != 'fixture' or entry['turns'][-1].get('subject') != 'maintainer'
                or saved['input']['identity'] != _identity((self.root / task.filename).lstat())):
            return None
        progress = task.progress(saved['cursor'], saved['total'], saved[task.metric])
        if record.get('activity') != _activity('Checkpointed', 'Checkpoint saved · ' + progress, task.key, task.title):
            return None
        return saved

    def checkpoint_review(self, saved):
        return _TASKS[saved['task']].review(saved)

    def _run(self, session, record, cancellation, request, timeout, requested_by=None):
        decision = _Consent(session, record['turns'][-1]['turn_id'], Event())
        saved = record.pop('checkpoint', None)
        record.pop('seal', None)
        for workflow in _TASKS.values():
            record.pop(workflow.key + '_result', None)
        decision.restoring = self.restore_turn == decision.turn
        task = _TASKS[saved['task']] if decision.restoring else (
            _LEDGER if request.casefold() == _LEDGER.title.casefold() else _GRAMMAR)
        cancellation.bind(decision.done.set)
        try:
            with self.lock:
                self.permission = permission_request(SimpleNamespace(raw_repo_root=self.root), 'read',
                                                     {'path': task.filename})
                detail = ('Checking grammar rules.' if task is _GRAMMAR else 'Summing signed ledger entries.')
                detail += ' Waiting for read consent.'
                if decision.restoring:
                    detail = f"Restored {saved['cursor']}/{saved['total']} {task.unit}. Waiting for fresh read consent."
                    record['messages'].append(['Status', detail])
                record['activity'] = _activity('Running', detail, task.key, task.title)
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
                        text = self._read_grammar() if task is _GRAMMAR else self._read_input(task)
                        if task is _GRAMMAR and not (decision.checkpoint or decision.restoring):
                            state, status, message = 'finished', 'Finished', text
                        else:
                            state, status, message = task.process(record, decision, text, self.read_identity, saved,
                                                                  self.observe)
                    except (OSError, ValueError):
                        state, status, message = 'failed', 'Failed', 'Sandbox read unavailable.'
                elif decision.allowed is False:
                    state, status, message = 'finished', 'Denied', f'Tool denied: {task.filename} was not read.'
                else:
                    state, status, message = 'interrupted', 'Expired', 'Consent timed out.'
                record.update(state=state, activity=_activity(status, message, task.key, task.title))
                record['messages'] = (record['messages'] + [['Status', message]])[-50:]
                if 'checkpoint' in record:
                    record['seal'] = _digest(record)
                save_record(self._record(session), record)
        finally:
            with self.lock:
                self.active = self.decision = None

    def _read_grammar(self):
        return self._read_input(_GRAMMAR)

    def _read_input(self, task):
        if self.observe:
            self.observe('read', self.decision.turn, task.key)
        fd = os.open(self.root / task.filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            self.read_identity = _identity(os.fstat(fd))
            if task is _LEDGER and self.read_identity[2] > 400:
                raise ValueError('Oversized ledger')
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


def _seed(service, runs):
    root = service.root
    (root / 'grammar.txt').write_text('Grammar fixture: identifiers start with a letter.', encoding='utf-8')
    (root / 'ledger.txt').write_text('125\n-40\n+15\n-30\n90\n-5\n', encoding='utf-8')
    for sid, title in reversed(runs):
        save_record(service._record(sid), dict(root=str(root), session=sid, state='finished', turns=[],
                    messages=[['You', title], ['Status', 'Tool denied: write access required.']],
                    activity=_activity('Held', 'Waiting for maintainer review.')))


def _replacement(root):
    service = _Service(root)
    try:
        service.migrate_checkpoints()
    except RunError:
        pass  # No trusted session map; leave records untouched.
    return service


def start_fixture(stack, runs):
    root = Path(stack.enter_context(TemporaryDirectory(prefix='sessions-'))).resolve()
    service = _Service(root)
    _seed(service, runs)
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
        if hasattr(server, 'restart_worker'):
            server.restart_worker()
        else:
            server.service.close()
            server.service = _replacement(root)
    bridge = _DemoBridge(root, root / 'agent.sock', map_path=root / 'sessions.json', requests_path=root / 'requests.json')
    bridge.server = server
    return bridge
