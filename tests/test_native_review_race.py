import multiprocessing
import os
import ssl
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from ozagia.native_forge import Ledger, Package
from ozagia.native_forge_tls import _prepare
from ozagia.native_review_race import FixturePeer, listen
from ozagia.native_review_workspace import ReviewWorkspace


def _worker(pipe, actor, directory, barrier):
    with pipe:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_cert_chain(directory / 'clientAuth.crt', directory / 'clientAuth.key')
        tls.load_verify_locations(cafile=directory / 'serverAuth.crt')
        peer = FixturePeer(actor, *pipe.recv(), tls)
        pipe.send(os.getpid())
        while command := pipe.recv():
            race, method, args, kwargs = command
            if race:
                barrier.wait(timeout=10)
            try:
                pipe.send(getattr(peer, method)(*args, **kwargs))
            except (PermissionError, ValueError) as error:
                pipe.send(error)


def _stop(process, pipe):
    with pipe:
        if process.is_alive():
            try:
                pipe.send(None)
            except BrokenPipeError:
                pass
        process.join(5)
        if process.is_alive():
            process.kill()
            process.join()
        assert process.exitcode == 0


def _receive(pipe):
    assert pipe.poll(15), 'review worker timed out'
    return pipe.recv()


@pytest.fixture
def rehearsal(tmp_path):
    ctx = multiprocessing.get_context('spawn')
    barrier = ctx.Barrier(2)
    with ExitStack() as stack:
        workspace = ReviewWorkspace(stack)
        workspace.open('clients')
        peers = {}
        pids = {os.getpid()}
        for name in ('ada', 'ada2', 'bea', 'cy', 'ci', 'host', 'host2'):
            actor = name.rstrip('2')
            with TemporaryDirectory(dir=tmp_path) as tmp:
                directory = Path(tmp)
                server, _ = _prepare(directory)
                (directory / 'serverAuth.key').unlink()
                address = listen(stack, workspace, actor, server)
                pipe, child = ctx.Pipe()
                with child:
                    process = ctx.Process(target=_worker, args=(child, actor, directory, barrier))
                    process.start()
                stack.callback(_stop, process, pipe)
                pipe.send(address)
                pid = _receive(pipe)
                assert pid == process.pid and pid not in pids
                pids.add(pid)
                peers[name] = pipe

        def call(name, method, *args, **kwargs):
            pipe = peers[name]
            pipe.send((False, method, args, kwargs))
            result = _receive(pipe)
            if isinstance(result, Exception):
                raise result
            return result

        def race(left, right, method, *args, **kwargs):
            for name, extra in (left, right):
                peers[name].send((True, method, args + extra, kwargs))
            return [_receive(peers[name]) for name, _ in (left, right)]

        yield workspace.root, call, race


def _winner(results, refusal):
    loser, = [i for i, value in enumerate(results) if isinstance(value, ValueError)]
    assert str(results[loser]) == refusal
    assert isinstance(results[1 - loser], str)
    return 1 - loser


def test_authenticated_revision_race(rehearsal):
    root, call, race = rehearsal
    key = 'file:README.md'
    state = call('bea', 'view')
    original, = state['items']
    point = original['point']
    old_check = state['checks'][original['id']]['point']
    before, = call('cy', 'diff', point)
    thread = call('cy', 'comment', point, key, 16, 22, 'Which apples?', request_id='a' * 32)
    assert call('cy', 'comment', point, key, 16, 22, 'Which apples?', request_id='a' * 32) == thread
    assert thread['quote'] == 'apples' and thread['revision'] == before['after']['revision']
    approved = call('bea', 'review', point, approve=True, check=old_check)
    rejected = call('cy', 'review', approved, approve=False)
    base = state['base']
    texts = ('Collect ripe apples.', 'Pick red apples.')
    with pytest.raises(PermissionError):
        call('ci', 'revise', base, rejected, texts[0])
    with pytest.raises(PermissionError):
        call('ada', 'fixture_check', rejected)
    with pytest.raises(ValueError, match='invalid instruction'):
        call('ada', 'revise', base, rejected, 'two\nlines')
    results = race(('ada', (texts[0],)), ('ada2', (texts[1],)), 'revise', base, rejected)
    winner = _winner(results, 'expected latest author revision')
    revised = results[winner]
    state = call('cy', 'view')
    old, new = state['items']
    assert old['status'] == 'rejected' and old['votes'] == ['bea']
    assert state['threads'] == [dict(thread, key=key, proposal=old['id'], outdated=True)]
    assert new['point'] == revised and new['votes'] == [] and new['status'] == 'open'
    desired = new['value']['desired']
    assert desired['replaces'] == rejected and desired['base'] == base
    assert new['id'] not in state['checks']
    after, = call('bea', 'diff', revised)
    expected = f'Harvest\n{texts[winner]}\n'
    assert after['after']['text'] == expected
    assert after['after']['revision'] != thread['revision']
    with pytest.raises(ValueError, match='latest author revision'):
        call('ada', 'revise', base, rejected, texts[winner])
    with pytest.raises(ValueError, match='stale decision'):
        call('cy', 'reply', rejected, key, thread['id'], 'late reply')
    with pytest.raises(ValueError, match='stale decision'):
        call('ci', 'fixture_check', rejected)
    with pytest.raises(ValueError, match='stale decision'):
        call('bea', 'review', rejected, approve=True, check=old_check)
    with pytest.raises(ValueError, match='missing current check'):
        call('cy', 'review', revised, approve=True, check=old_check)
    assert call('host', 'view') == state

    check = call('ci', 'fixture_check', revised, request_id='b' * 32)
    assert call('ci', 'fixture_check', revised, request_id='b' * 32) == check
    assert check['decision'] == revised and check['generation'] == desired['generation']
    assert check['actor'] == 'ci' and check['evidence'] == 'fixture:readme-check'
    assert check['point'] != old_check and check['passed']
    with pytest.raises(ValueError, match='stale check'):
        call('bea', 'review', revised, approve=True, check=old_check)
    votes = race(('bea', ()), ('cy', ()), 'review', revised, approve=True, check=check['point'])
    first = _winner(votes, 'stale decision')
    reviewers = ('bea', 'cy')
    remaining = reviewers[1 - first]
    latest = call(remaining, 'view')['items'][-1]
    assert latest['point'] == votes[first] and latest['votes'] == [reviewers[first]]
    with pytest.raises(PermissionError):
        call(reviewers[first], 'review', latest['point'], approve=True, check=check['point'])
    with pytest.raises(ValueError, match='stale decision'):
        call('host', 'integrate', latest['point'])
    decision = call(remaining, 'review', latest['point'], approve=True, check=check['point'])
    receipt, other = race(('host', ()), ('host2', ()), 'integrate', decision)
    assert receipt == other == call('host', 'integrate', decision)
    assert receipt['decision'] == decision and receipt['check'] == check['point']
    final = call('bea', 'view')
    assert final['receipts'] == {new['id']: receipt}
    assert final['items'][-1]['status'] == 'accepted'
    assert sorted(final['items'][-1]['votes']) == ['bea', 'cy']
    assert final['base'] == desired['generation']

    events = Ledger(root / 'review.db').feed()
    assert [e['kind'] for e in events if e['scope'] == 'evidence'] == [
        'check', 'discussion', 'check', 'integration']
    assert [e['ref']['id'] for e in events if e['scope'] == 'forge'] == [
        'rule', 'target', *[old['id']] * 3, *[new['id']] * 3, 'target']
    assert {p.name for p in root.glob('*.ozma')} == {
        'source.ozma', old['id'] + '.ozma', new['id'] + '.ozma', receipt['output']}
    with Package.open(root / receipt['output']) as pack:
        pack.verify(expected=desired['generation'])
        assert pack.resolve(key, at=pack.head).read(0, 8192) == expected.encode()
