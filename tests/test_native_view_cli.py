import os
import subprocess
import sys
from contextlib import ExitStack

import pytest

from ozagia.native_workspace import demo_workspace, main


def test_preference_cli_boundaries(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    for args in (['--root', str(tmp_path), '--view-preferences', str(tmp_path)],
                 ['--demo', '--view-preferences', '.'],
                 ['--demo', '--view-preferences', str(tmp_path / 'missing')]):
        with pytest.raises(SystemExit) as failure:
            main([*args, '--json'])
        assert failure.value.code == 2
    assert not list(tmp_path.iterdir())


def test_saved_view_across_workspace_processes(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    tmp_path.chmod(0o700)
    subprocess.run([sys.executable, '-c', '''
from ozagia.native_workspace import demo_workspace, ExitStack, Path
import sys
with ExitStack() as stack:
    ws = demo_workspace(stack, preferences=Path(sys.argv[1]))
    ws.browse('projects')
    def choose(label):
        return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))
    choose('Saved views and filters')
    choose('Filter by text…')
    ws.submit('installation')
    choose('Saved views and filters')
    choose('Save current view…')
    ws.submit('Install only')
''', os.fspath(tmp_path)], check=True, timeout=30)
    with ExitStack() as stack:
        ws = demo_workspace(stack, preferences=tmp_path)
        assert 'Board views persist' in ws.current['title']
        assert 'Publish approved instructions' in str(ws.browse('projects'))
        for label in ('Saved views and filters', 'Restore Install only'):
            ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))
        assert 'Publish approved instructions' not in str(ws.current)
        assert 'Review installation instructions' in str(ws.current)
        isolated = demo_workspace(stack)
        isolated.browse('projects')
        isolated.open(next(r['id'] for r in isolated.current['rows'] if r['label'] == 'Saved views and filters'))
        assert 'Install only' not in str(isolated.current)
