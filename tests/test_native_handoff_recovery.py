import json
import secrets
import socket
from contextlib import ExitStack

import pytest

from ozagia import native_fencing as drill
from ozagia import native_handoff as recovery
from ozagia.core import access, project_registry
from scripts import native_handoff as tcp


A, B = drill.CLIENTS
GATE = 'review-source'


def _once(control, address, name, key, demo, gate, recover):
    assert address[0] == '127.0.0.1'
    sent = []
    with socket.create_connection(address, timeout=5) as sock, sock.makefile('rb') as stream:
        tcp._send(sock, [name, tcp._proof(key, tcp._read(stream), name)])
        assert tcp._read(stream) == 'connected'

        def rpc(op, arg):
            sent.append(op)
            tcp._send(sock, [op, arg])
            return tcp._read(stream)

        try:
            result = recovery._run(demo, name, gate, rpc, recover=recover)
        except EOFError:
            result = 'disconnected'
        except ValueError as exc:
            result = {'denied': str(exc)}
    control.send((sent, result))


def _launch(stack, demo, owner, keys, name=A, gate=GATE, *, recover=True):
    child = tcp._Peer(stack, _once, owner.ready, name, keys[name], demo, gate, recover)
    child.process.join(10)
    assert child.process.exitcode == 0
    return child.process.pid, *child.ready


def _drop(stack, demo):
    keys = {name: secrets.token_bytes(32) for name in drill.CLIENTS}
    owner = tcp._Peer(stack, tcp._serve, demo, keys)
    owner('switch', A)
    owner('drop', A)
    pid, sent, result = _launch(stack, demo, owner, keys, recover=False)
    assert sent == ['review', 'confirm'] and result == 'disconnected'
    return pid, owner, keys


def test_replacement_uses_only_disk_and_lookup_after_lost_reply():
    with drill.disposable_project() as demo:
        before = demo.store.read_snapshot().cursor
        with ExitStack() as stack:
            original, owner, keys = _drop(stack, demo)
            baseline = demo.store.journal.read_bytes()
            owner('switch', B)
            replacement, sent, receipt = _launch(stack, demo, owner, keys)
            assert replacement != original and sent == ['lookup']
            state = demo.store.read_snapshot()
            assert state.cursor == before + 1 and not state.attempts
            record, = state.decisions.values()
            assert record.actor == 'drill:desktop'
            assert receipt['status'] == 'committed' and receipt['record_id'] == record.record_id
            assert state.idempotency[receipt['operation_id']].record_id == record.record_id
            owner('rollback')
        with ExitStack() as stack:
            keys = {name: secrets.token_bytes(32) for name in drill.CLIENTS}
            owner = tcp._Peer(stack, tcp._serve, demo, keys)
            assert owner('switch', A) == {'denied': 'read only'}
            assert _launch(stack, demo, owner, keys)[1:] == (['lookup'], receipt)
        assert demo.store.journal.read_bytes() == baseline


def test_changed_scope_and_corrupt_checkpoint_fail_closed():
    with drill.disposable_project() as demo, ExitStack() as stack:
        _, owner, keys = _drop(stack, demo)
        baseline = demo.store.journal.read_bytes()
        path = demo.root / f'{A}.pending'
        assert path.stat().st_mode & 0o777 == 0o600
        saved = path.read_bytes()
        assert _launch(stack, demo, owner, keys, B)[1:] == (
            [], {'denied': 'missing or invalid checkpoint'})
        (demo.root / f'{B}.pending').write_bytes(saved)
        denied = ([], {'denied': 'checkpoint scope changed'})
        assert _launch(stack, demo, owner, keys, B)[1:] == denied
        assert _launch(stack, demo, owner, keys, gate='check-tests')[1:] == denied
        data = json.loads(saved)
        data['request']['detail'] = 'changed'
        path.write_text(drill._canonical(data))
        assert _launch(stack, demo, owner, keys)[1:] == (['lookup'], {'denied': 'binding mismatch'})
        path.write_bytes(saved[:10])
        _, sent, result = _launch(stack, demo, owner, keys)
        assert not sent and 'denied' in result
        path.write_bytes(saved)
        access.revoke(demo.store.root, drill.ISSUER, A, drill.PROJECT)
        assert _launch(stack, demo, owner, keys)[1:] == denied
        access.grant(demo.store.root, drill.ISSUER, A, drill.PROJECT, 'approver')
        assert _launch(stack, demo, owner, keys)[1:] == denied
        assert path.read_bytes() == saved and demo.store.journal.read_bytes() == baseline


def test_interruption_before_send_cannot_replay_or_overwrite():
    with drill.disposable_project() as demo, drill._owner(demo) as owner:
        owner.switch(A)
        baseline = demo.store.journal.read_bytes()

        def interrupt(op, arg):
            if op == 'review':
                return owner.review(A, arg)
            assert op == 'confirm' and (demo.root / f'{A}.pending').exists()
            raise EOFError

        with pytest.raises(EOFError):
            recovery._run(demo, A, GATE, interrupt, recover=False)

        def lookup(op, arg):
            assert op == 'lookup'
            return owner.reconcile(A, arg)

        with pytest.raises(ValueError, match='checkpoint exists'):
            recovery._run(demo, A, GATE, lookup, recover=False)
        assert recovery._run(demo, A, GATE, lookup, recover=True)['status'] == 'unsubmitted'

        def changed_during_lookup(op, arg):
            receipt = lookup(op, arg)
            project_registry.archive_project(demo.root, drill.PROJECT)
            project_registry.restore_project(demo.root, drill.PROJECT)
            return receipt

        with pytest.raises(ValueError, match='scope changed'):
            recovery._run(demo, A, GATE, changed_during_lookup, recover=True)
        with pytest.raises(ValueError, match='scope changed'):
            recovery._run(demo, A, GATE, lookup, recover=True)
        assert demo.store.journal.read_bytes() == baseline
