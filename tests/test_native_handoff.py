import os
import secrets
from contextlib import ExitStack

from ozagia import native_fencing as drill
from scripts import native_handoff as tcp

A, B = drill.CLIENTS
GATE, OTHER = 'review-source', 'check-tests'
FENCED = {'denied': 'fenced'}
MISMATCH = {'denied': 'binding mismatch'}


def test_identity_requires_own_key_before_writer_connects():
    with drill.disposable_project() as demo, ExitStack() as stack:
        baseline = demo.store.journal.read_bytes()
        keys = {name: secrets.token_bytes(32) for name in drill.CLIENTS}
        admin = tcp._Peer(stack, tcp._serve, demo, keys)
        assert admin.ready[0] == '127.0.0.1'
        admin('switch', A)
        impostor = tcp._Peer(stack, tcp._client, admin.ready, A, keys[B])
        assert impostor.ready == 'authentication failed'
        a = tcp._Peer(stack, tcp._client, admin.ready, A, keys[A])
        assert a('review', GATE)['client'] == A
        assert demo.store.journal.read_bytes() == baseline


def test_connected_handoff_fences_delayed_and_standby_clients():
    with drill.disposable_project() as demo, tcp.connected(demo) as (admin, a, b):
        assert len({os.getpid(), *(p.process.pid for p in (admin, a, b))}) == 4
        store = demo.store
        baseline = store.journal.read_bytes()
        first = admin('switch', A)
        delayed = a('review', GATE)
        assert delayed['generation'] == first
        for command in ('switch', 'rollback', 'drop'):
            assert b(command, B) == {'denied': 'client command denied'}
        assert admin('pause', A)
        a.send('confirm', delayed)  # Child has completed sendall before switch.
        second = admin('switch', B)
        assert second > first
        assert admin('pause', None)
        assert a.receive() == FENCED
        assert b('confirm', delayed) == MISMATCH
        assert admin('switch', A) > second
        assert a('confirm', delayed) == FENCED
        generation = admin('switch', B)
        standby, active = a('review', GATE), b('review', GATE)
        assert active['generation'] == standby['generation'] == generation
        assert a('confirm', standby) == FENCED
        assert b('confirm', dict(active, client=A)) == MISMATCH
        assert store.journal.read_bytes() == baseline
        receipt = b('confirm', active)
        assert receipt['status'] == 'committed'
        assert a('lookup', active) == MISMATCH
        state = store.read_snapshot()
        assert state.cursor == active['cursor'] + 1 and not state.attempts
        assert list(state.decisions) == [receipt['record_id']]
        assert state.idempotency[active['operation_id']].actor == 'drill:terminal'


def test_lost_reply_reconnect_readback_and_persistent_rollback():
    with drill.disposable_project() as demo:
        store = demo.store
        with tcp.connected(demo) as (admin, a, b):
            generation = admin('switch', A)
            request = a('review', GATE)
            assert admin('drop', A)
            assert a('confirm', request) == 'disconnected'
            assert a.receive() == 'connected'
            state = store.read_snapshot()
            assert state.cursor == request['cursor'] + 1 and not state.attempts
            key = request['operation_id']
            record = state.idempotency[key]
            assert list(state.decisions) == [record.record_id]
            assert record.actor == 'drill:desktop' and record.payload['gate_id'] == GATE
            baseline = store.journal.read_bytes()
            assert b('lookup', request) == MISMATCH
            assert a('lookup', dict(request, detail='changed')) == MISMATCH
            receipt = a('lookup', request)
            assert receipt == dict(status='committed', operation_id=key, record_id=record.record_id)
            assert a('confirm', request) == FENCED
            assert admin('switch', B) > generation + 1
            pending = b('review', OTHER)
            assert admin('rollback') > pending['generation']
            assert b('confirm', pending) == FENCED
            assert a('lookup', request) == receipt
        with tcp.connected(demo) as (admin, a, b):
            for name, peer in ((A, a), (B, b)):
                assert admin('switch', name) == {'denied': 'read only'}
                assert peer('confirm', peer('review', OTHER)) == FENCED
            assert b('lookup', pending)['status'] == 'unsubmitted'
            assert a('lookup', request) == receipt
        assert store.journal.read_bytes() == baseline
