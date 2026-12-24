import os
import socket
import stat
import subprocess
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from select import select
from threading import Event
from types import SimpleNamespace

import pytest

from ozagia import native_feed_server as server
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, archive_project
from ozagia.native_code_capture import Activity
from ozagia.native_feed import Feed, Stream

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux peer credentials')


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    add_project(tmp_path, 'demo', 'Demo', root)
    store = OutcomeStore(root)
    store.submit_intent('private prompt', intent_id='private-intent')
    store.link_project('private-intent', 'demo')
    store.add_work('private-intent', 'private title', work_id='private-work')
    store.submit_intent('private unrelated', intent_id='other')
    store.start_attempt('private-intent', 'private-work', attempt_id='private-try', worker_ref='private worker')
    return store, Feed(tmp_path / 'feed', 'demo')


@contextmanager
def running(owner, feed):
    command = [sys.executable, '-m', 'ozagia.native_feed_server', '--root', str(owner),
               '--project', feed.project, '--socket', str(feed.path), '--interval', '0.1']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 5
            while not feed.path.is_socket():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                out, err = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
            assert not out and b'private prompt' not in err


def test_owner_journal_to_stream_then_revoke(project, tmp_path):
    store, feed = project
    view = SimpleNamespace(activity=Activity('', (), ()), activity_notice='', activity_refused=False)
    with running(tmp_path, feed) as process, closing(Stream(feed)) as stream:
        assert stat.S_IMODE(feed.path.stat().st_mode) == 0o600
        changed, view.activity, view.activity_notice, refused = stream.read(view, True)
        assert changed and not refused and view.activity.revision == 1
        first, = view.activity.samples
        assert first.state == first.worker_state == 'running'
        store.add_work('other', 'private unrelated work', work_id='unlinked')
        assert not select([stream.sock], [], [], 0.3)[0]
        store.finish_attempt('private-intent', 'private-try', 'failed', detail='private fault')
        changed, view.activity, view.activity_notice, refused = stream.read(view, True)
        assert changed and not refused and view.activity.revision == 2
        assert [s.state for s in view.activity.samples] == ['running', 'terminal']
        assert view.activity.samples[-1].worker_state == 'idle'
        assert view.activity.samples[-1].worker == first.worker
        with socket.socket(socket.AF_UNIX) as second, feed.endpoint() as (fd, _):
            second.settimeout(2)
            second.connect(f'/proc/self/fd/{fd}')
            raw = second.recv(65536)
            assert b'private' not in raw and b'"revision":2' in raw
            archive_project(tmp_path, 'demo')
            assert process.wait(timeout=5) != 0
            assert not second.recv(1)
        assert not feed.path.exists()
        _, cached, _, refused = stream.read(view, True)
        assert refused and cached == view.activity
    assert not (tmp_path / '.ozagia/studio').exists()


def test_termination_and_collision(project, tmp_path):
    _, feed = project
    with running(tmp_path, feed) as process:
        with pytest.raises(OSError):
            server.serve(tmp_path, feed)
        assert feed.path.is_socket()
    assert process.returncode == 0 and not feed.path.exists()


def test_racing_projection_retries_without_sending_cached_frame(project, tmp_path, monkeypatch):
    store, feed = project
    stop = Event()
    original = server.studio_feed._graph
    calls = []
    polls = []

    def graph(*args):
        calls.append(1)
        if len(calls) == 2:
            store.finish_attempt('private-intent', 'private-try', 'failed')
            raise ValueError('project is unavailable or snapshot is stale')
        return original(*args)

    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(1)

        def advance(interval):
            polls.append(interval)
            if len(polls) == 1:
                with feed.endpoint() as (fd, _):
                    peer.connect(f'/proc/self/fd/{fd}')
            elif len(polls) == 2:
                assert not select([peer], [], [], 0)[0]
            elif len(polls) == 3:
                data = peer.recv(65536)
                assert b'"revision":2' in data and b'"state":"idle"' in data
            else:
                assert not select([peer], [], [], 0)[0]
                stop.set()

        monkeypatch.setattr(server.studio_feed, '_graph', graph)
        monkeypatch.setattr(server, 'monotonic', lambda: 10)
        monkeypatch.setattr(stop, 'wait', advance)
        server.serve(tmp_path, feed, stop=stop)
    assert len(calls) == 3


def test_stable_projection_failure_stops(project, tmp_path, monkeypatch):
    _, feed = project

    def fail(*args):
        raise ValueError('unavailable')

    monkeypatch.setattr(server.studio_feed, '_graph', fail)
    with pytest.raises(ValueError, match='unavailable'):
        server.serve(tmp_path, feed)
    assert not feed.path.exists()


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_journal_through_producer_to_qt(project, tmp_path, monkeypatch):
    from ozagia.native_workspace import local_workspace, run_native
    store, feed = project
    with running(tmp_path, feed), ExitStack() as stack:
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'example.py').write_text('def price(): return 10\n')
        args = SimpleNamespace(root=tmp_path, project='demo', source=['example.py'], worker_feed=feed.path,
                               feed_project='demo', agent_service=None, pack=None, recording=None,
                               symbol=None, direction=None, baseline=None)
        ws = local_workspace(stack, args)
        ws.browse('code')
        for label in ('Worker timeline', 'Watch worker timeline'):
            ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))
        assert run_native(ws, keys=iter(['wait-refresh', 'render']))['surface'] == 'qt'
        assert 'running' in str(ws.current) and 'private' not in str(ws.current)
        store.finish_attempt('private-intent', 'private-try', 'failed', detail='private error')
        run_native(ws, keys=iter(['wait-refresh', 'render']))
        assert 'idle' in str(ws.current) and 'private' not in str(ws.current)
        archive_project(tmp_path, 'demo')
        assert 'unavailable' in ws.tick()['title']


def test_reader_bound_and_input_disconnect(project, tmp_path):
    _, feed = project
    with running(tmp_path, feed), ExitStack() as stack:
        def connect():
            peer = stack.enter_context(socket.socket(socket.AF_UNIX))
            peer.settimeout(2)
            with feed.endpoint() as (fd, _):
                peer.connect(f'/proc/self/fd/{fd}')
            return peer

        peers = [connect() for _ in range(server.MAX_READERS)]
        assert all(peer.recv(65536) for peer in peers)
        assert not connect().recv(1)
        peers[0].sendall(b'input')
        try:
            assert not peers[0].recv(1)
        except ConnectionResetError:
            pass
        assert connect().recv(65536)


@pytest.mark.parametrize('change', ['replace', 'chmod', 'revoke', 'parent'])
def test_access_change_stops_without_unlinking_replacement(project, tmp_path, change):
    _, feed = project
    with running(tmp_path, feed) as process:
        if change == 'replace':
            feed.path.unlink()
            feed.path.write_text('replacement')
        elif change == 'chmod':
            feed.path.chmod(0o666)
        elif change == 'revoke':
            feed.path.chmod(0)
        else:
            tmp_path.chmod(0o755)
        assert process.wait(timeout=5) != 0
    if change == 'replace':
        assert feed.path.read_text() == 'replacement'
    else:
        assert not feed.path.exists()


def test_refuse_unsafe_names_and_limits(project, tmp_path, monkeypatch):
    _, feed = project
    link = tmp_path / 'link'
    link.symlink_to(tmp_path)
    with pytest.raises(OSError):
        server.serve(tmp_path, Feed(link / 's', 'demo'))
    for interval in (float('nan'), 0, 11):
        with pytest.raises(ValueError):
            server.serve(tmp_path, feed, interval=interval)
    monkeypatch.setattr(server, 'MAX_LINE', 100)
    with pytest.raises(ValueError, match='limits'):
        server.serve(tmp_path, feed)
    assert not feed.path.exists()
    tmp_path.chmod(0o755)
    with pytest.raises(PermissionError):
        server.serve(tmp_path, feed)
    assert not feed.path.exists()
