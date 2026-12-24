import json
from pathlib import Path

import pytest

from ozagia import native_code
from ozagia.native_workspace import SelectedCode


def snapshot(revision, state='running', project='demo', generation=1, empty=False):
    nodes = [dict(id=f'{kind}:{i:024x}', group=project, kind=kind, seq=1, state=state,
                  label='private label', detail='private detail')
             for i, kind in enumerate(('intent', 'work', 'attempt', 'worker'))]
    edges = [dict(source=nodes[a]['id'], target=nodes[b]['id'], kind=kind)
             for a, b, kind in [(0, 1, 'contains'), (1, 2, 'attempt'), (3, 2, 'assigned')]]
    return json.dumps(dict(source='ozagia.local', revision=revision,
                           aperture=dict(id=f'project:{project}', scope='linked-current-work',
                                         generation=generation, stale=False, omittedNodes=0, omittedEdges=0),
                           graph=dict(nodes=[], edges=[]) if empty else dict(nodes=nodes, edges=edges)))


def select(ui, label):
    return ui.open(next(r['id'] for r in ui.view()['rows'] if r['label'] == label))


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('old').mkdir()
    Path('old/a.py').write_text('def f(): return 1\n')
    Path('a.py').write_text('def f(): return 2\n')
    Path('feed').write_text(snapshot(3))
    return SelectedCode(lambda: native_code.local_controller(['a.py'], 'f', baseline='old', recording='feed'))


def test_refresh_only_on_action_preserves_code_and_history(ui, monkeypatch):
    calls = []
    reader = native_code._read_selected

    def spy(path, limit):
        calls.append((path, limit))
        return reader(path, limit)

    monkeypatch.setattr(native_code, '_read_selected', spy)
    Path('a.py').unlink()
    Path('old/a.py').unlink()
    Path('feed').write_text(snapshot(3) + '\n' + snapshot(4, 'failed'))
    select(ui, 'Save view')
    ui.back()
    old = select(ui, 'Worker timeline')
    assert 'failed' not in str(old)
    ui.back()
    assert not calls
    fresh = select(ui, 'Refresh worker timeline')
    assert 'Refreshed' in fresh['title'] and '2 observed assignments' in fresh['title']
    assert 'private' not in str(fresh) and 'causation unknown' in fresh['title']
    with pytest.raises(ValueError, match='expired'):
        ui.open(old['rows'][0]['id'])
    assert 'failed' in fresh['rows'][1]['label']
    assert 'no symbol attribution' in ui.open(fresh['rows'][1]['id'])['title']
    ui.back()
    root = ui.back()
    assert next(r for r in root['rows'] if r['id'] == root['focus'])['label'] == 'Refresh worker timeline'
    assert 'failed' in str(select(ui, 'Worker timeline'))
    ui.back()
    assert '1/32' in select(ui, 'Saved views')['title']
    ui.back()
    select(ui, 'Changed files')
    diff = select(ui, 'a.py')
    assert '-def f(): return 1' in str(diff) and '+def f(): return 2' in str(diff)
    assert calls == [(Path('feed'), native_code.MAX_CAPTURE)]


@pytest.mark.parametrize(('text', 'reason'), [
    (snapshot(4, project='other'), 'mismatch'), (snapshot(4, generation=2), 'mismatch'),
    (snapshot(2), 'rollback'), (snapshot(5), 'gap'), (snapshot(4) + '\n' + snapshot(6), 'gap'),
    (snapshot(3, 'failed') + '\n' + snapshot(4), 'conflicting history'),
    (snapshot(4) + '\n{', 'invalid'), ('', 'invalid'), (snapshot(4).replace('false', 'true'), 'invalid'),
])
def test_refusal_is_atomic_and_retryable(ui, text, reason):
    Path('feed').write_text(text)
    page = select(ui, 'Refresh worker timeline')
    assert reason in page['title'] and 'cached' in page['title']
    assert 'other' not in str(page) and 'failed' not in str(page)
    assignment, watch = page['rows']
    assert assignment['label'].startswith('r3 ') and watch['label'] == 'Watch worker timeline'
    ui.back()
    Path('feed').write_text(snapshot(4, empty=True))
    assert '0 observed assignments' in select(ui, 'Refresh worker timeline')['title']
    ui.back()
    assert 'Unchanged' in select(ui, 'Refresh worker timeline')['title']
    ui.back()
    Path('feed').write_text(snapshot(3))
    assert 'rollback' in select(ui, 'Refresh worker timeline')['title']


def test_refresh_rechecks_path_and_directory(ui, monkeypatch):
    Path('feed').unlink()
    Path('old/feed').write_text(snapshot(4))
    Path('feed').symlink_to('old/feed')
    assert 'unavailable' in select(ui, 'Refresh worker timeline')['title']
    ui.back()
    monkeypatch.chdir('old')
    assert 'unavailable' in select(ui, 'Refresh worker timeline')['title']
    assert 'Refresh worker timeline' not in str(native_code.local_controller(['a.py']).view())
