from contextlib import ExitStack
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace

import pytest
from test_native_code_refresh import snapshot
from test_native_selection import select

from ozagia import native_code
from ozagia.native_workspace import local_workspace


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('source.py').write_text('pass')
    Path('feed').write_text(snapshot(3))
    args = SimpleNamespace(root=None, pack=None, source=['source.py'], symbol=None,
                           direction=None, baseline=None, recording='feed')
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
    assert check() is None and workspace.frame is frame
    Path('feed').write_text(snapshot(4))
    assert 'through r4' in check()['title']
