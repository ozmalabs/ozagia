import os
import secrets
from contextlib import ExitStack

from ozagia import native_fencing as drill
from ozagia.core import access
from ozagia.native_handoff_partition import _relay
from scripts import native_handoff as tcp


def test_partition_revoke_handoff_and_recover_without_dispatch():
    desktop, terminal = drill.CLIENTS
    gate = 'review-source'
    revoked = {'denied': 'revoked'}
    fenced = {'denied': 'fenced'}
    with drill.disposable_project() as demo, ExitStack() as stack:
        store = demo.store
        baseline = store.journal.read_bytes()
        keys = {name: secrets.token_bytes(32) for name in drill.CLIENTS}
        owner = tcp._Peer(stack, tcp._serve, demo, keys)
        link_a, link_b = [tcp._Peer(stack, _relay, owner.ready) for _ in drill.CLIENTS]
        a = tcp._Peer(stack, tcp._client, link_a.ready, desktop, keys[desktop])
        b = tcp._Peer(stack, tcp._client, link_b.ready, terminal, keys[terminal])
        assert a.ready == b.ready == 'connected'
        peers = owner, link_a, link_b, a, b
        assert len({os.getpid(), *(p.process.pid for p in peers)}) == 6

        first = owner('switch', desktop)
        lost = a('review', gate)
        assert lost['generation'] == first
        assert link_a('cut', 'request') == 'armed'
        a.send('confirm', lost)
        assert link_a.receive() == ('isolated', 'request')
        access.revoke(store.root, drill.ISSUER, desktop, drill.PROJECT)
        assert owner('switch', desktop) == revoked
        second = owner('switch', terminal)
        assert second > first
        active = b('review', gate)
        assert active['generation'] == second
        assert store.journal.read_bytes() == baseline

        assert link_b('cut', 'reply') == 'armed'
        b.send('confirm', active)
        assert link_b.receive() == ('isolated', 'reply')
        committed = store.journal.read_bytes()
        state = store.read_snapshot()
        record, = state.decisions.values()
        assert record.actor == 'drill:terminal' and record.payload['gate_id'] == gate
        assert record.payload['decision'] == 'rejected'
        assert state.cursor == lost['cursor'] + 1 and not state.attempts
        assert lost['operation_id'] not in state.idempotency
        assert state.idempotency[active['operation_id']].record_id == record.record_id

        assert link_a('heal') == 'healed'
        assert a.receive() == 'disconnected' and a.receive() == 'connected'
        assert a('lookup', lost) == a('confirm', lost) == revoked
        assert a('review', 'check-tests') == revoked
        access.grant(store.root, drill.ISSUER, desktop, drill.PROJECT, 'approver')
        assert owner('switch', desktop) > second
        assert a('lookup', lost) == dict(status='unsubmitted', operation_id=lost['operation_id'])
        assert a('confirm', lost) == fenced
        assert a('lookup', active) == {'denied': 'binding mismatch'}
        pending = a('review', 'check-tests')

        assert link_b('heal') == 'healed'
        assert b.receive() == 'disconnected' and b.receive() == 'connected'
        receipt = dict(status='committed', operation_id=active['operation_id'],
                       record_id=record.record_id)
        assert b('lookup', active) == receipt
        assert b('confirm', active) == fenced
        assert owner('switch', terminal) > pending['generation']
        assert owner('switch', desktop) > pending['generation']
        assert a('confirm', pending) == fenced
        assert a('lookup', pending)['status'] == 'unsubmitted'
        assert store.journal.read_bytes() == committed
        assert not store.read_snapshot().attempts
