import os
import sys
from contextlib import ExitStack
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace

import pytest
from test_native_code_refresh import snapshot
from test_native_selection import select

from ozagia import native_code, native_timeline_worker
from ozagia.native_workspace import local_workspace, run_native


@pytest.fixture
def workspace(tmp_path, monkeypatch, request):
    monkeypatch.chdir(tmp_path)
    Path('source.py').write_text('pass')
    recording = Path(getattr(request, 'param', 'feed'))
    recording.parent.mkdir(exist_ok=True)
    recording.write_text(snapshot(3))
    args = SimpleNamespace(root=None, pack=None, source=['source.py'], symbol=None,
                           direction=None, baseline=None, recording=recording)
    with ExitStack() as stack:
        ws = local_workspace(stack, args)
        ws.browse('code')
        yield ws


@pytest.fixture
def slow(workspace, monkeypatch):
    started, release = Event(), Event()
    calls = []
    read = native_code._read_selected

    def blocked(path, limit):
        calls.append((get_ident(), path, limit))
        started.set()
        assert release.wait(5)
        return read(path, limit)

    monkeypatch.setattr(native_code, '_read_selected', blocked)
    Path('feed').write_text(snapshot(4, 'failed'))
    worker = workspace.controllers['code'].worker
    try:
        yield started, release, calls, worker
    finally:
        release.set()
        if worker.job:
            worker.job.result(timeout=2)


@pytest.mark.parametrize('manual', [True, False])
def test_slow_read_is_single_flight_and_only_tick_publishes(workspace, slow, manual):
    started, release, calls, worker = slow
    if manual:
        page = select(workspace, 'Refresh worker timeline')
        assert 'Refreshing' in page['title'] and page['watching']
    else:
        select(workspace, 'Worker timeline')
        select(workspace, 'Watch worker timeline')
        assert workspace.tick() is None
    assert started.wait(2)
    frame = workspace.frame
    for _ in range(30):
        assert workspace.tick() is None
    assert not release.is_set() and workspace.frame is frame
    release.set()
    worker.job.result(timeout=2)
    assert workspace.frame is frame and 'failed' not in str(workspace.current)
    page = workspace.tick()
    assert 'failed' in str(page) and 'private' not in str(page)
    assert page.get('watching', False) == (not manual)
    (thread, path, limit), = calls
    assert thread != get_ident() and (path, limit) == (Path('feed'), native_code.MAX_CAPTURE)
    with pytest.raises(ValueError):
        workspace.open(frame.handles[0])


@pytest.mark.parametrize('leave', ['stop', 'assignment', 'back'])
def test_departure_discards_result_even_after_return(workspace, slow, leave):
    started, release, calls, worker = slow
    select(workspace, 'Worker timeline')
    select(workspace, 'Watch worker timeline')
    workspace.tick()
    assert started.wait(2)
    if leave == 'stop':
        select(workspace, 'Stop watching')
        resume = 'Watch worker timeline'
    elif leave == 'assignment':
        workspace.open(workspace.current['rows'][0]['id'])
        resume = None
    else:
        workspace.back()
        resume = 'Worker timeline'
    assert workspace.tick() is None
    if resume:
        select(workspace, resume)
    else:
        workspace.back()
    assert workspace.tick() is None
    release.set()
    worker.job.result(timeout=2)
    assert workspace.tick() is None and 'failed' not in str(workspace.current)
    worker.job.result(timeout=2)
    assert 'failed' in str(workspace.tick()) and len(calls) == 2


def test_revoked_access_discards_completed_read(workspace, slow):
    started, release, _, worker = slow
    select(workspace, 'Refresh worker timeline')
    assert started.wait(2)
    release.set()
    worker.job.result(timeout=2)

    def revoke():
        raise PermissionError('private')

    workspace.guard = revoke
    page = workspace.tick()
    assert 'unavailable' in page['title'] and 'code' not in workspace.controllers
    assert 'failed' not in str(page) and 'private' not in str(page)
    assert workspace.tick() is None


def test_close_detaches_blocked_job(workspace, slow):
    started, release, _, worker = slow
    select(workspace, 'Refresh worker timeline')
    assert started.wait(2)
    job = worker.job
    worker.close()
    assert not job.done() and worker.job is None
    release.set()
    job.result(timeout=2)
    assert workspace.tick() is None and 'failed' not in str(workspace.current)


def test_replacement_controller_never_adopts_old_job(workspace):
    select(workspace, 'Worker timeline')
    select(workspace, 'Watch worker timeline')
    worker = workspace.controllers['code'].worker
    Path('feed').write_text(snapshot(4, 'failed'))
    workspace.tick()
    worker.job.result(timeout=2)
    workspace.back()
    Path('feed').write_text(snapshot(7))
    select(workspace, 'Reload selected files')
    select(workspace, 'Worker timeline')
    select(workspace, 'Watch worker timeline')
    assert workspace.tick() is None
    worker.job.result(timeout=2)
    assert workspace.tick() is None
    assert 'through r7' in workspace.current['title'] and 'failed' not in str(workspace.current)


def test_watch_refuses_gap_then_recovers_and_keeps_idle_handles(workspace):
    select(workspace, 'Worker timeline')
    select(workspace, 'Watch worker timeline')
    worker = workspace.controllers['code'].worker

    def check():
        assert workspace.tick() is None
        worker.job.result(timeout=2)
        return workspace.tick()

    Path('feed').write_text(snapshot(5, 'failed'))
    assert 'gap' in check()['title'] and 'failed' not in str(workspace.current)
    frame = workspace.frame
    assert workspace.tick() is None
    if worker.job:  # polling fallback
        worker.job.result(timeout=2)
        assert workspace.tick() is None
    assert workspace.frame is frame
    Path('feed').write_text(snapshot(4))
    assert 'through r4' in check()['title']


def watch(workspace):
    select(workspace, 'Worker timeline')
    select(workspace, 'Watch worker timeline')
    worker = workspace.controllers['code'].worker
    assert check(workspace, worker) is None
    return worker


def check(workspace, worker):
    assert workspace.tick() is None
    worker.job.result(timeout=2)
    return workspace.tick()


@pytest.fixture
def subscribed(workspace):
    if sys.platform != 'linux':
        pytest.skip('requires Linux inotify')
    worker = watch(workspace)
    assert worker.subscription is not None
    return worker


def test_real_events_filter_siblings_follow_replace_and_recover(workspace, subscribed):
    worker = subscribed
    frame = workspace.frame
    Path('feed.tmp').write_text(snapshot(5, 'failed'))
    assert workspace.tick() is None and worker.job is None and workspace.frame is frame
    Path('feed.tmp').replace('feed')
    assert 'gap' in check(workspace, worker)['title']
    assert 'failed' not in str(workspace.current)
    Path('feed').write_text(snapshot(4))
    assert 'through r4' in check(workspace, worker)['title']
    Path('feed').unlink()
    Path('feed').symlink_to('source.py')
    assert 'unavailable' in check(workspace, worker)['title']
    Path('feed').unlink()
    Path('feed').write_text(snapshot(5))
    assert 'through r5' in check(workspace, worker)['title']


@pytest.mark.parametrize('action', ['stop', 'back', 'close', 'revoke'])
def test_subscription_cleanup(workspace, subscribed, action):
    fd = subscribed.subscription.fd
    assert not os.get_inheritable(fd) and not os.get_blocking(fd)
    if action == 'stop':
        select(workspace, 'Stop watching')
    elif action == 'back':
        workspace.back()
    elif action == 'close':
        subscribed.close()
    else:
        def revoke():
            raise PermissionError
        workspace.guard = revoke
        assert 'unavailable' in workspace.tick()['title']
    assert subscribed.subscription is None
    with pytest.raises(OSError):
        os.fstat(fd)


def test_poll_if_inotify_unavailable(workspace, monkeypatch):
    def unavailable(path):
        raise OSError
    monkeypatch.setattr(native_timeline_worker, '_Subscription', unavailable)
    worker = watch(workspace)
    assert worker.subscription is None
    Path('replacement').write_text(snapshot(4))
    Path('replacement').replace('feed')  # distinct inode even with identical timestamps
    assert 'through r4' in check(workspace, worker)['title']

    controller = workspace.controllers['code'].controller
    load = controller.load_activity
    monkeypatch.setattr(controller, 'load_activity', lambda *, polling: None if polling else load())
    Path('feed').write_text(snapshot(5))
    assert check(workspace, worker) is None
    worker.poll_recheck = 0
    assert 'through r5' in check(workspace, worker)['title']


def test_periodic_recovery_after_missed_notification(workspace, subscribed):
    old = subscribed.subscription
    Path('feed').write_text(snapshot(4))
    assert old.changed()  # consume the notification outside the worker
    assert workspace.tick() is None and subscribed.job is None
    old.recheck = 0
    assert 'through r4' in check(workspace, subscribed)['title']
    assert subscribed.subscription is not old and not old.close.alive


def test_notification_overrides_unchanged_file_stamp(workspace, subscribed, monkeypatch):
    controller = workspace.controllers['code'].controller
    load = controller.load_activity
    monkeypatch.setattr(controller, 'load_activity', lambda *, polling: None if polling else load())
    Path('feed').write_text(snapshot(4))
    assert 'through r4' in check(workspace, subscribed)['title']


@pytest.mark.parametrize('workspace', ['parent/feed'], indirect=True)
def test_rebind_after_parent_move(workspace, subscribed):
    old = subscribed.subscription
    Path('parent').rename('discarded')
    Path('parent').mkdir()
    Path('parent/feed').write_text(snapshot(4))
    assert 'through r4' in check(workspace, subscribed)['title']
    assert not old.close.alive
    assert check(workspace, subscribed) is None
    assert subscribed.subscription is not None
    Path('discarded/feed').write_text(snapshot(5, 'failed'))
    assert workspace.tick() is None and subscribed.job is None
    Path('parent/feed').write_text(snapshot(5))
    assert 'through r5' in check(workspace, subscribed)['title']


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
def test_qt_subscription_after_idle(workspace, subscribed):
    assert workspace.tick() is None and subscribed.job is None
    Path('next').write_text(snapshot(4, 'failed'))
    Path('next').replace('feed')
    run_native(workspace, keys=iter(['wait-refresh', 'render']))
    assert 'failed' in str(workspace.current) and 'private' not in str(workspace.current)
