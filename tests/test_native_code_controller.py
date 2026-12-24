import os
from pathlib import Path

import pytest

from ozagia.native_code import MAX_FILES, MAX_TEXT, demo_controller, local_controller


def select(nav, label):
    row = next(row for row in nav.view()['rows'] if row['label'] == label)
    return nav.open(row['id'])


def test_changed_symbol_to_observed_failure_and_back_to_diff():
    nav = demo_controller(None)
    expired = nav.view()['rows'][0]['id']
    select(nav, '● calc.py::price')
    with pytest.raises(ValueError):
        nav.open(expired)
    diff = select(nav, 'Diff')
    assert diff['layout'] == 'diff'
    assert '+    return 4\n' in [row['detail'] for row in diff['rows']]
    select(nav, 'File symbols')
    select(nav, 'calc.py::price')
    graph = select(nav, 'Impact')
    assert 'failed' in graph['rows'][1]['detail']
    timeline = select(nav, 'Worker timeline')
    assert 'causation unknown' in timeline['title']
    assert 'fixture worker: failed' in timeline['rows'][0]['detail']
    nav.back()
    select(nav, '└─ tests/test_calc.py::test_price')
    ref = select(nav, 'Edge evidence')
    assert ref['layout'] == 'code' and 'Candidate' in ref['title']
    assert ref['rows'][0]['label'] == '4'
    assert 'assert price() == 3' in ref['rows'][0]['detail']
    for _ in range(5):
        restored = nav.back()
    assert restored['title'] == diff['title']
    assert restored['focus'] == restored['rows'][-1]['id']
    nav.back()
    nav.back()
    assert nav.back() is None


def test_saved_filter_and_directed_links():
    nav = demo_controller(None)
    select(nav, 'Callers')
    graph = select(nav, 'Confidence ≥ 0.9')
    saved = select(nav, 'Save view')
    assert '1/32' in saved['title']
    assert select(nav, 'Callers · calc.py::price')['title'] == graph['title']
    edge = select(nav, 'Edge evidence')['rows'][0]
    assert edge['label'] == 'tests/test_calc.py::test_price → calc.py::price'
    assert 'import' in edge['detail']
    nav.open(edge['id'])
    select(nav, 'Caller')
    callees = select(nav, 'Callees')
    assert callees['rows'][1]['label'] == '└─ calc.py::price'
    assert '0/32' in select(demo_controller(None), 'Saved views')['title']


def test_only_selected_files_pinned_and_never_executed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('pkg').mkdir()
    file = Path('pkg/run.py')
    file.write_text('raise RuntimeError()\ndef run():\n    return 42\n')
    Path('other.py').write_text('def run(): pass')
    nav = local_controller([file])
    file.unlink()
    files = select(nav, 'Files')
    assert 'other.py' not in str(files)
    select(nav, 'pkg/run.py')
    select(nav, 'pkg/run.py::run')
    definition = select(nav, 'Definition')
    assert definition['rows'][0]['label'] == '2'
    assert '42' in definition['rows'][1]['detail']
    assert 'pkg/run.py::run' in select(nav, '2')['title']
    assert not list(Path('pkg').iterdir())
    assert not Path('.ozagia').exists()


def test_local_cycles_tree_and_repeat_evidence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('def a():\n    b()\n    b()\n    c()\ndef b(): d()\n'
                            'def c(): pass\ndef d(): a()\n')
    nav = local_controller(['a.py'], 'a', 'dependencies')
    labels = [r['label'] for r in nav.view()['rows']]
    assert labels[:4] == ['● a.py::a', '├─ a.py::b', '│  └─ a.py::d', '└─ a.py::c']
    assert len(select(nav, 'Edge evidence')['rows']) == 4
    first = select(nav, 'a.py::a → a.py::b')
    assert first['rows'][0]['label'] == '2'
    assert select(nav, 'Next page')['rows'][0]['label'] == '3'
    assert select(nav, 'Previous page')['rows'][0]['label'] == '2'
    assert 'Edge evidence' in nav.back()['title']


def test_paging_and_ambiguous_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('def root(): pass\n' + ''.join(
        f'def f{i}(): root()\n' for i in range(60)))
    Path('b.py').write_text('def root(): pass\n')
    nav = local_controller(['a.py', 'b.py'], 'root')
    assert 'Symbols (2)' in nav.view()['title']
    graph = select(nav, 'a.py::root')
    assert 'limited' in graph['title']
    assert 'Page 2' in select(nav, 'Next page')['title']
    select(nav, 'Symbols')
    assert 'Page 2' in select(nav, 'Next page')['title']
    select(nav, 'Files')
    select(nav, 'a.py')
    source = select(nav, 'Source')
    page = select(nav, 'Next page')
    assert int(page['rows'][0]['label']) == int(source['rows'][-3]['label']) + 1
    assert 'Page 1' in select(nav, 'Previous page')['title']


def test_reject_unsafe_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('pkg').mkdir()
    Path('pkg/a.py').write_text('pass')
    Path('alias').symlink_to('pkg')
    Path('link').symlink_to('pkg/a.py')
    Path('large').write_bytes(b'x' * (MAX_TEXT + 1))
    Path('binary').write_bytes(b'a\x00')
    os.mkfifo('pipe')
    for path in ('link', 'alias/a.py', 'pkg', 'pkg/../pkg/a.py', 'missing', 'pipe',
                 'binary', 'large', tmp_path / 'pkg/a.py'):
        with pytest.raises(ValueError):
            local_controller([path])
    for paths in ([], ['pkg/a.py'] * (MAX_FILES + 1), 'pkg/a.py'):
        with pytest.raises(ValueError):
            local_controller(paths)
    with pytest.raises(ValueError):
        local_controller(['pkg/a.py'], direction='unknown')


def test_long_line_bounded_and_unknown_symbol_recoverable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('long.py').write_text('def f(): pass\n#' + 'x' * 100000)
    nav = local_controller(['long.py'], 'missing')
    assert 'Symbols (0)' in nav.view()['title']
    select(nav, 'Files')
    select(nav, 'long.py')
    source = select(nav, 'Source')
    assert len(source['rows'][1]['detail']) == 8192
    assert source['rows'][1]['detail'].endswith('…')
