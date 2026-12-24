from contextlib import ExitStack
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from ozagia.native_workspace import local_workspace


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('sample.py').write_text('def apple(): pass\n')
    args = SimpleNamespace(root=None, pack=None, source=['sample.py'], symbol=None,
                           direction=None, baseline=None, recording=None)
    with ExitStack() as stack:
        ws = local_workspace(stack, args)
        ws.browse('code')
        yield ws


def select(ws, label):
    row, = [r for r in ws.current['rows'] if r['label'] == label]
    return ws.open(row['id'])


def test_reopen_selection_invalidates_old_handles(workspace):
    ws = workspace
    old = ws.current['rows'][0]['id']
    Path('sample.py').write_text('def pear(): pass\n')
    assert 'apple' in str(ws.current) and 'pear' not in str(ws.current)
    page = select(ws, 'Reload selected files')
    assert 'pear' in str(page) and 'apple' not in str(page)
    assert 'Selected files changed: 1' in str(page)
    with pytest.raises(ValueError):
        ws.open(old)
    assert 'Selected files changed: 0' in str(select(ws, 'Reload selected files'))


def test_reopen_refuses_symlink_and_drops_stale_content(workspace):
    Path('other.py').write_text('def private(): pass\n')
    Path('sample.py').unlink()
    Path('sample.py').symlink_to('other.py')
    page = select(workspace, 'Reload selected files')
    assert 'unavailable' in page['title']
    assert 'apple' not in str(page) and 'private' not in str(page)


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_selected_symbol_search_in_qt(workspace):
    from ozagia.native_workspace import run_native
    select(workspace, 'Search symbols')
    run_native(workspace, keys=iter(['submit:apple', 'render']))
    assert 'apple' not in str(workspace.frame.intent)
    assert 'graph' == select(workspace, 'sample.py::apple')['layout']
    result = run_native(workspace, keys=iter(['escape', 'render']))
    assert workspace.current['input']['value'] == 'apple'
    assert result['focus'] == next(r['id'] for r in workspace.current['rows'] if r['label'] == 'sample.py::apple')
    assert Path('sample.py').read_text() == 'def apple(): pass\n'
