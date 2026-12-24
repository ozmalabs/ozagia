import os
import socket
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_native_code_refresh import snapshot
from test_native_selection import select

from ozagia import native_feed
from ozagia.native_workspace import local_workspace, main, run_native

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux peer credentials')


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('sample.py').write_text('def apple(): pass\n')
    args = SimpleNamespace(root=None, pack=None, source=['sample.py'], symbol=None, direction=None,
                           baseline=None, recording=None, worker_feed=tmp_path / 's', feed_project='demo')
    with ExitStack() as stack:
        ws = local_workspace(stack, args)
        ws.browse('code')
        yield ws


def listen():
    server = socket.socket(socket.AF_UNIX)
    server.bind('s')
    os.chmod('s', 0o600)
    server.listen(1)
    server.settimeout(2)
    return server


def watch(ws):
    select(ws, 'Worker timeline')
    select(ws, 'Watch worker timeline')
    return ws.controllers['code'].worker


def check(ws, worker):
    assert ws.tick() is None
    worker.job.result(timeout=2)
    return ws.tick()


@pytest.fixture
def connected(workspace):
    with listen() as server:
        worker = watch(workspace)
        assert check(workspace, worker) is None
        peer, _ = server.accept()
        with peer:
            peer.settimeout(2)
            yield workspace, worker, peer


def line(*args, **kwargs):
    return (snapshot(*args, **kwargs) + '\n').encode()


def test_fragmented_burst_idle_stop_and_no_client_data(connected):
    ws, worker, peer = connected
    old = ws.frame
    peer.sendall(line(3)[:50])
    assert check(ws, worker) is None and ws.frame is old
    peer.sendall(line(3)[50:] + line(4, 'failed'))
    page = check(ws, worker)
    assert 'through r4' in page['title'] and 'failed' in str(page) and 'private' not in str(page)
    assert '2 observed' in page['title']
    with pytest.raises(ValueError):
        ws.open(old.handles[0])
    assert check(ws, worker) is None
    peer.sendall(line(5))
    ws.tick()
    worker.job.result(timeout=2)
    select(ws, 'Stop watching')
    assert peer.recv(1) == b'' and worker.stream is None
    assert ws.tick() is None and 'through r4' in ws.current['title']


@pytest.mark.parametrize('bad,reason', [
    (line(5), 'gap'), (line(2), 'rollback'), (line(3, 'failed'), 'conflicting'),
    (line(4, generation=2), 'mismatch'), (line(4, project='other'), 'mismatch'),
    (line(4).replace(b'false', b'true'), 'invalid'), (b'\xff\n', 'invalid'),
    (line(4) + line(6), 'gap'), (b'{"graph": [], "graph": {}}\n', 'invalid')])
def test_refusal_keeps_published_cursor(connected, bad, reason):
    ws, worker, peer = connected
    peer.sendall(line(3))
    check(ws, worker)
    peer.sendall(bad)
    title = check(ws, worker)['title']
    assert reason in title and 'through r3' in title and worker.stream is None
    assert ws.tick() is None and worker.job is None


@pytest.mark.parametrize('action', ['back', 'revoke', 'close'])
def test_discard_completed_read(connected, action):
    ws, worker, peer = connected
    peer.sendall(line(1, 'failed'))
    ws.tick()
    worker.job.result(timeout=2)
    if action == 'revoke':
        def revoke():
            raise PermissionError
        ws.guard = revoke
        assert 'unavailable' in ws.tick()['title']
    elif action == 'close':
        worker.close()
    else:
        ws.back()
    assert worker.stream is None and peer.recv(1) == b''
    assert 'failed' not in str(ws.current)


@pytest.mark.parametrize('change', ['socket', 'parent', 'link', 'replace', 'disconnect', 'limit'])
def test_recheck_trust_and_bounds(connected, change, monkeypatch):
    ws, worker, peer = connected
    if change == 'socket':
        os.chmod('s', 0o666)
    elif change == 'parent':
        os.chmod('.', 0o755)
    elif change == 'link':
        os.rename('s', 'old')
        os.symlink('old', 's')
    elif change == 'replace':
        os.unlink('s')
        listen().close()
    elif change == 'disconnect':
        peer.close()
    else:
        monkeypatch.setattr(native_feed, 'MAX_LINE', 32)
        peer.sendall(b'x' * 33)
    assert 'unavailable' in check(ws, worker)['title'] and worker.stream is None


def test_bounded_window(connected, monkeypatch):
    ws, worker, peer = connected
    monkeypatch.setattr(native_feed, 'MAX_SAMPLES', 2)
    peer.sendall(line(1) + line(2) + line(3))
    assert '2 observed' in check(ws, worker)['title']
    assert [s.revision for s in ws.controllers['code'].controller.activity.samples] == [2, 3]


def test_reconnect_requires_missing_revision(workspace):
    ws = workspace
    with listen() as server:
        worker = watch(ws)
        for revision, expected in [(2, 'through r2'), (4, 'gap'), (3, 'through r3')]:
            worker.retry = 0
            assert check(ws, worker) is None
            peer, _ = server.accept()
            with peer:
                peer.sendall(line(revision))
                assert expected in check(ws, worker)['title']
            if revision == 2:
                assert 'unavailable' in check(ws, worker)['title']


def test_cli_does_not_connect_on_initial_view(workspace, capsys):
    with listen() as server:
        main(['--source', 'sample.py', '--worker-feed', str(Path.cwd() / 's'), '--feed-project', 'demo', '--json'])
        assert 'Worker timeline' in capsys.readouterr().out
        server.setblocking(False)
        with pytest.raises(BlockingIOError):
            server.accept()


@pytest.mark.parametrize('args', [['--worker-feed', '/s'], ['--feed-project', 'demo'],
                                  ['--worker-feed', 's', '--feed-project', 'demo'],
                                  ['--worker-feed', '/s', '--feed-project', 'demo', '--recording', 'r']])
def test_cli_requires_explicit_selection(args):
    with pytest.raises(SystemExit) as error:
        main(['--source', 'sample.py', '--json', *args])
    assert error.value.code == 2


@pytest.mark.parametrize('qt', [False, True])
def test_separate_producer(workspace, qt):
    if qt and os.getenv('OZAGIA_NATIVE_TEST') != '1':
        pytest.skip('needs Qt')
    program = '''
import os, socket, sys
with socket.socket(socket.AF_UNIX) as server:
    server.bind('s')
    os.chmod('s', 0o600)
    server.listen(1)
    print('ready', flush=True)
    server.settimeout(10)
    peer, _ = server.accept()
    with peer:
        peer.settimeout(10)
        peer.sendall(sys.argv[1].encode())
        assert peer.recv(1) == b''
'''
    with subprocess.Popen([sys.executable, '-c', program, snapshot(8, 'failed') + '\n'],
                          stdout=subprocess.PIPE) as producer:
        assert producer.stdout.readline() == b'ready\n'
        ws = workspace
        if qt:
            watch(ws)
            run_native(ws, keys=iter(['wait-refresh', 'render']))
            select(ws, 'Stop watching')
        else:
            select(ws, 'Refresh worker timeline')
            ws.controllers['code'].worker.job.result(timeout=3)
            ws.tick()
        assert 'through r8' in ws.current['title'] and 'failed' in str(ws.current)
        assert 'private' not in str(ws.current)
        assert producer.wait(timeout=2) == 0
