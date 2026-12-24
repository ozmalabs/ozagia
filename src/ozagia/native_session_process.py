"""Opt-in process-death rehearsal for the model-free Sessions fixture only."""

import json
import multiprocessing
from contextlib import contextmanager
from pathlib import Path
from socketserver import UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

from .native_sessions import _controller, demo_view
from .native_sessions_fixture import _DropReply, _replacement, _seed, _Service, connect


def _worker(root, pipe, runs):
    # Keep consent and instrumentation off the agent protocol. Only the parent
    # has the other end of this pipe; no callable or path comes from a draft.
    with pipe, UnixStreamServer(str(root / 'agent.sock'), _DropReply) as server:
        if runs is None:
            service = _replacement(root)
        else:
            service = _Service(root)
            _seed(service, runs)
        events = []
        service.observe = lambda *event: events.append(event)
        server.service = service
        server.drop_reply = False
        Thread(target=server.serve_forever, daemon=True).start()
        pipe.send_bytes(json.dumps([True, None]).encode())
        while True:
            try:
                op, *args = json.loads(pipe.recv_bytes())
            except EOFError:
                return
            try:
                result = None
                if op == 'snapshot':
                    with service.lock:
                        d = service.decision
                        if d:
                            result = [dict(session=d.session, turn=d.turn, restoring=d.restoring),
                                      service.permission]
                elif op == 'decide':
                    session, turn, allow, checkpoint = args
                    service.decide(session, turn, allow, checkpoint=checkpoint)
                elif op == 'checkpoint':
                    result = service.checkpoint(*args)
                elif op == 'review':
                    result = service.checkpoint_review(*args)
                elif op == 'drop':
                    server.drop_reply, = args
                elif op == 'events':
                    with service.lock:
                        result = list(events)
                else:
                    raise ValueError('Unknown fixture command')
                reply = [True, result]
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                reply = [False, str(exc)]
            pipe.send_bytes(json.dumps(reply).encode())


class _RemoteService:
    """Expose the controller's fixture hooks, including one coherent consent snapshot."""

    def __init__(self, root, server):
        self.root = root
        self.call = server.call

    @property
    @contextmanager
    def lock(self):
        snapshot = self.call('snapshot')
        self.decision = SimpleNamespace(**snapshot[0]) if snapshot else None
        self.permission = snapshot[1] if snapshot else None
        yield

    def checkpoint(self, record, session):
        try:
            return self.call('checkpoint', record, session)
        except ValueError:
            return None

    def checkpoint_review(self, saved):
        return self.call('review', saved)

    def decide(self, session, turn, allow, *, checkpoint=False):
        self.call('decide', session, turn, allow, checkpoint)


class _ProcessServer:
    closed = False

    def __init__(self, root):
        self.service = _RemoteService(root, self)
        self._start([(r['id'], r['label']) for r in demo_view()['rows']])

    def _start(self, runs):
        self._drop = False
        ctx = multiprocessing.get_context('spawn')
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=_worker, args=(self.service.root, child, runs), daemon=True)
        try:
            with child:
                self.process.start()
            self._receive()  # socket bound, migration finished
        except BaseException:
            self.close()
            raise

    def _receive(self):
        if not self.pipe.poll(10):
            raise TimeoutError('Fixture worker did not respond')
        ok, value = json.loads(self.pipe.recv_bytes())
        if not ok:
            raise ValueError(value)
        return value

    def call(self, *args):
        self.pipe.send_bytes(json.dumps(args).encode())
        return self._receive()

    @property
    def drop_reply(self):
        return self._drop

    @drop_reply.setter
    def drop_reply(self, value):
        self.call('drop', value)
        self._drop = value

    def kill(self):
        if self.process.is_alive():
            self.process.kill()
        if self.process.pid is not None:
            self.process.join(5)
            if self.process.is_alive():
                raise TimeoutError('Fixture worker did not exit')
        self.pipe.close()

    def restart_worker(self):
        self.kill()
        (self.service.root / 'agent.sock').unlink(missing_ok=True)
        self._start(None)

    def close(self):
        self.closed = True
        self.kill()


def process_controller(stack):
    """Parent owns the temporary root; reopen(restart=True) kills and respawns the service."""
    root = Path(stack.enter_context(TemporaryDirectory(prefix='sessions-'))).resolve()
    server = _ProcessServer(root)
    stack.callback(server.close)
    return _controller(connect(server))


class ProcessSessions:
    """Expose worker replacement only at a saved checkpoint in the disposable fixture."""

    def __init__(self, stack):
        self.controller = process_controller(stack)

    def _page(self, page):
        if page is None or not any(r['id'] == 'resume' for r in page['rows']):
            return page
        action = dict(id='restart-worker', label='Restart sandbox worker',
                      detail='Stop the fixture process and reopen this saved session. Continuation requires fresh consent.')
        return dict(page, rows=[*page['rows'], action], reviews={**page.get('reviews', {}),
                    action['id']: f'Only the temporary worker will stop. Session: {self.controller.session}'})

    def view(self):
        return self._page(self.controller.view())

    def open(self, key):
        if key == 'restart-worker':
            if key not in self.view().get('reviews', {}):
                raise ValueError('checkpoint no longer available')
            session = self.controller.session
            self.controller = self.controller.reopen(restart=True)
            page = self._page(self.controller.open(session))
            if not any(row['id'] == 'resume' for row in page['rows']):
                raise ValueError('checkpoint unavailable after restart')
            return dict(page, title='Sandbox worker restarted · ' + page['title'], focus='resume')
        return self._page(self.controller.open(key))

    def submit(self, value):
        return self._page(self.controller.submit(value))

    def back(self):
        return self._page(self.controller.back())
