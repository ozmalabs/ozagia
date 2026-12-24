"""Independent private connections; only the spawned owner handles decisions."""
import json
import multiprocessing as mp
import os
from contextlib import ExitStack, contextmanager
from multiprocessing.connection import wait

import pytest

from ozagia import native_fencing as drill
from ozagia.core import access

A, B = drill.CLIENTS
GATE = 'review-source'
OTHER = 'check-tests'


def _serve(demo, control, desktop, terminal, crash):
    clients = {desktop: A, terminal: B}
    with drill._owner(demo) as owner:
        if crash == 'hold':
            append = owner.store.record_decision

            def hold(*args, **kwargs):
                check = kwargs['precondition']

                def paused_check(state):
                    check(state)
                    control.send_bytes(b'"checked"')
                    assert control.poll(10) and control.recv_bytes() == b'release'

                kwargs['precondition'] = paused_check
                return append(*args, **kwargs)

            owner.store.record_decision = hold
        elif crash:
            append = owner.store.record_decision

            def interrupt(*args, **kwargs):
                if crash == 'before':
                    os._exit(71)
                append(*args, **kwargs)
                os._exit(72)

            owner.store.record_decision = interrupt
        paused = set()
        actions = {'review': owner.review, 'confirm': owner.confirm, 'lookup': owner.reconcile}
        control.send_bytes(b'ready')
        while True:
            channels = [control, *(c for c, name in clients.items() if name not in paused)]
            for channel in wait(channels):
                try:
                    command, arg = json.loads(channel.recv_bytes(4096))
                except EOFError:
                    if channel is control:
                        return
                    if clients.pop(channel) == owner.writer:
                        owner.switch(None)
                    continue
                try:
                    if channel is not control:
                        if command not in actions:
                            raise ValueError('client command denied')
                        result = actions[command](clients[channel], arg)
                    elif command == 'stop':
                        return
                    elif command == 'pause':
                        paused.add(arg)
                        result = True
                    elif command == 'resume':
                        paused.remove(arg)
                        result = True
                    elif command == 'switch':
                        result = owner.switch(arg)
                    elif command == 'rollback':
                        result = owner.switch(None, rollback=True)
                    elif command == 'expire':
                        # Advance only the spawned drill's review clock.
                        from types import SimpleNamespace
                        drill.time = SimpleNamespace(monotonic_ns=lambda: 2**63)
                        result = True
                    else:
                        raise AssertionError(command)
                except ValueError as exc:
                    result = {'denied': str(exc)}
                try:
                    channel.send_bytes(json.dumps(result).encode())
                except BrokenPipeError:
                    if channel is control:
                        return
                    if clients.pop(channel) == owner.writer:
                        owner.switch(None)


class Client:
    def __init__(self, pipe):
        self.pipe = pipe

    def send(self, command, arg=None):
        self.pipe.send_bytes(json.dumps([command, arg]).encode())

    def receive(self):
        assert self.pipe.poll(10), 'owner timed out'
        return json.loads(self.pipe.recv_bytes())

    def __call__(self, command, arg=None):
        self.send(command, arg)
        return self.receive()


@contextmanager
def connected(demo, crash=None):
    ctx = mp.get_context('spawn')
    with ExitStack() as stack:
        pairs = [ctx.Pipe() for _ in range(3)]
        for pair in pairs:
            for pipe in pair:
                stack.enter_context(pipe)
        admin, desktop, terminal = (Client(p[0]) for p in pairs)
        process = ctx.Process(target=_serve, args=(demo, *(p[1] for p in pairs), crash))
        process.start()
        for _, child in pairs:
            child.close()
        try:
            assert admin.pipe.poll(10) and admin.pipe.recv_bytes() == b'ready'
            yield admin, desktop, terminal
        finally:
            if crash in (None, 'hold') and process.is_alive():
                admin.send('stop')
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join()
        assert process.exitcode == {None: 0, 'hold': 0, 'before': 71, 'after': 72}[crash]


def test_partition_handoff_and_same_generation_race():
    with drill.disposable_project() as demo, connected(demo) as (admin, a, b):
        with pytest.raises(BlockingIOError), drill._owner(demo):
            pytest.fail('second owner admitted')
        store = demo.store
        baseline = store.journal.read_bytes()
        first = admin('switch', A)
        delayed = a('review', GATE)
        assert admin('pause', A)
        a.send('confirm', delayed)
        assert admin('switch', B) > first
        assert admin('resume', A)
        assert a.receive() == {'denied': 'fenced'}
        assert b('confirm', delayed) == {'denied': 'binding mismatch'}
        assert a('switch', A) == {'denied': 'client command denied'}
        admin('switch', A)
        assert a('confirm', delayed) == {'denied': 'fenced'}
        assert store.journal.read_bytes() == baseline
        active, standby = a('review', GATE), b('review', GATE)
        assert active['generation'] == standby['generation']
        for key, value in [('gate', OTHER), ('detail', 'different'), ('decision', 'approved'),
                           ('generation', first), ('project', 'elsewhere'), ('client', B)]:
            assert a('confirm', {**active, key: value}) == {'denied': 'binding mismatch'}
        before = store.read_snapshot().cursor
        b.send('confirm', standby)
        a.send('confirm', active)
        assert b.receive() == {'denied': 'fenced'}
        receipt = a.receive()
        assert a('confirm', active) == {'denied': 'reconcile first'}
        assert a('lookup', active) == receipt
        assert b('lookup', active) == {'denied': 'binding mismatch'}
        state = store.read_snapshot()
        assert state.cursor == before + 1 and not state.attempts
        assert list(state.decisions) == [receipt['record_id']]
        assert state.idempotency[active['operation_id']].actor == 'drill:desktop'
        admin('switch', B)
        assert b('confirm', b('review', OTHER))['status'] == 'committed'
        state = store.read_snapshot()
        assert len(state.decisions) == 2 and not state.attempts


def test_registry_mutation_excluded_inside_append():
    import fcntl

    with drill.disposable_project() as demo, connected(demo, 'hold') as (admin, a, _):
        store = demo.store
        admin('switch', A)
        request = a('review', GATE)
        a.send('confirm', request)
        assert admin.receive() == 'checked'
        try:
            lock = access.registry_path(store.root).parent / '.registry.lock'
            with lock.open('r+') as stream, pytest.raises(BlockingIOError):
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            admin.pipe.send_bytes(b'release')
        assert a.receive()['status'] == 'committed'
        access.revoke(store.root, drill.ISSUER, A, drill.PROJECT)
        assert a('lookup', request) == {'denied': 'revoked'}
        state = store.read_snapshot()
        assert len(state.decisions) == 1 and not state.attempts


def test_regrant_requires_new_writer_and_review():
    with drill.disposable_project() as demo, connected(demo) as (admin, a, _):
        store = demo.store
        baseline = store.journal.read_bytes()
        admin('switch', A)
        old = a('review', GATE)
        access.revoke(store.root, drill.ISSUER, A, drill.PROJECT)
        access.grant(store.root, drill.ISSUER, A, drill.PROJECT, 'approver')
        assert a('confirm', old) == {'denied': 'grant changed'}
        assert a('confirm', a('review', GATE)) == {'denied': 'grant changed'}
        admin('switch', A)
        assert a('confirm', old) == {'denied': 'fenced'}
        assert store.journal.read_bytes() == baseline
        assert a('confirm', a('review', GATE))['status'] == 'committed'


def test_revoked_queued_request_and_review_expiry():
    with drill.disposable_project() as demo:
        store = demo.store
        baseline = store.journal.read_bytes()
        with connected(demo) as (admin, a, b):
            admin('switch', A)
            delayed = a('review', GATE)
            admin('pause', A)
            a.send('confirm', delayed)
            access.revoke(store.root, drill.ISSUER, A, drill.PROJECT)
            admin('resume', A)
            assert a.receive() == {'denied': 'revoked'}
            assert a('lookup', delayed) == {'denied': 'revoked'}
            admin('switch', B)
            request = b('review', GATE)
            admin('expire')
            assert b('confirm', request) == {'denied': 'expired review'}
        with connected(demo) as (admin, a, b):
            assert admin('switch', A) == {'denied': 'revoked'}
            assert a('review', GATE) == {'denied': 'revoked'}
            assert b('review', GATE)['gate_ref'] == delayed['gate_ref']
        assert store.journal.read_bytes() == baseline


@pytest.mark.parametrize('crash', ['before', 'after'])
def test_restart_reconciliation_and_durable_rollback(crash):
    with drill.disposable_project() as demo:
        store = demo.store
        before = store.read_snapshot().cursor
        with connected(demo, crash) as (admin, a, b):
            generation = admin('switch', A)
            request = a('review', GATE)
            with pytest.raises(EOFError):
                a('confirm', request)
        state = store.read_snapshot()
        assert state.cursor == before + (crash == 'after')
        assert len(state.decisions) == (crash == 'after') and not state.attempts
        baseline = store.journal.read_bytes()
        key = request['operation_id']
        with connected(demo) as (admin, a, b):
            assert a('confirm', request) == {'denied': 'fenced'}
            assert admin('switch', A) > generation
            assert a('confirm', request) == {'denied': 'fenced'}
            pending = a('review', OTHER)
            admin('rollback')
            assert a('confirm', pending) == {'denied': 'fenced'}
            assert b('lookup', request) == {'denied': 'binding mismatch'}
            assert a('lookup', dict(request, detail='changed')) == {'denied': 'binding mismatch'}
            receipt = a('lookup', request)
            if crash == 'after':
                record = state.idempotency[key]
                assert receipt == dict(status='committed', operation_id=key, record_id=record.record_id)
                assert record.actor == 'drill:desktop' and record.intent_id == request['intent']
                assert record.payload['gate_id'] == GATE
                for field in ('revision_hash', 'decision', 'detail'):
                    assert record.payload[field] == request[field]
            else:
                assert receipt == dict(status='absent', operation_id=key)
                assert key not in state.idempotency
        with connected(demo) as (admin, a, b):
            assert a('lookup', request) == receipt
            assert a('lookup', pending)['status'] == 'unsubmitted'
            for client, name in ((a, A), (b, B)):
                assert admin('switch', name) == {'denied': 'read only'}
                fresh = client('review', OTHER)
                assert fresh['cursor'] == state.cursor
                assert client('confirm', fresh) == {'denied': 'fenced'}
        assert store.journal.read_bytes() == baseline
