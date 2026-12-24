import os
from pathlib import Path

import pytest

from ozagia.native_navigation import Workspace
from ozagia.native_workspace import run_native, run_terminal


class Timeline:
    calls = 0

    def view(self):
        return dict(title='Timeline', watching=True, show_details=True,
                    rows=[dict(id='stop', label='Stop watching', detail='Running')])

    def tick(self):
        self.calls += 1
        if self.calls == 1:
            return None
        return dict(self.view(), title='Updated timeline', watching=False)


def test_idle_tick_preserves_handles_and_lost_access_clears_view():
    controller = Timeline()
    allowed = [True]

    def guard():
        if not allowed[0]:
            raise PermissionError

    shell = Workspace({}, 'Local', factories={'code': lambda: controller}, guard=guard)
    shell.browse('code')
    frame = shell.frame
    assert shell.tick() is None and frame is shell.frame
    allowed[0] = False
    assert 'unavailable' in shell.tick()['title']
    assert shell.tick() is None and controller.calls == 1
    with pytest.raises(ValueError):
        shell.open(frame.handles[0])


def test_terminal_watch_is_explicit():
    shell = Workspace({}, 'Local', factories={'code': Timeline})
    shell.browse('code')
    commands = iter(['r', 'r', 'q'])
    output = []
    run_terminal(shell, read=lambda _: next(commands), write=output.append)
    assert any('Updated timeline' in message for message in output)


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
def test_qt_timer_keeps_idle_frame_and_admits_update():
    shell = Workspace({}, 'Local', factories={'code': Timeline})
    shell.browse('code')
    first = shell.frame
    result = run_native(shell, keys=iter(['wait-refresh', 'render']))
    assert result['generation'] == 2 and shell.frame.generation == first.generation + 1
    assert 'Updated timeline' in shell.current['title']
    assert shell.controllers['code'].calls == 2
    with pytest.raises(ValueError):
        shell.open(first.handles[0])


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
def test_real_qt_recording_change(tmp_path, monkeypatch):
    from test_native_code_refresh import snapshot
    from ozagia.native_code import local_controller
    from ozagia.native_workspace import SelectedCode

    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('def price(): pass\n')
    Path('feed').write_text(snapshot(1))
    shell = Workspace({}, 'Local', factories={'code': lambda: SelectedCode(
        lambda: local_controller(['a.py'], recording='feed'))})
    shell.browse('code')
    for label in ('Worker timeline', 'Watch worker timeline'):
        shell.open(next(r['id'] for r in shell.current['rows'] if r['label'] == label))
    assert shell.current['watching']
    Path('feed').write_text(snapshot(2, 'failed'))
    run_native(shell, keys=iter(['wait-refresh', 'render']))
    assert 'failed' in str(shell.current) and 'private' not in str(shell.current)
    shell.back()
    assert shell.tick() is None
