import json
import os
import stat
import subprocess
import sys
from contextlib import ExitStack

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.native_projects import demo_controller


def save(board, name):
    board.open('/views')
    board.open('save')
    board.submit(name)


def test_restart_requires_explicit_restore_and_persists_confirmed_delete(tmp_path):
    subprocess.run([sys.executable, '-c', '''
from contextlib import ExitStack
from pathlib import Path
import sys
from ozagia.native_projects import demo_controller
with ExitStack() as stack:
    board = demo_controller(stack, preferences=Path(sys.argv[1]))
    for key in ('/group', 'priority', '/views', 'blocked', '/views', 'query'):
        board.open(key)
    board.submit('INSTALL')
    board.open('/views')
    board.open('save')
    board.submit('Installation')
''', str(tmp_path)], check=True)
    path, = tmp_path.iterdir()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_bytes()) == dict(version=1, project='launch', serial=1,
                                                 views=[[1, 'Installation', 'priority', 'INSTALL', True]])
    with ExitStack() as stack:
        board = demo_controller(stack, preferences=tmp_path)
        store = OutcomeStore(board._root / 'project')
        cursor = store.materialize().cursor
        assert 'Work by state' in board.view()['title']
        assert 'Publish approved' in str(board.view())
        board.open('/views')
        restored = board.open('restore:1')
        assert restored['rows'][0]['group'] == 'high'
        assert 'Publish approved' not in str(restored)
        board.open('/views')
        board.open('delete:1')
        board.open('confirm')
        assert store.materialize().cursor == cursor
    with ExitStack() as stack:
        board = demo_controller(stack, preferences=tmp_path)
        assert 'restore:1' not in str(board.open('/views'))


def test_stale_owner_cannot_save_or_delete(tmp_path):
    with ExitStack() as stack:
        first = demo_controller(stack, preferences=tmp_path)
        stale = demo_controller(stack, preferences=tmp_path)
        save(first, 'Original')
        with pytest.raises(ValueError, match='changed'):
            save(stale, 'Stale')
        assert 'Stale' not in str(stale.back())
        other = demo_controller(stack, preferences=tmp_path)
        other.open('/views')
        other.open('delete:1')
        save(first, 'Second')
        with pytest.raises(ValueError, match='changed'):
            other.open('confirm')
        assert 'Restore Original' in str(other.back())
        menu = str(demo_controller(stack, preferences=tmp_path).open('/views'))
        assert 'Restore Original' in menu and 'Restore Second' in menu and 'Stale' not in menu


def test_requires_existing_private_directory_without_symlink_components(tmp_path):
    directory = tmp_path / 'private'
    directory.mkdir(mode=0o700)
    link = tmp_path / 'link'
    link.symlink_to(tmp_path)
    with ExitStack() as stack:
        for path in (directory.relative_to(tmp_path), tmp_path / 'missing', link / 'private'):
            with pytest.raises(ValueError):
                demo_controller(stack, preferences=path)
        directory.chmod(0o750)
        with pytest.raises(ValueError, match='0700'):
            demo_controller(stack, preferences=directory)
    assert not list(directory.iterdir())
    assert not (tmp_path / 'missing').exists()


@pytest.mark.parametrize('damage', ['public', 'link', 'hardlink', 'fifo', 'oversize', 'invalid', 'scope', 'filter'])
def test_unsafe_preferences_refused_on_launch_and_update(tmp_path, damage):
    with ExitStack() as stack:
        board = demo_controller(stack, preferences=tmp_path)
        save(board, 'First')
        path, = tmp_path.iterdir()
        other = tmp_path / 'other'
        if damage == 'public':
            path.chmod(0o640)
        elif damage == 'link':
            path.rename(other)
            path.symlink_to(other)
        elif damage == 'hardlink':
            other.hardlink_to(path)
        elif damage == 'fifo':
            path.unlink()
            os.mkfifo(path, 0o600)
        elif damage == 'oversize':
            path.write_bytes(b' ' * 200000)
        elif damage == 'invalid':
            path.write_bytes(b'{')
        elif damage == 'scope':
            path.write_bytes(path.read_bytes().replace(b'launch', b'other'))
        else:
            path.write_bytes(path.read_bytes().replace(b'null', b'1'))
        before = path.lstat()
        with pytest.raises(ValueError):
            demo_controller(stack, preferences=tmp_path)
        with pytest.raises(ValueError):
            save(board, 'Second')
        after = path.lstat()
        # Validation reads can advance atime. Preserve identity, permissions,
        # size and nanosecond modification/change times on refused updates.
        assert before[:7] == after[:7]
        assert before.st_mtime_ns == after.st_mtime_ns
        assert before.st_ctime_ns == after.st_ctime_ns
