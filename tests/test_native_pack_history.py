import json
from contextlib import ExitStack

import pytest

from ozagia import native_changes as changes


def rows(view):
    return {row['id']: row['detail'] for row in view['rows']}


def test_nested_history_compares_only_selected_binding_to_original_pin(tmp_path, monkeypatch):
    path = tmp_path / 'history'
    with changes.Package.create(path) as pack:
        points = []
        for n in range(34):
            with pack.workspace(expected=pack.head, evidence={'author': f'user{n}'}) as batch:
                batch.put('a', f'other {n}'.encode())
                batch.put('a', f'v{n}\n'.encode(), rep='plain')
            points.append(pack.head)
    original = path.read_bytes()
    binding = json.dumps(['a', 'plain'])
    with ExitStack() as stack:
        ui = changes.local_controller(stack, path, at=points[32])
        assert list(rows(ui.open(binding))) == ['content', 'history', 'metadata']
        decoded = []
        decode = changes._object

        def evidence(text):
            decoded.append(text)
            return decode(text)

        monkeypatch.setattr(changes, '_object', evidence)
        page = ui.open('history')
        assert len(decoded) == 31 and all('user33' not in s for s in decoded)
        assert list(rows(page)) == points[32:2:-1] + ['next']
        assert ui.open(points[33]) == page
        assert list(rows(ui.open('next'))) == ['prev', *points[2::-1]]
        older = rows(ui.open(points[2]))
        assert older['content'] == 'v2\n'
        assert list(older) == ['content', 'history', 'metadata', 'compare-revision']
        assert list(rows(ui.open('history'))) == points[2::-1]
        ui.open(points[0])
        monkeypatch.setattr(changes, '_diff', lambda *args: pytest.fail('whole Pack diff'))
        diff = ui.open('compare-revision')
        assert diff['layout'] == 'diff' and list(rows(diff)) == [binding]
        detail = rows(diff)[binding]
        assert '-v0\n+v32' in detail and 'other' not in detail
        assert points[32] in detail and points[33] not in detail
        for focus in ('compare-revision', points[0], 'history', points[2], 'next', 'history'):
            assert ui.back()['focus'] == focus
        assert rows(ui.view())['content'] == 'v32\n'
    assert path.read_bytes() == original


def test_removed_and_restored_revision(tmp_path):
    path = tmp_path / 'restored'
    with changes.Package.create(path) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put('a', b'{}')
        first = pack.head
        with pack.workspace(expected=pack.head) as batch:
            batch.retire('a')
        removed = pack.head
        with pack.workspace(expected=pack.head) as batch:
            batch.put('a', b'{}')
    with ExitStack() as stack:
        ui = changes.local_controller(stack, path)
        binding = json.dumps(['a', 'native'])
        ui.open(binding)
        assert 'Removed' in rows(ui.open('history'))[removed]
        assert list(rows(ui.open(removed))) == ['tree', 'compare', 'compare-revision']
        detail = rows(ui.open('compare-revision'))[binding]
        assert 'before: Removed' in detail and '+{}' in detail
        ui.back()
        ui.back()
        assert rows(ui.open(first))['json'] == '{}'
        assert 'No differences' in rows(ui.open('compare-revision'))[binding]


@pytest.mark.parametrize('old, expected', [
    (b'\0', 'binary'), (b'x' * 8193, 'text · partial'), (b'new', 'Changed: metadata\n'),
])
def test_preview_limits_and_metadata(tmp_path, old, expected):
    path = tmp_path / 'preview'
    with changes.Package.create(path) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put('a', old, metadata={'path': 'old'})
        first = pack.head
        with pack.workspace(expected=pack.head) as batch:
            batch.put('a', b'new', metadata={'path': 'new'})
        for opts in ({'offset': -1}, {'limit': 101}, {'limit': True}):
            with pytest.raises(ValueError, match='invalid page'):
                changes.Browser.pin(pack).history('a', **opts)
    with ExitStack() as stack:
        ui = changes.local_controller(stack, path)
        binding = json.dumps(['a', 'native'])
        ui.open(binding)
        ui.open('history')
        ui.open(first)
        detail = rows(ui.open('compare-revision'))[binding]
        assert expected in detail and '--- ' not in detail
        assert '"path": "old"' in detail and '"path": "new"' in detail
