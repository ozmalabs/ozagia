from pathlib import Path
from unittest.mock import Mock

import pytest
from test_native_code_refresh import select, snapshot

from ozagia import native_code


@pytest.fixture
def controller(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('pass')
    Path('feed').write_text(snapshot(3))
    return native_code.local_controller(['a.py'], recording='feed')


def test_watch_only_on_active_timeline(controller, monkeypatch):
    ui = controller
    load = Mock(wraps=ui.load_activity)
    monkeypatch.setattr(ui, 'load_activity', load)
    assert 'watching' not in select(ui, 'Worker timeline')
    assert ui.tick() is None
    active = select(ui, 'Watch worker timeline')
    assert active['watching'] is True
    assert 'watching' not in ui.open(active['rows'][0]['id'])
    Path('a.py').unlink()
    Path('feed').write_text(snapshot(4, 'failed'))
    assert ui.tick() is None
    assert ui.back()['watching'] is True
    assert 'watching' not in ui.back()
    assert ui.tick() is None
    load.assert_not_called()
    old = select(ui, 'Worker timeline')
    assert old['watching'] is True and 'failed' not in str(old)
    updated = ui.tick()
    assert updated['watching'] is True and 'failed' in str(updated)
    with pytest.raises(ValueError, match='expired'):
        ui.open(old['rows'][0]['id'])
    assert 'watching' not in select(ui, 'Stop watching')
    assert ui.tick() is None
    load.assert_called_once_with(polling=True)
    assert 'Worker timeline' in str(ui.back()) and not ui.history


def test_idle_and_invalid_export_do_not_reread(controller, monkeypatch):
    ui = controller
    select(ui, 'Worker timeline')
    page = select(ui, 'Watch worker timeline')
    reader = Mock(wraps=native_code._read_selected)
    monkeypatch.setattr(native_code, '_read_selected', reader)
    for _ in range(20):
        assert ui.tick() is None and ui.view() is page
    reader.assert_not_called()
    Path('feed').write_text('{')
    refused = ui.tick()
    assert 'cached' in refused['title'] and refused['rows'][0]['label'].startswith('r3 ')
    for _ in range(20):
        assert ui.tick() is None and ui.view() is refused
    reader.assert_called_once_with(Path('feed'), native_code.MAX_CAPTURE)
    Path('feed').write_text(snapshot(3))
    assert 'Unchanged' in ui.tick()['title']
    Path('feed').write_text(snapshot(3) + '\n')
    assert ui.tick() is None
    ui.back()
    select(ui, 'Refresh worker timeline')
    assert reader.call_count == 4


@pytest.mark.parametrize('bad', [snapshot(2), snapshot(5), snapshot(4, project='other'),
                                 snapshot(4, generation=2), snapshot(3, 'failed')])
def test_watch_reuses_revision_checks_and_recovers(controller, bad):
    ui = controller
    select(ui, 'Worker timeline')
    select(ui, 'Watch worker timeline')
    Path('replacement').write_text(bad)
    Path('replacement').replace('feed')
    refused = ui.tick()
    assert 'cached' in refused['title'] and 'failed' not in str(refused)
    Path('feed').unlink()
    Path('feed').symlink_to('replacement')
    Path('replacement').write_text(snapshot(4))
    assert 'unavailable' in ui.tick()['title']
    assert ui.tick() is None
    Path('replacement').replace('feed')
    assert 'through r4' in ui.tick()['title']


def test_watch_preserves_page_and_clamps_shorter_export(controller):
    ui = controller
    select(ui, 'Worker timeline')
    select(ui, 'Watch worker timeline')
    Path('feed').write_text('\n'.join(snapshot(i) for i in range(3, 44)))
    latest = ui.tick()['rows'][0]
    assert latest['label'].startswith('Latest assignment · r43')
    assert 'revision 43' in str(ui.open(latest['id']))
    ui.back()
    stopped = select(ui, 'Stop watching')
    assert stopped['focus'] == stopped['rows'][-1]['id']
    select(ui, 'Watch worker timeline')
    assert select(ui, 'Next page')['watching'] is True
    Path('feed').write_text('\n'.join(snapshot(i) for i in range(4, 45)))
    assert 'Page 2' in ui.tick()['title']
    Path('feed').write_text(snapshot(45, empty=True))
    empty = ui.tick()
    assert 'Page 2' not in empty['title'] and '0 observed' in empty['title']
    select(ui, 'Stop watching')
