from contextlib import ExitStack
from pathlib import Path

import pytest

from ozagia.native_code import demo_controller, local_controller
from ozagia.native_workspace import demo_workspace


def row(view, label):
    return next(r for r in view['rows'] if r['label'] == label)


def select(ui, label):
    return ui.open(row(ui.view(), label)['id'])


def test_demo_draft_to_graph_and_back(monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    with ExitStack() as stack:
        ws = demo_workspace(stack)
        graph = ws.browse('code')
        assert graph['layout'] == 'graph' and 'input' not in graph
        assert graph['rows'][0]['label'] == '● calc.py::price'
        draft = ws.open(row(graph, 'Search symbols')['id'])
        assert draft['input']['value'] == '' and 'search' not in draft
        stale = ws.frame.interaction('draft', 'calc')
        results = ws.submit('  PrIc  ')
        with pytest.raises(ValueError):
            ws.interact(stale)
        assert 'Search symbols (2)' in results['title']
        key = 'tests/test_calc.py::test_price'
        target = ws.open(row(results, key)['id'])
        assert target['layout'] == 'graph' and key in target['title']
        restored = ws.back()
        assert restored['input']['value'] == 'PrIc'
        assert restored['focus'] == row(restored, key)['id']
        original = ws.back()
        assert original['title'] == graph['title']
        assert original['focus'] == row(original, 'Search symbols')['id']


def test_search_pinned_selection_and_file_scope(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ('a.py', 'b.py', 'outside.py'):
        Path(name).write_text('def shared(): pass\n')
    ui = local_controller(['a.py', 'b.py'])
    Path('a.py').unlink()
    select(ui, 'Search symbols')
    results = ui.submit('shared')
    assert 'Search symbols (2)' in results['title'] and 'outside.py' not in str(results)
    assert 'def shared' in row(results, 'a.py::shared')['detail']
    ui.back()
    select(ui, 'Files')
    select(ui, 'a.py')
    select(ui, 'Search symbols')
    assert 'Search symbols (1)' in ui.submit('shared')['title']
    empty = ui.submit('b.py::shared')
    assert 'Search symbols (0)' in empty['title']
    assert 'b.py' not in str(select(ui, 'Clear search'))
    assert ui.submit('  ')['input']['value'] == ''


def test_search_all_pages_reset_and_focus(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text(''.join(f'def fn{i:02}(): pass\n' for i in range(55)))
    ui = local_controller(['a.py'], direction='callers')
    select(ui, 'Search symbols')
    ui.submit('fn')
    second = select(ui, 'Next page')
    assert 'Page 2' in second['title']
    assert 'Callers' in select(ui, 'a.py::fn49')['title']
    restored = ui.back()
    assert restored['title'] == second['title']
    assert restored['focus'] == row(restored, 'a.py::fn49')['id']
    single = ui.submit('a.py::fn54')
    assert single['rows'][0]['label'] == 'a.py::fn54'
    with pytest.raises(ValueError):
        ui.open(restored['focus'])


def test_draft_only_on_search_and_bounded():
    ui = demo_controller(None)
    with pytest.raises(ValueError):
        ui.submit('price')
    draft = select(ui, 'Search symbols')
    for invalid in (None, 1, 'x' * 1025, 'a\0', 'a\n', 'a\r'):
        with pytest.raises(ValueError):
            ui.submit(invalid)
        assert ui.view() == draft
